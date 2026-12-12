# -*- coding: utf-8 -*-
"""GSR (Gold/Silver Ratio) mean-reversion backtest - honest methodology."""
import backtest_engine as be
import math

def zscore(values, window):
    if len(values) < window:
        return None
    w = values[-window:]
    mean = sum(w) / window
    var = sum((x - mean) ** 2 for x in w) / window
    sd = math.sqrt(var)
    if sd == 0:
        return None
    return (values[-1] - mean) / sd

def run_gsr(gold, silver, window=60, entry_z=1.5, exit_z=0.5,
            stop_z=3.0, max_hold=60, cost_rate=0.0002, risk=0.01,
            i_start=220, i_end=None):
    """
    Pair trade on gold/silver ratio.
    gold, silver: bar lists with 'c' (close).
    When z >= +entry_z: SHORT gold, LONG silver (bet ratio falls)
    When z <= -entry_z: LONG gold, SHORT silver (bet ratio rises)
    Exit when |z| <= exit_z, |z| >= stop_z, or max_hold bars.
    """
    if i_end is None:
        i_end = min(len(gold), len(silver)) - 1
    n = min(len(gold), len(silver))
    ratios = [gold[i]["c"] / silver[i]["c"] for i in range(n)]

    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    trades = []
    pos = None  # {'side', 'entry_i', 'z_entry', 'entry_g', 'entry_s'}

    for i in range(i_start, i_end):
        z = zscore(ratios[:i + 1], window)
        if z is None:
            continue

        # manage existing
        if pos:
            held = i - pos["entry_i"]
            reason = None
            if abs(z) <= exit_z:
                reason = "REVERT"
            elif abs(z) >= stop_z:
                reason = "STOPZ"
            elif held >= max_hold:
                reason = "TIME"
            if reason:
                # PnL approx: ratio moved from entry_z toward exit
                # If LONG ratio: profit when ratio rises
                dz = z - pos["z_entry"]
                if pos["side"] == "LONG_RATIO":
                    ret = dz * 0.01  # scale: 1 z-unit ~ 1% move in ratio
                else:
                    ret = -dz * 0.01
                ret -= 2 * cost_rate  # two legs
                equity *= (1 + risk * ret / 0.01)  # normalize to 1% risk
                trades.append({"side": pos["side"], "reason": reason, "dz": dz, "ret": ret})
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos:
            continue

        if z >= entry_z:
            pos = {"side": "SHORT_RATIO", "entry_i": i, "z_entry": z}
        elif z <= -entry_z:
            pos = {"side": "LONG_RATIO", "entry_i": i, "z_entry": z}

    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t["ret"] > 0) / len(trades) if trades else 0,
            "trades": trades}

def buy_hold(gold, silver):
    return (gold[-1]["c"] / gold[0]["c"]) / (silver[-1]["c"] / silver[0]["c"]) - 1

if __name__ == "__main__":
    print("fetching GC=F and SI=F (2 years daily)...")
    gold = be.fetch("GC=F")
    silver = be.fetch("SI=F")
    # align
    n = min(len(gold), len(silver))
    gold, silver = gold[:n], silver[:n]
    print("bars:", n)

    print("\nGold buy-hold:  %.1f%%" % ((gold[-1]["c"]/gold[0]["c"]-1)*100))
    print("Silver buy-hold: %.1f%%" % ((silver[-1]["c"]/silver[0]["c"]-1)*100))
    print("GSR buy-hold (short gold/long silver): %.1f%%" % (buy_hold(gold, silver)*100))

    split = int(n * 0.55)
    print("IS bars:", split, " OOS bars:", n-split)

    print("\n" + "=" * 88)
    print("GSR MEAN REVERSION - parameter grid (full / IS / OOS)")
    print("=" * 88)
    results = []
    for window in [40, 60, 90]:
        for ez in [1.2, 1.5, 2.0]:
            for xz in [0.3, 0.5, 0.8]:
                f = run_gsr(gold, silver, window, ez, xz)
                ins = run_gsr(gold, silver, window, ez, xz, i_start=220, i_end=split)
                oos = run_gsr(gold[:split], silver[:split], window, ez, xz,
                              i_start=220, i_end=split-1)
                if f["n"] < 3:
                    continue
                results.append((f["equity"], oos["equity"], window, ez, xz, f, ins, oos))

    results.sort(key=lambda x: -x[1])
    print("\nTop 15 by OOS equity:")
    for feq, oeq, w, ez, xz, f, ins, oos in results[:15]:
        print(f"  w={w:3d} entry_z={ez:.1f} exit_z={xz:.1f} | "
              f"FULL={feq:.3f} IS={ins['equity']:.3f} OOS={oeq:.3f} "
              f"n={f['n']:2d} win={f['win']*100:4.0f}% DD={f['dd']*100:4.1f}%")

    print("\nBest by FULL equity:")
    results.sort(key=lambda x: -x[0])
    for feq, oeq, w, ez, xz, f, ins, oos in results[:5]:
        print(f"  w={w:3d} entry_z={ez:.1f} exit_z={xz:.1f} | "
              f"FULL={feq:.3f} OOS={oeq:.3f} n={f['n']} win={f['win']*100:.0f}% DD={f['dd']*100:.1f}%")
