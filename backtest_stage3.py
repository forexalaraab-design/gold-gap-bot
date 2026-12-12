# -*- coding: utf-8 -*-
"""Stage 3: buy-hold baseline, parameter sweep, gap strategy, carry proxy."""
import backtest_engine as be

def buy_hold(bars):
    return bars[-1]["c"] / bars[0]["c"] - 1

def sweep(bars, st_name, ema_filter=True):
    """Try ATR stop multipliers x R targets, full period, 1% risk."""
    best = None
    for sm in [1.5, 2.0, 2.5, 3.0]:
        for tm in [2.0, 3.0, 4.0]:
            r = be.run_generic(bars, st_name, stop_mult=sm, target_mult=tm,
                               ema_filter=ema_filter, risk=0.01)
            if r and (best is None or r["equity"] > best[0]["equity"]):
                best = (r, sm, tm)
    return best

def weekend_gap(bars):
    """Gold weekend gap fade at 50% retrace, 1% risk."""
    c = be.cost("XAUUSD")
    eq = 1.0
    n = wins = 0
    for i in range(1, len(bars)):
        gap = bars[i]["o"] - bars[i-1]["c"]
        a = be.atr(bars[:i], 14)
        if a is None:
            continue
        if abs(gap) < 0.3 * a:
            continue
        # fade: short if gap up, long if gap down, target 50% retrace
        entry = bars[i]["o"]
        target = bars[i-1]["c"] + gap * 0.5
        stop = entry + (gap * 1.0 if gap > 0 else -gap * 1.0)
        outcome = None
        for j in range(i+1, min(i+6, len(bars))):
            if gap > 0:
                if bars[j]["h"] >= stop: outcome = -1; break
                if bars[j]["l"] <= target: outcome = 1; break
            else:
                if bars[j]["l"] <= stop: outcome = -1; break
                if bars[j]["h"] >= target: outcome = 1; break
        if outcome is None:
            outcome = -1  # time stop
        eq *= (1 + 0.01 * outcome)
        n += 1
        wins += 1 if outcome > 0 else 0
    return {"equity": eq, "n": n, "win": wins/n if n else 0}

if __name__ == "__main__":
    print("fetching...")
    data = {s: be.fetch(be.SYMBOLS[s]) for s in
            ["XAUUSD", "NAS100", "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]}
    print("\nBUY & HOLD baseline (2 years)")
    for s, b in data.items():
        print(f"  {s:7s} {buy_hold(b)*100:+7.1f}%")

    print("\nDonchian20 + EMA200 parameter sweep (equity, stop_mult, target_mult)")
    for s in ["XAUUSD", "NAS100", "EURUSD", "AUDUSD", "USDJPY", "USDCAD"]:
        best = sweep(data[s], "TURTLE20_EMA200", ema_filter=True)
        if best:
            r, sm, tm = best
            print(f"  {s:7s} equity={r['equity']:.3f} stop={sm} target={tm} n={r['n']} DD={r['dd']*100:.0f}%")

    print("\nGold weekend gap fade (50% retrace, 1% risk)")
    g = weekend_gap(data["XAUUSD"])
    print(f"  equity={g['equity']:.3f} n={g['n']} win={g['win']*100:.0f}%")

    print("\nCARRY proxy: long AUDUSD / short USDCHF (AUD high yield vs CHF low yield)")
    # daily return differential, no swap数据和
    a = data["AUDUSD"]; c = data["USDCHF"]
    n = min(len(a), len(c))
    ret = [(a[i]["c"]/a[i-1]["c"]-1) - (c[i]["c"]/c[i-1]["c"]-1) for i in range(1, n)]
    print(f"  mean daily spread={sum(ret)/len(ret)*100:+.4f}%  (swap NOT included)")
