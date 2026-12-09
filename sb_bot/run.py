# -*- coding: utf-8 -*-
"""sb_bot/run.py — Daily trend + H4 Stochastic crossover strategy (GitHub Actions poller).

Rules (from the video):
- Daily: last 8 candles all bullish -> BUY only; all bearish -> SELL only.
- Stochastic (14,3,3) on daily: last crossover sets the reference time.
- H4: first/latest crossover after that time, after candle close -> entry.
- Exit: opposite H4 crossover after entry. No TP. SL = 50 pips beyond entry.
- 20/80: never exit just for an extreme; extremes are confirmation while in trend.
"""
import os
import sys
import json
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from multi_bot import config  # noqa: E402

import numpy as np  # noqa: E402

MAGIC = 20261210
SYMBOLS = [s.strip().upper() for s in os.environ.get(
    "SB_SYMBOLS", "EURUSD,GBPUSD,USDJPY,AUDUSD,NZDUSD,XAUUSD").split(",") if s.strip()]
SUFFIX = (config.MT5_SYMBOL_SUFFIX or "").upper()

STOCH_K = int(os.environ.get("SB_STOCH_K", "14"))
STOCH_D = int(os.environ.get("SB_STOCH_D", "3"))
STOCH_SLOW = int(os.environ.get("SB_STOCH_SLOW", "3"))
TREND_CANDLES = int(os.environ.get("SB_TREND_CANDLES", "8"))
SL_PIPS = float(os.environ.get("SB_SL_PIPS", "50"))
LOT = float(os.environ.get("SB_LOT", "0.01"))
MAX_LOT = float(config.MAX_LOT or 0.01)
DRY_RUN = os.environ.get("SB_DRY_RUN", "1") == "1"

STATE_FILE = os.path.join(config.DATA_DIR, "sb_state.json")


# ---------------------------------------------------------------- indicators
def sma(arr, n):
    """Simple moving average that tolerates leading NaNs (rolling window sum)."""
    out = np.full(len(arr), np.nan)
    if len(arr) < n:
        return out
    s = 0.0
    cnt = 0
    for i in range(len(arr)):
        s += arr[i]
        cnt += 1
        if cnt > n:
            s -= arr[i - n]
            cnt -= 1
        if cnt == n:
            out[i] = s / n
    return out


def stochastic(h, l, c, k=14, d=3, slow=3):
    ll = np.minimum.accumulate(l)  # placeholder, replaced below
    hh = np.maximum.accumulate(h)
    raw = np.full(len(c), np.nan)
    for i in range(k - 1, len(c)):
        lo = np.min(l[i - k + 1:i + 1])
        hi = np.max(h[i - k + 1:i + 1])
        rng = hi - lo
        raw[i] = 100.0 if rng <= 0 else 100.0 * (c[i] - lo) / rng
    kline = sma(raw, slow)
    dline = sma(kline, d)
    return kline, dline


def crossovers(k, d):
    """Return list of (time_index, +1 bull / -1 bear) for K crossing D."""
    out = []
    for i in range(1, len(k)):
        if np.isnan(k[i]) or np.isnan(d[i]) or np.isnan(k[i - 1]) or np.isnan(d[i - 1]):
            continue
        if k[i - 1] <= d[i - 1] and k[i] > d[i]:
            out.append((i, 1))
        elif k[i - 1] >= d[i - 1] and k[i] < d[i]:
            out.append((i, -1))
    return out


def trend_dir(o, c, n=8):
    if len(c) < n:
        return 0
    last_o, last_c = o[-n:], c[-n:]
    if np.all(last_c > last_o):
        return 1
    if np.all(last_c < last_o):
        return -1
    return 0


# ---------------------------------------------------------------- trading helpers
def resolve_symbol(base, mt5):
    cands = [base] + ([SUFFIX + base] if SUFFIX else []) + [
        base + s for s in (".raw", ".m", ".pro", ".raw.m")]
    for name in cands:
        try:
            if mt5.symbol_select(name, True):
                info = mt5.symbol_info(name)
                if info is not None and info.visible:
                    return name
        except Exception:
            continue
    return None


def pip_size(point):
    return 10.0 * point


def fetch(mt5, name, tf, count):
    fn = getattr(mt5, "copy_rates_from_pos", None) or mt5.copy_rates
    return fn(name, tf, 0, count)


def place(mt5, name, side, lots, sl, point, stops_level):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return None, "no_tick"
    price = float(tick.ask if side == "BUY" else tick.bid)
    dig = int(mt5.symbol_info(name).digits)
    if side == "BUY" and not (sl < price):
        return None, "bad_sl_buy"
    if side == "SELL" and not (sl > price):
        return None, "bad_sl_sell"
    if stops_level > 0 and abs(price - sl) < stops_level * point:
        return None, "stops_too_close"
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(lots),
        "type": mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL,
        "price": round(price, dig),
        "sl": round(sl, dig),
        "tp": 0.0,
        "deviation": 20,
        "magic": MAGIC,
        "comment": "SBS",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if DRY_RUN:
        print(f"[sb][DRY] would OPEN {side} {lots} {name} @ {price:.5f} SL={sl:.5f}", flush=True)
        return {"order": 0, "price": price, "volume": lots}, "dry_run"
    chk = mt5.order_check(req)
    if chk is None or int(getattr(chk, "retcode", -1)) != 0:
        return None, f"order_check:{getattr(chk,'retcode',None) if chk else mt5.last_error()}"
    res = mt5.order_send(req)
    if res is None or int(res.retcode) != int(mt5.TRADE_RETCODE_DONE):
        return None, f"order_send:{getattr(res,'retcode',None) if res else mt5.last_error()}"
    return {"order": res.order, "price": res.price, "volume": res.volume}, "ok"


def close(mt5, name, pos, point):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return False, "no_tick"
    price = float(tick.bid if pos.type == mt5.POSITION_TYPE_BUY else tick.ask)
    dig = int(mt5.symbol_info(name).digits)
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(pos.volume),
        "type": mt5.ORDER_TYPE_SELL if pos.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY,
        "position": int(pos.ticket),
        "price": round(price, dig),
        "deviation": 20,
        "magic": MAGIC,
        "comment": "SBS-exit",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if DRY_RUN:
        print(f"[sb][DRY] would CLOSE {pos.ticket} {name}", flush=True)
        return True, "dry_run"
    res = mt5.order_send(req)
    ok = res is not None and int(res.retcode) == int(mt5.TRADE_RETCODE_DONE)
    return ok, ("closed" if ok else mt5.last_error())


def process_symbol(mt5, base, point_cache):
    name = resolve_symbol(base, mt5)
    if name is None:
        print(f"[sb] symbol not found: {base}", flush=True)
        return
    info = mt5.symbol_info(name)
    point = float(getattr(info, "point", 0) or 0)
    if point <= 0:
        return
    stops = max(float(getattr(info, "trade_stops_level", 0) or 0),
                float(getattr(info, "trade_freeze_level", 0) or 0))

    d1 = fetch(mt5, name, mt5.TIMEFRAME_D1, 200)
    h4 = fetch(mt5, name, mt5.TIMEFRAME_H4, 1500)
    if d1 is None or len(d1) < 50 or h4 is None or len(h4) < 100:
        print(f"[sb] {name}: not enough history", flush=True)
        return

    do = d1["close"].astype(float)
    d_open = d1["open"].astype(float)
    d_time = d1["time"].astype(int)
    h4c = h4["close"].astype(float)
    h4o = h4["open"].astype(float)
    h4_time = h4["time"].astype(int)

    dk, dd = stochastic(h4["high"].astype(float), h4["low"].astype(float), h4c,
                       STOCH_K, STOCH_D, STOCH_SLOW)
    dc, ddc = stochastic(d1["high"].astype(float), d1["low"].astype(float), do,
                        STOCH_K, STOCH_D, STOCH_SLOW)
    d_x = crossovers(dc, ddc)
    h_x = crossovers(dk, dd)
    if not d_x or not h_x:
        print(f"[sb] {name}: no crossovers yet", flush=True)
        return

    trend = trend_dir(d_open, do, TREND_CANDLES)
    last_d_i, last_d_dir = d_x[-1]
    last_d_time = int(d_time[last_d_i])

    if trend == 1:
        desired = 1
    elif trend == -1:
        desired = -1
    else:
        print(f"[sb] {name}: no clear {TREND_CANDLES}-candle trend", flush=True)
        return

    # last daily crossover must agree with the trend direction
    if last_d_dir != desired:
        print(f"[sb] {name}: trend {'up' if desired==1 else 'down'} but last daily crossover is "
              f"{'bull' if last_d_dir==1 else 'bear'} -> skip", flush=True)
        return

    latest_i, latest_dir = h_x[-1]
    latest_time = int(h4_time[latest_i])

    if latest_time <= last_d_time:
        print(f"[sb] {name}: no H4 crossover after daily crossover", flush=True)
        return
    if latest_dir != desired:
        print(f"[sb] {name}: latest H4 crossover is opposite -> skip", flush=True)
        return

    positions = [p for p in (mt5.positions_get() or [])
                 if p.symbol.upper() == name.upper() and int(p.magic) == MAGIC]

    if positions:
        pos = positions[0]
        pos_dir = 1 if pos.type == mt5.POSITION_TYPE_BUY else -1
        if latest_dir != pos_dir and latest_time > int(pos.time):
            print(f"[sb] {name}: EXIT signal (opposite crossover)", flush=True)
            ok, why = close(mt5, name, pos, point)
            print(f"[sb] {name}: close -> {why}", flush=True)
        else:
            print(f"[sb] {name}: in position, no exit yet", flush=True)
        return

    # entry
    sl_dist = SL_PIPS * pip_size(point)
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return
    if desired == 1:
        entry = float(tick.ask)
        sl = entry - sl_dist
    else:
        entry = float(tick.bid)
        sl = entry + sl_dist
    print(f"[sb] {name}: SIGNAL {'BUY' if desired==1 else 'SELL'} "
          f"(trend {'up' if desired==1 else 'down'}, H4 xover {latest_time})", flush=True)
    res, why = place(mt5, name, "BUY" if desired == 1 else "SELL",
                     min(LOT, MAX_LOT), sl, point, stops)
    if res is None:
        print(f"[sb] {name}: OPEN FAILED {why}", flush=True)
    else:
        print(f"[sb] {name}: OPENED {'BUY' if desired==1 else 'SELL'} {res['volume']} "
              f"@ {res['price']:.5f} SL={sl:.5f}", flush=True)


def main():
    from multi_bot.executor import initialize, _mt5
    ok, why = initialize(retries=4, delay=6.0)
    if not ok:
        print("[sb] init failed:", why, flush=True)
        return 1
    try:
        mt5 = _mt5()
        acc = mt5.account_info()
        expected = int(os.environ.get("MT5_LOGIN", "0") or 0)
        match = bool(acc is not None and int(acc.login) == expected)
        print(f"[sb] account_match={match} equity={float(acc.equity) if acc else 0:.2f}", flush=True)
        print(f"[sb] config symbols={len(SYMBOLS)} slPips={SL_PIPS} "
              f"trendCandles={TREND_CANDLES} dryRun={DRY_RUN}", flush=True)
        for base in SYMBOLS:
            try:
                process_symbol(mt5, base, None)
            except Exception as exc:
                print(f"[sb] {base} error: {type(exc).__name__}: {exc}", flush=True)
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
