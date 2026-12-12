# -*- coding: utf-8 -*-
"""ai_bot_v2 — AI decision layer backtest on Connors 5-day signals.
Tests whether an AI-style regime/risk filter improves the base signal.
"""
import backtest_engine as be
from backtest_connors import ibs, sma, min_low, run_connors

def regime(bars, i):
    """Classify market state using ATR percentile + trend + ADX-lite."""
    closes = [b["c"] for b in bars[:i + 1]]
    if len(closes) < 220:
        return "unknown"
    a = be.atr(bars[:i + 1], 14)
    if a is None:
        return "unknown"
    # ATR percentile over last 100 bars
    atrs = []
    for k in range(len(bars) - 100, len(bars)):
        if k < 15:
            continue
        ak = be.atr(bars[:k + 1], 14)
        if ak:
            atrs.append(ak)
    pct = sum(1 for x in atrs if x <= a) / len(atrs) if atrs else 0.5
    sma200 = sma(closes, 200)
    trend = "up" if (sma200 and closes[-1] > sma200) else "down"
    # volatility regime
    if pct < 0.2:
        vol = "compression"
    elif pct > 0.8:
        vol = "expansion"
    else:
        vol = "normal"
    return trend, vol, pct

def run_ai_layer(bars, cost, risk=0.01, i_start=220, i_end=None,
                 skip_expansion=True, skip_downtrend=True, half_risk_in_compression=False):
    """Connors entry + AI-style filters that veto / scale trades."""
    if i_end is None:
        i_end = len(bars) - 1
    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades = []
    pos = None

    for i in range(i_start, i_end):
        price = bars[i]["c"]
        closes = [b["c"] for b in bars[:i + 1]]
        s200 = sma(closes, 200)

        if pos:
            held = i - pos["entry_i"]
            low_since = min(b["l"] for b in bars[pos["entry_i"]:i + 1])
            stop_price = pos["entry"] * 0.98
            reason = out = None
            if low_since <= stop_price:
                reason, out = "STOP", stop_price
            elif held >= 5:
                reason, out = "TIME", price
            if reason:
                pnl = (out - pos["entry"] - cost) / pos["entry"]
                r = pnl / 0.02
                equity *= (1 + pos["risk"] * r)
                trades.append(r)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos or i + 1 >= len(bars):
            continue

        cond = (price < min_low(bars, 5, i)) and (ibs(bars[i]) < 0.25)
        if not cond or (s200 and price <= s200):
            continue

        reg = regime(bars, i)
        if reg == "unknown":
            continue
        trend, vol, pct = reg
        if skip_expansion and vol == "expansion":
            continue
        if skip_downtrend and trend == "down":
            continue

        r = risk
        if half_risk_in_compression and vol == "compression":
            r = risk * 0.5
        pos = {"entry": bars[i + 1]["o"], "entry_i": i + 1, "risk": r}

    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0,
            "avg_r": sum(trades) / len(trades) if trades else 0}

if __name__ == "__main__":
    syms = ["NAS100", "USDJPY", "GBPUSD", "AUDUSD", "EURUSD", "USDCAD", "NZDUSD"]
    print("fetching 2y data...")
    data = {s: be.fetch(be.SYMBOLS[s]) for s in syms}
    n = min(len(v) for v in data.values())
    split = int(n * 0.55)
    print("bars:", n, "IS:", split, "OOS:", n - split)

    configs = [
        ("BASE (no AI)", dict(skip_expansion=False, skip_downtrend=False, half_risk_in_compression=False)),
        ("AI: skip expansion", dict(skip_expansion=True, skip_downtrend=False, half_risk_in_compression=False)),
        ("AI: skip expansion+downtrend", dict(skip_expansion=True, skip_downtrend=True, half_risk_in_compression=False)),
        ("AI: full (skip+half risk)", dict(skip_expansion=True, skip_downtrend=True, half_risk_in_compression=True)),
    ]
    print("\n" + "=" * 100)
    print("AI LAYER BACKTEST — Connors 5-day base vs AI veto/sizing (1% risk, costs)")
    print("=" * 100)
    for s in syms:
        bars = data[s]
        c = be.cost("NAS100" if s == "NAS100" else "EURUSD")
        print(f"\n{s}:")
        for name, kw in configs:
            f = run_ai_layer(bars, c, i_start=220, **kw)
            ins = run_ai_layer(bars, c, i_start=220, i_end=split, **kw)
            oos = run_ai_layer(bars, c, i_start=split, i_end=n - 1, **kw)
            print(f"  {name:32s} FULL={f['equity']:.3f} IS={ins['equity']:.3f} OOS={oos['equity']:.3f} "
                  f"n={f['n']:2d} win={f['win']*100:4.0f}% avgR={f['avg_r']:+.3f} DD={f['dd']*100:4.1f}%")
