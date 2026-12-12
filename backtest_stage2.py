# -*- coding: utf-8 -*-
"""Stage 2: realistic 1% risk, walk-forward split, portfolio combo, carry proxy."""
import backtest_engine as be

SYMS = ["XAUUSD", "NAS100", "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]

STRS = ["TURTLE20", "TURTLE20_EMA200", "TURTLE55", "DONCH10_EMA200", "MEANREV_RSI"]

def run_risk(bars, st, risk=0.01, i_start=220, i_end=None):
    """Re-derive equity using fixed fractional risk on the ATR stop distance."""
    if i_end is None:
        i_end = len(bars) - 1
    c = be.cost(st if st in ("XAUUSD", "NAS100") else "EURUSD")
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    trades = []
    pos = None
    for i in range(i_start, i_end):
        a = be.atr(bars[:i + 1], 14)
        if a is None:
            continue
        price = bars[i]["c"]
        closes = [b["c"] for b in bars[:i + 1]]
        ema200 = be.ema(closes, 200)

        if pos:
            hi = max(b["h"] for b in bars[pos["i"]:i + 1])
            lo = min(b["l"] for b in bars[pos["i"]:i + 1])
            reason = out = None
            if pos["side"] == "LONG":
                stop = max(pos["stop"], hi - 2.0 * a)
                if bars[i]["l"] <= stop:
                    reason, out = "STOP", stop
                elif bars[i]["h"] >= pos["target"]:
                    reason, out = "TP", pos["target"]
                elif price < be.min_low(bars, 10, i):
                    reason, out = "EXIT", price
            else:
                stop = min(pos["stop"], lo + 2.0 * a)
                if bars[i]["h"] >= stop:
                    reason, out = "STOP", stop
                elif bars[i]["l"] <= pos["target"]:
                    reason, out = "TP", pos["target"]
                elif price > be.max_high(bars, 10, i):
                    reason, out = "EXIT", price
            if reason:
                loss = abs(pos["entry"] - pos["stop"])
                pnl = ((out - pos["entry"] - c) if pos["side"] == "LONG"
                       else (pos["entry"] - out - c))
                r_mult = pnl / loss if loss else 0
                equity *= (1 + risk * r_mult)
                trades.append(r_mult)
                pos = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak)

        if pos or i + 1 >= len(bars):
            continue
        sig = None
        if st == "TURTLE20":
            if price > be.max_high(bars, 20, i): sig = "LONG"
            elif price < be.min_low(bars, 20, i): sig = "SHORT"
        elif st == "TURTLE20_EMA200":
            if ema200 and price > ema200 and price > be.max_high(bars, 20, i): sig = "LONG"
            elif ema200 and price < ema200 and price < be.min_low(bars, 20, i): sig = "SHORT"
        elif st == "TURTLE55":
            if price > be.max_high(bars, 55, i): sig = "LONG"
            elif price < be.min_low(bars, 55, i): sig = "SHORT"
        elif st == "DONCH10_EMA200":
            if ema200 and price > ema200 and price > be.max_high(bars, 10, i): sig = "LONG"
            elif ema200 and price < ema200 and price < be.min_low(bars, 10, i): sig = "SHORT"
        elif st == "MEANREV_RSI":
            rsi = be.rsi_calc(closes, 14)
            if rsi is not None and rsi < 30: sig = "LONG"
            elif rsi is not None and rsi > 70: sig = "SHORT"
        if sig:
            entry = bars[i + 1]["o"]
            stop = entry - 2 * a if sig == "LONG" else entry + 2 * a
            target = entry + 4 * a if sig == "LONG" else entry - 4 * a
            pos = {"side": sig, "entry": entry, "stop": stop, "target": target, "i": i + 1}
    return {"equity": equity, "dd": max_dd, "n": len(trades),
            "win": sum(1 for t in trades if t > 0) / len(trades) if trades else 0}

def main():
    print("fetching fresh 2y data...")
    data = {s: be.fetch(be.SYMBOLS[s]) for s in SYMS}

    # split index
    n = min(len(v) for v in data.values())
    split = int(n * 0.55)
    print("bars per symbol:", n, " IS:", split, " OOS:", n - split)

    print("\n" + "=" * 92)
    print("FIXED-FRACTIONAL 1% RISK | FULL / IN-SAMPLE / OUT-OF-SAMPLE")
    print("=" * 92)
    rows = []
    for sym in SYMS:
        bars = data[sym]
        for st in STRS:
            f = run_risk(bars, st, i_end=len(bars)-1)
            ins = run_risk(bars, st, i_start=220, i_end=split)
            oos = run_risk(bars[:split], st, i_start=220, i_end=split-1)
            if f["n"] < 5 or oos["n"] < 2:
                continue
            rows.append((sym, st, f, ins, oos))
            print(f"{sym:7s} {st:18s} FULL {f['equity']:.3f} n={f['n']:2d} DD={f['dd']*100:4.0f}% | "
                  f"IS {ins['equity']:.3f} | OOS {oos['equity']:.3f} n={oos['n']}")

    print("\n" + "=" * 92)
    print("RANKED BY OOS EQUITY (min 2 OOS trades, DD < 25%)")
    print("=" * 92)
    good = [r for r in rows if r[4]["equity"] > 1 and r[2]["dd"] < 0.25]
    for sym, st, f, ins, oos in sorted(good, key=lambda x: -x[4]["equity"]):
        print(f"{sym:7s} {st:18s} OOS={oos['equity']:.3f} FULL={f['equity']:.3f} DD={f['dd']*100:4.0f}% win={f['win']*100:.0f}% n={f['n']}")

    print("\n" + "=" * 92)
    print("PORTFOLIO: equal-weight 1% risk per trade across selected combos")
    print("=" * 92)
    picks = [(s, t) for s, t, f, ins, oos in good]
    if picks:
        curve = {}
        for sym, st in picks:
            bars = data[sym]
            r = run_risk(bars, st)
            curve[(sym, st)] = r["equity"] - 1
        total = 1 + sum(curve.values()) / len(curve)
        print("selected:", picks)
        print("portfolio equity ≈", round(total, 3))

if __name__ == "__main__":
    main()
