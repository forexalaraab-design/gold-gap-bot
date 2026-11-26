# -*- coding: utf-8 -*-
"""Backtest engine: 2 years daily data, multiple candidate strategies."""
import urllib.request
import urllib.parse
import json
import math
from datetime import datetime, timezone

SYMBOLS = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "USDCHF": "USDCHF=X",
    "AUDUSD": "AUDUSD=X",
    "NZDUSD": "NZDUSD=X",
    "USDCAD": "USDCAD=X",
    "XAUUSD": "GC=F",
    "NAS100": "^NDX",
    "DXY": "DX-Y.NYB",
    "XAGUSD": "SI=F",
}

def fetch(sym, range_="2y", interval="1d"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(sym)
           + "?range=" + range_ + "&interval=" + interval)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
        d = json.loads(raw)["chart"]["result"][0]
        q = d["indicators"]["quote"][0]
        ts = d["timestamp"]
        rows = []
        for i in range(len(ts)):
            o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
            if None in (o, h, l, c):
                continue
            rows.append({"t": ts[i], "o": float(o), "h": float(h), "l": float(l), "c": float(c)})
        return rows
    except Exception:
        return []

def atr(bars, period=14):
    if len(bars) < period + 1:
        return None
    trs = []
    for i in range(1, len(bars)):
        tr = max(bars[i]["h"] - bars[i]["l"],
                 abs(bars[i]["h"] - bars[i - 1]["c"]),
                 abs(bars[i]["l"] - bars[i - 1]["c"]))
        trs.append(tr)
    return sum(trs[-period:]) / period

def ema(vals, period):
    if len(vals) < period:
        return None
    k = 2.0 / (period + 1)
    e = sum(vals[:period]) / period
    for v in vals[period:]:
        e = v * k + e * (1 - k)
    return e

def sma(vals, period):
    if len(vals) < period:
        return None
    return sum(vals[-period:]) / period

def max_high(bars, n, end):
    return max(b["h"] for b in bars[end - n:end])

def min_low(bars, n, end):
    return min(b["l"] for b in bars[end - n:end])

# ---------- cost model ----------
def cost(sym):
    if sym == "XAUUSD":
        return 0.5       # $/oz spread
    if sym == "NAS100":
        return 2.0       # index points
    if sym.endswith("JPY"):
        return 0.02
    return 0.00012      # 1.2 pips FX

def run_strategy(bars, name, risk_pct=0.01, allow_short=True):
    """Generic runner. bar i signal -> fill at bar i open (next day)."""
    if len(bars) < 220:
        return None
    c = cost(name)
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    trades = []
    pos = None  # dict: side, entry, stop, target, bars_held, entry_i

    for i in range(220, len(bars) - 1):
        a = atr(bars[:i + 1], 14)
        if a is None:
            continue
        price = bars[i]["c"]
        closes_all = [b["c"] for b in bars[:i + 1]]
        ema200 = ema(closes_all, 200)

        # manage existing
        if pos:
            hi = max(b["h"] for b in bars[pos["entry_i"]:i + 1])
            lo = min(b["l"] for b in bars[pos["entry_i"]:i + 1])
            exit_reason = None
            exit_price = None
            if pos["side"] == "LONG":
                trail = hi - 2.0 * a
                eff_stop = max(pos["stop"], trail)
                if bars[i]["l"] <= eff_stop:
                    exit_reason, exit_price = "STOP", eff_stop
                elif bars[i]["h"] >= pos["target"]:
                    exit_reason, exit_price = "TP", pos["target"]
                elif price < min_low(bars, 10, i):
                    exit_reason, exit_price = "EXIT10", price
            else:
                trail = lo + 2.0 * a
                eff_stop = min(pos["stop"], trail)
                if bars[i]["h"] >= eff_stop:
                    exit_reason, exit_price = "STOP", eff_stop
                elif bars[i]["l"] <= pos["target"]:
                    exit_reason, exit_price = "TP", pos["target"]
                elif price > max_high(bars, 10, i):
                    exit_reason, exit_price = "EXIT10", price
            if exit_reason:
                if pos["side"] == "LONG":
                    pnl = (exit_price - pos["entry"] - c) / pos["entry"]
                else:
                    pnl = (pos["entry"] - exit_price - c) / pos["entry"]
                equity *= (1 + pnl * 10)  # leverage approx 10x on margin
                trades.append({"side": pos["side"], "pnl": pnl, "reason": exit_reason})
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos:
            continue

        sig = None
        # strategy definitions
        if name == "TURTLE20":
            if price > max_high(bars, 20, i):
                sig = "LONG"
            elif allow_short and price < min_low(bars, 20, i):
                sig = "SHORT"
        elif name == "TURTLE20_EMA200":
            if ema200 and price > ema200 and price > max_high(bars, 20, i):
                sig = "LONG"
            elif allow_short and ema200 and price < ema200 and price < min_low(bars, 20, i):
                sig = "SHORT"
        elif name == "TURTLE55":
            if price > max_high(bars, 55, i):
                sig = "LONG"
            elif allow_short and price < min_low(bars, 55, i):
                sig = "SHORT"
        elif name == "MEANREV_RSI":
            rsi = rsi_calc([b["c"] for b in bars[:i + 1]], 14)
            if rsi is not None and rsi < 30:
                sig = "LONG"
            elif rsi is not None and rsi > 70:
                sig = "SHORT"
        elif name == "DONCH10_EMA200":
            if ema200 and price > ema200 and price > max_high(bars, 10, i):
                sig = "LONG"
            elif allow_short and ema200 and price < ema200 and price < min_low(bars, 10, i):
                sig = "SHORT"

        if sig:
            entry = bars[i + 1]["o"]
            if sig == "LONG":
                stop = entry - 2.0 * a
                target = entry + 4.0 * a
            else:
                stop = entry + 2.0 * a
                target = entry - 4.0 * a
            pos = {"side": sig, "entry": entry, "stop": stop,
                   "target": target, "entry_i": i + 1}

    return {"equity": equity, "max_dd": max_dd, "trades": len(trades),
            "wins": sum(1 for t in trades if t["pnl"] > 0),
            "trades_list": trades}

def rsi_calc(vals, period=14):
    if len(vals) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(vals)):
        d = vals[i] - vals[i - 1]
        gains.append(max(0, d))
        losses.append(max(0, -d))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
    if al == 0:
        return 100.0
    rs = ag / al
    return 100 - 100 / (1 + rs)

def run_generic(bars, st_name, stop_mult=2.0, target_mult=4.0, ema_filter=True, risk=0.01):
    """Donchian breakout with configurable stop/target, fixed-fractional risk."""
    if len(bars) < 220:
        return None
    sym = "XAUUSD" if st_name == "XAUUSD" else "EURUSD"
    c = cost(sym)
    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades = []
    pos = None
    for i in range(220, len(bars) - 1):
        a = atr(bars[:i + 1], 14)
        if a is None:
            continue
        price = bars[i]["c"]
        closes = [b["c"] for b in bars[:i + 1]]
        e200 = ema(closes, 200)
        if pos:
            hi = max(b["h"] for b in bars[pos["i"]:i + 1])
            lo = min(b["l"] for b in bars[pos["i"]:i + 1])
            reason = out = None
            if pos["side"] == "LONG":
                stop = max(pos["stop"], hi - stop_mult * a)
                if bars[i]["l"] <= stop: reason, out = "STOP", stop
                elif bars[i]["h"] >= pos["target"]: reason, out = "TP", pos["target"]
                elif price < min_low(bars, 10, i): reason, out = "EXIT", price
            else:
                stop = min(pos["stop"], lo + stop_mult * a)
                if bars[i]["h"] >= stop: reason, out = "STOP", stop
                elif bars[i]["l"] <= pos["target"]: reason, out = "TP", pos["target"]
                elif price > max_high(bars, 10, i): reason, out = "EXIT", price
            if reason:
                loss = abs(pos["entry"] - pos["stop"])
                pnl = (out - pos["entry"] - c) if pos["side"] == "LONG" else (pos["entry"] - out - c)
                trades.append(pnl / loss if loss else 0)
                equity *= (1 + risk * (pnl / loss if loss else 0))
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)
        if pos: continue
        sig = None
        up = price > max_high(bars, 20, i) and (not ema_filter or (e200 and price > e200))
        dn = price < min_low(bars, 20, i) and (not ema_filter or (e200 and price < e200))
        if up: sig = "LONG"
        elif dn: sig = "SHORT"
        if sig:
            entry = bars[i + 1]["o"]
            stop = entry - stop_mult * a if sig == "LONG" else entry + stop_mult * a
            target = entry + target_mult * a if sig == "LONG" else entry - target_mult * a
            pos = {"side": sig, "entry": entry, "stop": stop, "target": target, "i": i + 1}
    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0}

if __name__ == "__main__":
    print("fetching 2y daily data for", len(SYMBOLS), "symbols...")
    data = {}
    for label, ysym in SYMBOLS.items():
        data[label] = fetch(ysym)
        print(label, len(data[label]))

    strategies = ["TURTLE20", "TURTLE20_EMA200", "TURTLE55",
                  "DONCH10_EMA200", "MEANREV_RSI"]
    print("\n" + "=" * 80)
    print("RESULTS BY SYMBOL x STRATEGY (equity = growth of 1.0 w/ 10x leverage, costs included)")
    print("=" * 80)
    for sym in ["XAUUSD", "NAS100", "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]:
        bars = data[sym]
        if not bars:
            continue
        print("\n", sym)
        for st in strategies:
            r = run_strategy(bars, st)
            if not r:
                continue
            winrate = r["wins"] / r["trades"] * 100 if r["trades"] else 0
            print(f"  {st:18s} equity={r['equity']:.3f} trades={r['trades']:3d} win={winrate:5.1f}% maxDD={r['max_dd']*100:5.1f}%")
