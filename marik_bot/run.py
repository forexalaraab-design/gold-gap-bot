# -*- coding: utf-8 -*-
"""marik_bot/run.py — MARIK polling bot for GitHub Actions (MT5)."""
import os
import sys
import json
import math
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from multi_bot import config  # noqa: E402  (secrets / terminal path / data dir)

import numpy as np  # noqa: E402

MAGIC = 20261207
SYMBOLS = [s.strip().upper() for s in os.environ.get("MARIK_SYMBOLS", "USDJPY,EURUSD").split(",") if s.strip()]
SUFFIX = (config.MT5_SYMBOL_SUFFIX or "").upper()

# --- strategy / risk (env overrides the .set values) ---
SL_ATR = float(os.environ.get("MARIK_SL_ATR", "1.0"))
TP_ATR = float(os.environ.get("MARIK_TP_ATR", "2.0"))
MIN_STOP_POINTS = int(os.environ.get("MARIK_MIN_STOP_POINTS", "20"))
MAX_SPREAD_POINTS = int(os.environ.get("MARIK_MAX_SPREAD_POINTS", "20"))
COMMISSION_POINTS = int(os.environ.get("MARIK_COMMISSION_POINTS", "7"))
LOT = float(os.environ.get("MARIK_LOT", "0.01"))
MAX_LOT = float(config.MAX_LOT or 0.01)

TRAIL_START_ATR = float(os.environ.get("MARIK_TRAIL_START_ATR", "1.0"))
TRAIL_STEP_ATR = float(os.environ.get("MARIK_TRAIL_STEP_ATR", "0.5"))
TRAIL_MIN_POINTS = int(os.environ.get("MARIK_TRAIL_MIN_POINTS", "10"))

BB_PERIOD = int(os.environ.get("MARIK_BB_PERIOD", "20"))
BB_DEV = float(os.environ.get("MARIK_BB_DEV", "2.0"))
RSI_PERIOD = int(os.environ.get("MARIK_RSI_PERIOD", "7"))
RSI_OS = float(os.environ.get("MARIK_RSI_OS", "25.0"))
RSI_OB = float(os.environ.get("MARIK_RSI_OB", "75.0"))
EMA200_P = int(os.environ.get("MARIK_EMA200", "200"))
EMA20_P = int(os.environ.get("MARIK_EMA20", "20"))
EMA50_P = int(os.environ.get("MARIK_EMA50", "50"))
DONCHIAN_P = int(os.environ.get("MARIK_DONCHIAN", "10"))
BREAKOUT_VOL = float(os.environ.get("MARIK_BREAKOUT_VOL", "1.2"))

SESS_START = int(os.environ.get("MARIK_SESSION_START", "8"))
SESS_END = int(os.environ.get("MARIK_SESSION_END", "20"))
NO_TRADE_BEFORE_CLOSE = int(os.environ.get("MARIK_NO_TRADE_BEFORE_CLOSE", "60"))

DRY_RUN = os.environ.get("MARIK_DRY_RUN", "0") == "1"
STATE_FILE = os.path.join(config.DATA_DIR, "marik_state.json")
TRADES_FILE = os.path.join(config.DATA_DIR, "marik_trades.csv")


# ------------------------------------------------------------------ indicators
def wilder_atr(h, l, c, n=14):
    tr = np.empty(len(c))
    tr[0] = h[0] - l[0]
    for i in range(1, len(c)):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    out = np.full(len(c), np.nan)
    if len(c) < n:
        return out
    a = float(np.mean(tr[:n]))
    out[n - 1] = a
    for i in range(n, len(c)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def ema(arr, n):
    out = np.full(len(arr), np.nan)
    if len(arr) < n:
        return out
    k = 2.0 / (n + 1.0)
    a = float(np.mean(arr[:n]))
    out[n - 1] = a
    for i in range(n, len(arr)):
        a = arr[i] * k + a * (1.0 - k)
        out[i] = a
    return out


def rsi_wilder(c, n=7):
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    g = np.maximum(np.diff(c[:n + 1]), 0.0)
    ls = np.maximum(np.diff(c[:n + 1]) * -1.0, 0.0)
    ag, al = float(np.mean(g)), float(np.mean(ls))
    out[n] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        gg, ll = max(d, 0.0), max(-d, 0.0)
        ag = (ag * (n - 1) + gg) / n
        al = (al * (n - 1) + ll) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def bb(h, l, c, period=20, dev=2.0):
    out = []
    for i in range(len(c)):
        if i < period - 1:
            out.append((np.nan, np.nan))
            continue
        w = c[i - period + 1:i + 1]
        m = float(np.mean(w))
        sd = float(np.std(w, ddof=0))
        out.append((m - dev * sd, m + dev * sd))
    return out


# ------------------------------------------------------------------ signal
def decide(ask, point, x):
    """x: dict of values computed on the LAST CLOSED bar (+ current ask)."""
    buy = (ask > x["ema200"] and x["close1"] < x["bb_lo"] and
           x["rsi_now"] < RSI_OS and ask > x["high1"] + point)
    sell = (ask < x["ema200"] and x["close1"] > x["bb_up"] and
            x["rsi_now"] > RSI_OB and ask < x["low1"] - point)
    if not buy and not sell and USE_B:
        bo = (x["ema20"] > x["ema50"] and ask > x["d_hi"] + point and
              x["range1"] > BREAKOUT_VOL * x["atr"])
        so = (x["ema20"] < x["ema50"] and ask < x["d_lo"] - point and
              x["range1"] > BREAKOUT_VOL * x["atr"])
        buy, sell = bo, so
    return "BUY" if buy else ("SELL" if sell else None)


USE_B = os.environ.get("MARIK_STRATEGY_B", "0") == "1"


def analyse(h, l, c):
    """Returns dict with signal inputs on the last closed bar, or None."""
    n = len(c)
    if n < max(EMA200_P, BB_PERIOD, DONCHIAN_P) + 5:
        return None
    atr_a = wilder_atr(h, l, c, 14)
    e200 = ema(c, EMA200_P)
    e20 = ema(c, EMA20_P)
    e50 = ema(c, EMA50_P)
    rsi_a = rsi_wilder(c, RSI_PERIOD)
    bbs = bb(h, l, c, BB_PERIOD, BB_DEV)

    k = n - 2  # last CLOSED bar
    if np.isnan(atr_a[k]) or np.isnan(e200[k]) or np.isnan(rsi_a[n - 1]):
        return None
    bb_lo, bb_up = bbs[k]
    d_hi = float(np.max(h[k - DONCHIAN_P + 1:k + 1]))
    d_lo = float(np.min(l[k - DONCHIAN_P + 1:k + 1]))
    return {
        "atr": float(atr_a[k]),
        "ema200": float(e200[k]),
        "ema20": float(e20[k]),
        "ema50": float(e50[k]),
        "rsi_now": float(rsi_a[n - 1]),
        "bb_lo": float(bb_lo), "bb_up": float(bb_up),
        "close1": float(c[k]), "high1": float(h[k]), "low1": float(l[k]),
        "range1": float(h[k] - l[k]),
        "d_hi": d_hi, "d_lo": d_lo,
    }


# ------------------------------------------------------------------ session
def session_ok(server_dt):
    hour = server_dt.hour
    if hour < SESS_START or hour >= SESS_END:
        return False
    if (SESS_END - hour) * 60 <= NO_TRADE_BEFORE_CLOSE:
        return False
    return True


# ------------------------------------------------------------------ state
def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"positions": {}}


def save_state(st):
    try:
        config.ensure_data_dir()
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_FILE)
    except Exception as exc:
        print("[marik] state save failed:", exc, flush=True)


# ------------------------------------------------------------------ trading
def resolve_symbol(base, mt5):
    cands = [base]
    if SUFFIX:
        cands.append(SUFFIX + base)
    for sfx in (".raw", ".m", ".pro", ".raw.m"):
        cands.append(base + sfx)
    for name in cands:
        try:
            if mt5.symbol_select(name, True):
                info = mt5.symbol_info(name)
                if info is not None and info.visible:
                    return name
        except Exception:
            continue
    return None


def sym_point(mt5, name):
    info = mt5.symbol_info(name)
    return float(getattr(info, "point", 0.0) or 0.0)


def session_server_time(mt5, name):
    try:
        t = mt5.symbol_info_tick(name).time
        if t:
            return datetime.fromtimestamp(t, tz=timezone.utc)
    except Exception:
        pass
    return datetime.now(timezone.utc)


def place(mt5, name, side, lots, sl, tp, point, stops_level):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return None, "no_tick"
    price = float(tick.ask if side == "BUY" else tick.bid)
    digits = int(mt5.symbol_info(name).digits)
    if side == "BUY" and not (sl < price < tp):
        return None, "bad_stops_buy"
    if side == "SELL" and not (sl > price > tp):
        return None, "bad_stops_sell"
    if stops_level > 0 and (abs(price - sl) < stops_level * point or abs(tp - price) < stops_level * point):
        return None, "stops_too_close"
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(lots),
        "type": mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL,
        "price": round(price, digits),
        "sl": round(sl, digits),
        "tp": round(tp, digits),
        "deviation": 10,
        "magic": MAGIC,
        "comment": "MARIK",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if DRY_RUN:
        print("[marik][DRY] would open", side, lots, name, req["price"], req["sl"], req["tp"], flush=True)
        return {"order": 0, "price": req["price"], "volume": lots}, "dry_run"
    chk = mt5.order_check(req)
    if chk is None or int(getattr(chk, "retcode", -1)) != 0:
        return None, f"order_check:{getattr(chk, 'retcode', None) if chk else mt5.last_error()}"
    res = mt5.order_send(req)
    if res is None or int(res.retcode) != int(mt5.TRADE_RETCODE_DONE):
        return None, f"order_send:{getattr(res, 'retcode', None) if res else mt5.last_error()}"
    return {"order": res.order, "price": res.price, "volume": res.volume}, "ok"


def modify_sl(mt5, name, ticket, sl, tp):
    if DRY_RUN:
        return True
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": name,
        "position": int(ticket),
        "sl": round(float(sl), int(mt5.symbol_info(name).digits)),
        "tp": round(float(tp), int(mt5.symbol_info(name).digits)),
    }
    res = mt5.order_send(req)
    return res is not None and int(res.retcode) == int(mt5.TRADE_RETCODE_DONE)


def manage_position(mt5, name, pos, st, point, cfg):
    ticket = int(pos.ticket)
    entry = float(pos.price_open)
    sl = float(pos.sl) if pos.sl > 0 else 0.0
    tp = float(pos.tp)
    is_buy = int(pos.type) == int(mt5.ORDER_TYPE_BUY)
    mark = float(mt5.symbol_info_tick(name).bid if is_buy else mt5.symbol_info_tick(name).ask)

    wm = st["positions"].get(str(ticket), {"high": mark if is_buy else 0.0,
                                          "low": mark if not is_buy else 0.0})
    if is_buy:
        wm["high"] = max(float(wm.get("high", 0.0)), mark)
    else:
        wm["low"] = min(float(wm.get("low", 0.0) or 1e18), mark)
    st["positions"][str(ticket)] = wm

    if is_buy:
        profit_pts = (mark - entry) / point
        if profit_pts < max(TRAIL_MIN_POINTS, TRAIL_START_ATR * cfg["atr"]):
            return
        be = entry + COMMISSION_POINTS * point
        cand = be if (sl <= 0 or sl < be) else sl
        cand = max(cand, wm["high"] - TRAIL_STEP_ATR * cfg["atr"] * point)
        if cand > be and cand < mark - point:
            if modify_sl(mt5, name, ticket, cand, tp):
                print(f"[marik] trailing BUY {ticket} -> {cand:.5f}", flush=True)
    else:
        profit_pts = (entry - mark) / point
        if profit_pts < max(TRAIL_MIN_POINTS, TRAIL_START_ATR * cfg["atr"]):
            return
        be = entry - COMMISSION_POINTS * point
        cand = be if (sl <= 0 or sl > be) else sl
        cand = min(cand, wm["low"] + TRAIL_STEP_ATR * cfg["atr"] * point)
        if cand < be and cand > mark + point:
            if modify_sl(mt5, name, ticket, cand, tp):
                print(f"[marik] trailing SELL {ticket} -> {cand:.5f}", flush=True)


def log_trade(row):
    try:
        config.ensure_data_dir()
        new = not os.path.exists(TRADES_FILE)
        import csv
        with open(TRADES_FILE, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["ts_utc", "symbol", "side", "lots", "entry", "sl", "tp", "order", "note"])
            w.writerow(row)
    except Exception as exc:
        print("[marik] trade log failed:", exc, flush=True)


def run_symbol(mt5, base, st):
    name = resolve_symbol(base, mt5)
    if name is None:
        print(f"[marik] symbol not found: {base}", flush=True)
        return
    info = mt5.symbol_info(name)
    point = sym_point(mt5, name)
    if point <= 0:
        return
    stops_level = max(float(getattr(info, "trade_stops_level", 0) or 0),
                     float(getattr(info, "trade_freeze_level", 0) or 0))

    rates = (mt5.copy_rates_from_pos(name, mt5.TIMEFRAME_M5, 0, 400)
                 if hasattr(mt5, "copy_rates_from_pos")
                 else mt5.copy_rates(name, mt5.TIMEFRAME_M5, 0, 400))
    if rates is None or len(rates) < 250:
        print(f"[marik] {name}: not enough bars", flush=True)
        return
    h = rates["high"].astype(float)
    l = rates["low"].astype(float)
    c = rates["close"].astype(float)
    x = analyse(h, l, c)
    if x is None:
        print(f"[marik] {name}: warm-up", flush=True)
        return
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return
    print(f"[marik] {name}: bars={len(c)} atr={x['atr']:.6f} rsi={x['rsi_now']:.1f} "
          f"spread={(float(tick.ask)-float(tick.bid))/point:.1f}pt", flush=True)
    ask = float(tick.ask)
    spread_pts = (ask - float(tick.bid)) / point
    if spread_pts > MAX_SPREAD_POINTS:
        print(f"[marik] {name}: spread {spread_pts:.1f} > {MAX_SPREAD_POINTS}", flush=True)
        return

    srv = session_server_time(mt5, name)
    if not session_ok(srv):
        print(f"[marik] {name}: session off ({srv:%H:%S} server)", flush=True)
        return

    positions = [p for p in (mt5.positions_get() or []) if p.symbol.upper() == name.upper() and int(p.magic) == MAGIC]
    for pos in positions:
        manage_position(mt5, name, pos, st, point, {"atr": x["atr"]})

    if positions:
        print(f"[marik] {name}: position open ({len(positions)}), no new entry", flush=True)
        return

    side = decide(ask, point, x)
    if side is None:
        print(f"[marik] {name}: no signal (rsi={x['rsi_now']:.1f} atr={x['atr']:.1f})", flush=True)
        return

    sl_dist = max(SL_ATR * x["atr"], MIN_STOP_POINTS * point)
    tp_dist = max(TP_ATR * x["atr"], MIN_STOP_POINTS * point)
    if side == "BUY":
        sl = ask - sl_dist
        tp = ask + tp_dist
    else:
        bid = float(tick.bid)
        sl = bid + sl_dist
        tp = bid - tp_dist

    res, why = place(mt5, name, side, min(LOT, MAX_LOT), sl, tp, point, stops_level)
    if res is None:
        print(f"[marik] {name}: {side} FAILED {why}", flush=True)
        return
    print(f"[marik] {name}: OPENED {side} {res['volume']} @ {res['price']:.5f} sl={sl:.5f} tp={tp:.5f}", flush=True)
    log_trade([datetime.now(timezone.utc).isoformat(), name, side, res["volume"],
               res["price"], sl, tp, res.get("order", 0), "opened"])


def main():
    ok, why = executor_init()
    if not ok:
        print("[marik] init failed:", why, flush=True)
        return 1
    try:
        st = load_state()
        acc = mt5().account_info()
        expected = int(os.environ.get("MT5_LOGIN", "0") or 0)
        match = bool(acc is not None and int(acc.login) == expected)
        print(f"[marik] account_match={match} equity={float(acc.equity) if acc else 0:.2f}", flush=True)
        print(f"[marik] config symbols={len(SYMBOLS)} strategyB={USE_B} "
              f"session={SESS_START}-{SESS_END} block={NO_TRADE_BEFORE_CLOSE} dryRun={DRY_RUN}", flush=True)
        for base in SYMBOLS:
            try:
                run_symbol(mt5(), base, st)
            except Exception as exc:
                print(f"[marik] {base} error: {type(exc).__name__}: {exc}", flush=True)
        save_state(st)
    finally:
        mt5().shutdown()
    return 0


def mt5():
    from multi_bot.executor import _mt5
    return _mt5()


def executor_init():
    from multi_bot.executor import initialize
    return initialize(retries=4, delay=6.0)


if __name__ == "__main__":
    sys.exit(main())
