# -*- coding: utf-8 -*-
"""Currency Strength Reversal backtest on 8 majors (FX only, no gold)."""
import backtest_engine as be
from math import log

CCYS = ["USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD"]
PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]

def logret(bars, i):
    if i < 1:
        return 0.0
    return log(bars[i]["c"] / bars[i-1]["c"])

def currency_strength(data, i, lookback=20):
    """Average signed log return per currency over last `lookback` bars."""
    scores = {c: [] for c in CCYS}
    for sym, bars in data.items():
        base, quote = sym[:3], sym[3:]
        for k in range(max(1, i - lookback + 1), i + 1):
            r = logret(bars, k)
            scores[base].append(r)
            scores[quote].append(-r)
    return {c: (sum(v)/len(v) if v else 0.0) for c, v in scores.items()}

def run_strength_reversal(data, lookback=20, hold=12, cost=0.00012,
                          risk=0.01, i_start=220, i_end=None, reverse=True):
    n = min(len(b) for b in data.values())
    if i_end is None:
        i_end = n - 1
    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades = []
    pos = None  # {'base','quote','entry_i','z_entry'}

    for i in range(i_start, i_end):
        if pos:
            held = i - pos["entry_i"]
            if held >= hold:
                # We trade the direct pair. side=LONG means buy base/sell quote;
                # side=SHORT means sell base/buy quote. Compute real price move.
                b = data[pos["pair"]]
                entry_p = b[pos["entry_i"]]["c"]
                exit_p = b[i]["c"]
                if pos["side"] == "LONG":
                    pnl = (exit_p - entry_p) / entry_p
                else:
                    pnl = (entry_p - exit_p) / entry_p
                pnl -= 2 * cost
                equity *= (1 + risk * pnl / 0.01)
                trades.append(pnl)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos:
            continue
        strength = currency_strength(data, i, lookback)
        ranked = sorted(strength.items(), key=lambda x: x[1])
        # reverse=True: buy weakest (lowest rank), sell strongest
        if reverse:
            long_c = ranked[0][0]     # buy weakest
            short_c = ranked[-1][0]   # sell strongest
        else:
            long_c = ranked[-1][0]    # buy strongest
            short_c = ranked[0][0]    # sell weakest
        # find a direct pair; side is determined by which currency is the BASE
        pair = side = None
        if long_c + short_c in data:
            pair, side = long_c + short_c, "LONG"   # base=long_c -> buying base
        elif short_c + long_c in data:
            pair, side = short_c + long_c, "SHORT"  # base=short_c -> selling base
        if pair:
            pos = {"pair": pair, "side": side, "entry_i": i}

    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0}

if __name__ == "__main__":
    print("fetching FX-only data...")
    data = {s: be.fetch(be.SYMBOLS[s]) for s in PAIRS}
    n = min(len(b) for b in data.values())
    print("bars:", n)
    split = int(n * 0.55)
    print("IS:", split, "OOS:", n-split)

    print("\n" + "=" * 84)
    print("CURRENCY STRENGTH REVERSAL (FX majors only, 1% risk, costs)")
    print("=" * 84)
    for lookback in [5, 10, 14, 20]:
        for hold in [5, 10, 12, 20]:
            for rev in [True, False]:
                f = run_strength_reversal(data, lookback, hold, i_start=220, reverse=rev)
                ins = run_strength_reversal(data, lookback, hold, i_start=220, i_end=split, reverse=rev)
                oos = run_strength_reversal(data, lookback, hold, i_start=split, i_end=n-1, reverse=rev)
                if f["n"] < 3:
                    continue
                tag = "REVERSE" if rev else "FOLLOW"
                print(f"look={lookback:2d} hold={hold:2d} {tag:7s} "
                      f"FULL={f['equity']:.3f} IS={ins['equity']:.3f} OOS={oos['equity']:.3f} "
                      f"n={f['n']:2d} win={f['win']*100:4.0f}% DD={f['dd']*100:4.1f}%")
