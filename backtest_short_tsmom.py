# -*- coding: utf-8 -*-
"""Short trades: Connors 1-5 day entry + TSMOM monthly trend filter."""
import backtest_engine as be
from backtest_connors import ibs

def run_short(bars, hold=3, stop_pct=0.02, trend_look=126, use_trend=True,
              cost=0.00012, risk=0.01, i_start=270, i_end=None):
    if i_end is None:
        i_end = len(bars) - 1
    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades = []
    pos = None
    for i in range(i_start, i_end):
        # TSMOM trend: sign of past `trend_look` day return
        trend_up = None
        if use_trend and i >= trend_look:
            trend_up = bars[i]["c"] > bars[i - trend_look]["c"]

        if pos:
            held = i - pos["entry_i"]
            low = min(b["l"] for b in bars[pos["entry_i"]:i+1])
            stop_price = pos["entry"] * (1 - stop_pct)
            reason = out = None
            if low <= stop_price: reason, out = "STOP", stop_price
            elif held >= hold: reason, out = "TIME", bars[i]["c"]
            if reason:
                pnl = (out - pos["entry"] - cost) / pos["entry"]
                equity *= (1 + risk * pnl / stop_pct)
                trades.append(pnl)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)
        if pos or i + 1 >= len(bars): continue
        # Connors-style entry: close below 5-day low + IBS<0.25
        low5 = min(b["l"] for b in bars[i-5:i])
        if bars[i]["c"] >= low5 or ibs(bars[i]) >= 0.25: continue
        if use_trend and trend_up is False: continue  # only long in uptrend
        pos = {"entry": bars[i+1]["o"], "entry_i": i+1}
    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0}

if __name__ == "__main__":
    data = {s: be.fetch(be.SYMBOLS[s], range_="10y") for s in ["NAS100","USDJPY","XAUUSD","AUDUSD","GBPUSD"]}
    for s in data: print(s, len(data[s]))
    print("\n" + "="*90)
    print("SHORT TRADES (1-5 days) + monthly TSMOM filter — 10y, 1% risk, costs")
    print("="*90)
    for s, bars in data.items():
        c = be.cost("NAS100" if s=="NAS100" else ("XAUUSD" if s=="XAUUSD" else "EURUSD"))
        n = len(bars); mid = int(n*0.6)
        best = None
        for hold in [1,2,3,5]:
            for trend in [True, False]:
                for look in [63,126,252]:
                    f = run_short(bars, hold, trend_look=look, use_trend=trend, cost=c, i_start=270)
                    if f["n"] < 10: continue
                    ins = run_short(bars, hold, trend_look=look, use_trend=trend, cost=c, i_start=270, i_end=mid)
                    oos = run_short(bars, hold, trend_look=look, use_trend=trend, cost=c, i_start=mid, i_end=n-1)
                    score = min(ins["equity"], oos["equity"])
                    if best is None or score > best[0]:
                        best = (score, hold, trend, look, f, ins, oos)
        if best:
            score, hold, trend, look, f, ins, oos = best
            print(f"{s:8s} hold={hold} trend={trend} look={look:3d} | "
                  f"FULL={f['equity']:.3f} IS={ins['equity']:.3f} OOS={oos['equity']:.3f} "
                  f"n={f['n']:3d} win={f['win']*100:.0f}% DD={f['dd']*100:.0f}%")
