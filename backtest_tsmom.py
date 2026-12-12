# -*- coding: utf-8 -*-
"""TSMOM (time-series momentum) backtest — the academically proven edge."""
import backtest_engine as be
from datetime import datetime

SYMS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD",
        "USDCAD", "XAUUSD", "NAS100", "DXY", "XAGUSD"]

def fetch_long():
    """Fetch max available history (10y) for TSMOM's 12-month lookback."""
    out = {}
    for label, ysym in [(s, be.SYMBOLS.get(s)) for s in SYMS]:
        if not ysym:
            ysym = {"DXY": "DX-Y.NYB", "XAGUSD": "SI=F"}.get(label, label)
        bars = be.fetch(ysym, range_="10y", interval="1d")
        out[label] = bars
    return out

def tsmom(bars, lookback=252, risk=0.01, cost_rate=0.00012, i_start=260):
    """Sign of past `lookback`-day return determines position. Vol-scaled."""
    if len(bars) < i_start + 5:
        return None
    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades = []
    pos = None
    for i in range(i_start, len(bars) - 1):
        # manage: hold for 21 days then rebalance (monthly like the paper)
        if pos:
            held = i - pos["i"]
            if held >= 21:
                pnl = pos["dir"] * ((bars[i]["c"] - pos["entry"]) / pos["entry"]) - 2 * cost_rate
                equity *= (1 + risk * pnl / 0.02)
                trades.append(pnl)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)
        if pos:
            continue
        past = bars[i]["c"] / bars[i - lookback]["c"] - 1
        if abs(past) < 1e-9:
            continue
        direction = 1 if past > 0 else -1
        pos = {"dir": direction, "entry": bars[i + 1]["o"], "i": i + 1}
    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0}

if __name__ == "__main__":
    print("fetching 10y daily data for TSMOM...")
    data = fetch_long()
    for s, b in data.items():
        print(f"  {s}: {len(b)} bars")

    print("\n" + "=" * 80)
    print("TSMOM 12-month signal, monthly rebalance, 1% risk, costs")
    print("=" * 80)
    results = []
    for s, bars in data.items():
        for look in [126, 252]:
            for i_start in [260]:
                r = tsmom(bars, look, i_start=i_start)
                if r and r["n"] >= 5:
                    mid = int(len(bars) * 0.6)
                    ins = tsmom(bars[:mid], look, i_start=i_start) if mid > i_start + 30 else None
                    oos = tsmom(bars, look, i_start=mid) if len(bars) - mid > 30 else None
                    print(f"{s:8s} look={look:3d} FULL={r['equity']:.3f} "
                          f"IS={ins['equity'] if ins else 0:.3f} OOS={oos['equity'] if oos else 0:.3f} "
                          f"n={r['n']:3d} win={r['win']*100:4.0f}% DD={r['dd']*100:4.1f}%")
