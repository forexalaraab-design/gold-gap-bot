# -*- coding: utf-8 -*-
"""sb_bot/run.py — H4 trend filter + H1 stochastic crossover (GitHub Actions poller).

Rules (from the video):
- H4: Stochastic (14,3,3) K>D = uptrend / K<D = downtrend (trend filter).
- Stochastic (14,3,3) on H1: latest crossover after the H4 trend turn, after candle close -> entry.
- Exit: opposite H1 crossover after entry. No TP. SL = 50 pips beyond entry.
- 20/80: never exit just for an extreme; extremes are confirmation while in trend.
- One position per symbol; no new position until the current one is closed.
"""
import os
import sys
import json
import time
import subprocess
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from multi_bot import config  # noqa: E402

import numpy as np  # noqa: E402

MAGIC = 20261210
SYMBOLS = [s.strip().upper() for s in os.environ.get(
    "SB_SYMBOLS", "EURUSD,GBPUSD,USDJPY,AUDUSD,NZDUSD,USDCAD,EURGBP").split(",") if s.strip()]
SUFFIX = (config.MT5_SYMBOL_SUFFIX or "").upper()

STOCH_K = int(os.environ.get("SB_STOCH_K", "14"))
STOCH_D = int(os.environ.get("SB_STOCH_D", "3"))
STOCH_SLOW = int(os.environ.get("SB_STOCH_SLOW", "3"))
TREND_CANDLES = int(os.environ.get("SB_TREND_CANDLES", "8"))
SL_PIPS = float(os.environ.get("SB_SL_PIPS", "50"))
TP_PIPS = float(os.environ.get("SB_TP_PIPS", "0"))
LOT = float(os.environ.get("SB_LOT", "0.01"))
MAX_LOT = float(config.MAX_LOT or 0.01)
DRY_RUN = os.environ.get("SB_DRY_RUN", "1") == "1"

STATE_FILE = os.path.join(config.DATA_DIR, "sb_state.json")


# ---------------------------------------------------------------- indicators
def sma(arr, n):
    """Simple moving average; NaN-safe (any NaN in the window yields NaN)."""
    out = np.full(len(arr), np.nan)
    if len(arr) < n:
        return out
    for i in range(n - 1, len(arr)):
        w = arr[i - n + 1:i + 1]
        if np.all(~np.isnan(w)):
            out[i] = np.mean(w)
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


def fill_mode(mt5, name):
    info = mt5.symbol_info(name)
    fm = int(getattr(info, "filling_mode", 0) or 0)
    if fm & 1:
        return mt5.ORDER_FILLING_FOK
    if fm & 2:
        return mt5.ORDER_FILLING_IOC
    return mt5.ORDER_FILLING_FOK


def toggle_autotrade():
    """Send Ctrl+E to the terminal window (MT5's Algo Trading shortcut)."""
    ps = r'''
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
}
"@
$p = Get-Process terminal64 | Select-Object -First 1
if ($p) {
  $h = $p.MainWindowHandle
  [W]::ShowWindow($h, 9) | Out-Null
  [W]::SetForegroundWindow($h) | Out-Null
  Start-Sleep -Milliseconds 800
  [System.Windows.Forms.SendKeys]::SendWait("^e")
}
'''
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   capture_output=True)


def print_stats(mt5):
    """Win rate / avg win / avg loss / expectancy from closed deals of this bot."""
    try:
        deals = mt5.get_last_n_deals(500) or []
    except Exception:
        deals = []
    profits = []
    for d in deals:
        try:
            if int(getattr(d, "magic", -1)) != MAGIC:
                continue
            if int(getattr(d, "entry", 0)) not in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY):
                continue
            profits.append(float(getattr(d, "profit", 0) or 0))
        except Exception:
            continue
    if not profits:
        print("[sb] stats: no closed deals yet", flush=True)
        return
    wins = [p for p in profits if p > 0]
    losses = [p for p in profits if p < 0]
    n = len(wins) + len(losses)
    wr = len(wins) / n if n else 0.0
    aw = sum(wins) / len(wins) if wins else 0.0
    al = abs(sum(losses) / len(losses)) if losses else 0.0
    exp = wr * aw - (1 - wr) * al
    print(f"[sb] stats n={n} win={len(wins)} loss={len(losses)} wr={wr:.1%} "
          f"avgWin={aw:.2f} avgLoss={al:.2f} expectancy={exp:.2f} net={sum(profits):.2f}",
          flush=True)


def place(mt5, name, side, lots, sl, point, stops_level):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return None, "no_tick"
    price = float(tick.ask if side == "BUY" else tick.bid)
    info = mt5.symbol_info(name)
    dig = int(info.digits)
    if side == "BUY" and not (sl < price):
        return None, "bad_sl_buy"
    if side == "SELL" and not (sl > price):
        return None, "bad_sl_sell"
    if stops_level > 0 and abs(price - sl) < stops_level * point:
        return None, "stops_too_close"

    tp = 0.0
    if TP_PIPS > 0:
        tp = price + TP_PIPS * pip_size(point) if side == "BUY" else price - TP_PIPS * pip_size(point)

    base = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(lots),
        "type": mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL,
        "price": round(price, dig),
        "sl": round(sl, dig),
        "tp": round(tp, dig),
        "deviation": 20,
        "magic": MAGIC,
        "comment": "SBS",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if DRY_RUN:
        print(f"[sb][DRY] would OPEN {side} {lots} {name} @ {price:.5f} SL={sl:.5f}", flush=True)
        return {"order": 0, "price": price, "volume": lots}, "dry_run"

    fm = int(getattr(info, "filling_mode", 0) or 0)
    cands = []
    for bit, val in ((1, mt5.ORDER_FILLING_FOK), (2, mt5.ORDER_FILLING_IOC)):
        if fm & bit and val not in cands:
            cands.append(val)
    for val in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
        if val not in cands:
            cands.append(val)

    last_err = "no_fill_candidate"
    for filling in cands:
        req = dict(base)
        req["filling"] = filling
        chk = mt5.order_check(req)
        rc = int(getattr(chk, "retcode", -1)) if chk is not None else -1
        if rc != 0:
            last_err = f"check:{rc}"
            continue
        res = mt5.order_send(req)
        if res is not None and int(res.retcode) == int(mt5.TRADE_RETCODE_DONE):
            return {"order": res.order, "price": res.price, "volume": res.volume}, f"ok fill={filling}"
        last_err = f"send:{getattr(res,'retcode',None) if res else mt5.last_error()}"
    return None, last_err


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
        "filling": fill_mode(mt5, name),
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

    h1 = fetch(mt5, name, mt5.TIMEFRAME_H1, 1500)
    h4 = fetch(mt5, name, mt5.TIMEFRAME_H4, 600)
    if h1 is None or len(h1) < 100 or h4 is None or len(h4) < 30:
        print(f"[sb] {name}: not enough history", flush=True)
        return

    h1c = h1["close"].astype(float)
    h1o = h1["open"].astype(float)
    h1_time = h1["time"].astype(int)
    h4c = h4["close"].astype(float)
    h4o = h4["open"].astype(float)
    h4_time = h4["time"].astype(int)

    hk, hd = stochastic(h1["high"].astype(float), h1["low"].astype(float), h1c,
                       STOCH_K, STOCH_D, STOCH_SLOW)
    h_x = crossovers(hk, hd)
    if not h_x:
        print(f"[sb] {name}: no H1 crossovers yet", flush=True)
        return

    # H4 trend filter: Stochastic (14,3,3) — K vs D
    hk4, hd4 = stochastic(h4["high"].astype(float), h4["low"].astype(float), h4c,
                         STOCH_K, STOCH_D, STOCH_SLOW)
    h4_x = crossovers(hk4, hd4)
    if not h4_x:
        print(f"[sb] {name}: no H4 stochastic crossovers yet", flush=True)
        return
    last_h4_i, last_h4_dir = h4_x[-1]
    if hk4[-1] > hd4[-1]:
        desired = 1
    elif hk4[-1] < hd4[-1]:
        desired = -1
    else:
        print(f"[sb] {name}: H4 K/D flat -> skip", flush=True)
        return
    if last_h4_dir != desired:
        print(f"[sb] {name}: H4 stochastic trend not established by latest cross -> skip", flush=True)
        return

    trend_start = int(h4_time[last_h4_i])

    latest_i, latest_dir = h_x[-1]
    latest_time = int(h1_time[latest_i])

    positions = [p for p in (mt5.positions_get() or [])
                 if p.symbol.upper() == name.upper() and int(p.magic) == MAGIC]

    if positions:
        pos = positions[0]
        pos_dir = 1 if pos.type == mt5.POSITION_TYPE_BUY else -1
        if latest_dir != pos_dir and latest_time > int(pos.time):
            print(f"[sb] {name}: EXIT signal (opposite H1 crossover)", flush=True)
            ok, why = close(mt5, name, pos, point)
            print(f"[sb] {name}: close -> {why}", flush=True)
        else:
            print(f"[sb] {name}: in position, no exit yet", flush=True)
        return

    if latest_time <= trend_start:
        print(f"[sb] {name}: latest H1 crossover before H4 stochastic turn", flush=True)
        return
    if latest_dir != desired:
        print(f"[sb] {name}: latest H1 crossover is opposite to H4 stochastic trend -> skip", flush=True)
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
          f"(H4 trend {'up' if desired==1 else 'down'}, H1 xover {latest_time})", flush=True)
    res, why = place(mt5, name, "BUY" if desired == 1 else "SELL",
                     min(LOT, MAX_LOT), sl, point, stops)
    if res is None:
        print(f"[sb] {name}: OPEN FAILED {why}", flush=True)
    else:
        tag = "WOULD OPEN (dry)" if DRY_RUN else "OPENED"
        print(f"[sb] {name}: {tag} {'BUY' if desired==1 else 'SELL'} {res['volume']} "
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
              f"h4Stoch={STOCH_K}/{STOCH_D}/{STOCH_SLOW} dryRun={DRY_RUN}", flush=True)
        ti = mt5.terminal_info()
        print(f"[sb] trade_allowed={getattr(acc, 'trade_allowed', None)} "
              f"terminal_trade_allowed={getattr(ti, 'trade_allowed', None)}", flush=True)
        if not (ti and getattr(ti, "trade_allowed", False)):
            print("[sb] enabling autotrade via Ctrl+E", flush=True)
            toggle_autotrade()
            time.sleep(4)
            ti = mt5.terminal_info()
            print(f"[sb] after toggle terminal_trade_allowed={getattr(ti, 'trade_allowed', None)}", flush=True)
        print_stats(mt5)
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
