# -*- coding: utf-8 -*-
"""Connors 5-day mean reversion backtest - honest methodology."""
import backtest_engine as be

def ibs(bar):
    """Internal Bar Strength: 0 at low, 1 at high."""
    rng = bar["h"] - bar["l"]
    if rng <= 0:
        return 0.5
    return (bar["c"] - bar["l"]) / rng

def sma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / n

def min_low(bars, n, end):
    return min(b["l"] for b in bars[end - n:end])

def run_connors(bars, use_200sma=True, hold_days=5, cost=0.00012,
                risk=0.01, i_start=205, i_end=None):
    """
    Entry: close < 5-day low AND IBS < 0.25 AND (price > 200SMA if filter on)
    Exit: after hold_days bars, or stop 2% against.
    Returns fixed-fractional R-multiple accounting.
    """
    if i_end is None:
        i_end = len(bars) - 1
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    trades = []
    pos = None

    for i in range(i_start, i_end):
        price = bars[i]["c"]
        closes = [b["c"] for b in bars[:i + 1]]
        sma200 = sma(closes, 200) if use_200sma else None

        # manage existing
        if pos:
            held = i - pos["entry_i"]
            low_since = min(b["l"] for b in bars[pos["entry_i"]:i + 1])
            stop_price = pos["entry"] * 0.98
            reason = out = None
            if low_since <= stop_price:
                reason, out = "STOP", stop_price
            elif held >= hold_days:
                reason, out = "TIME", price
            if reason:
                pnl = (out - pos["entry"] - cost) / pos["entry"]
                r = pnl / 0.02  # 2% stop = 1R
                trades.append(r)
                equity *= (1 + risk * r)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos or i + 1 >= len(bars):
            continue

        cond = (price < min_low(bars, 5, i)) and (ibs(bars[i]) < 0.25)
        if use_200sma and sma200 is not None:
            cond = cond and (price > sma200)
        if cond:
            entry = bars[i + 1]["o"]
            pos = {"entry": entry, "entry_i": i + 1}

    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0,
            "avg_r": sum(trades) / len(trades) if trades else 0}

if __name__ == "__main__":
    syms = ["XAUUSD", "NAS100", "EURUSD", "GBPUSD", "USDJPY",
            "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]
    print("fetching 2y daily data...")
    data = {s: be.fetch(be.SYMBOLS[s]) for s in syms}
    n = min(len(v) for v in data.values())
    split = int(n * 0.55)
    print("bars:", n, "IS:", split, "OOS:", n - split)

    print("\n" + "=" * 92)
    print("CONNORS 5-DAY (close<5d low + IBS<0.25 + >200SMA) | FIXED-FRACTIONAL 1% RISK")
    print("=" * 92)
    rows = []
    for s in syms:
        bars = data[s]
        c = be.cost("XAUUSD" if s == "XAUUSD" else ("NAS100" if s == "NAS100" else "EURUSD"))
        for filt in [True, False]:
            f = run_connors(bars, filt, 5, c, 0.01)
            ins = run_connors(bars, filt, 5, c, 0.01, i_start=205, i_end=split)
            # OOS: run on full bars starting after split so 200SMA has history
            oos = run_connors(bars, filt, 5, c, 0.01, i_start=split, i_end=len(bars) - 1)
            if f["n"] < 3:
                continue
            rows.append((s, filt, f, ins, oos))
            tag = "WITH 200SMA" if filt else "NO FILTER"
            print(f"{s:7s} {tag:11s} FULL={f['equity']:.3f} n={f['n']:2d} "
                  f"win={f['win']*100:4.0f}% avgR={f['avg_r']:+.3f} DD={f['dd']*100:4.1f}% | "
                  f"IS={ins['equity']:.3f} OOS={oos['equity']:.3f}")

    print("\n" + "=" * 92)
    print("RANKED BY OOS EQUITY (with 200SMA filter)")
    print("=" * 92)
    good = [r for r in rows if r[1] and r[4]["equity"] > 1 and r[2]["dd"] < 0.15]
    for s, filt, f, ins, oos in sorted(good, key=lambda x: -x[4]["equity"]):
        print(f"{s:7s} OOS={oos['equity']:.3f} FULL={f['equity']:.3f} "
              f"n={f['n']} win={f['win']*100:.0f}% avgR={f['avg_r']:+.3f} DD={f['dd']*100:.1f}%")

    print("\nBuy & hold baseline (2y):")
    for s in syms:
        b = data[s]
        print(f"  {s:7s} {(b[-1]['c']/b[0]['c']-1)*100:+7.1f}%")
