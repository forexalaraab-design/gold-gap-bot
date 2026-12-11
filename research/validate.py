# -*- coding: utf-8 -*-
"""Validate a strategy: OOS stats + Monte Carlo + random-entry baseline."""
import sys
import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, ".")
from strategy_backtest import SYMBOLS, run_rsi, run_donchian, run_hull, stats  # noqa: E402

OOS = "2022-01-01"


def monte_carlo(trades, sims=1000, seed=0):
    if not trades:
        return None
    rets = np.array([t[1] for t in trades], dtype=float)
    rng = np.random.default_rng(seed)
    nets = np.empty(sims)
    for i in range(sims):
        s = rng.choice(rets, size=len(rets), replace=True)
        nets[i] = np.prod(1 + s) - 1
    return float(np.mean(nets > 0)), float(np.percentile(nets, 5)), float(np.mean(nets))


def random_net(df, cost, n_trades, hold, start, sims=200, seed=1):
    c = df["Close"].to_numpy()
    lo = max(250, df.index.searchsorted(start))
    hi = len(c) - hold - 1
    if hi <= lo + 10 or n_trades <= 0:
        return None
    rng = np.random.default_rng(seed)
    nets = []
    for _ in range(sims):
        starts = []
        guard = 0
        while len(starts) < n_trades and guard < 20000:
            guard += 1
            i = int(rng.integers(lo, hi))
            if all(abs(i - j) >= hold for j in starts):
                starts.append(i)
        if len(starts) < n_trades:
            continue
        eq = 1.0
        for i in starts:
            d = 1 if rng.random() < 0.5 else -1
            entry = c[i] - d * cost
            exit_p = c[i + hold] - d * cost
            if entry <= 0:
                continue
            eq *= 1 + d * (exit_p - entry) / entry
        nets.append(eq - 1)
    if not nets:
        return None
    return dict(median=float(np.median(nets)), mean=float(np.mean(nets)),
                p90=float(np.percentile(nets, 90)), p10=float(np.percentile(nets, 10)))


def main():
    strat = sys.argv[1].lower() if len(sys.argv) > 1 else "rsi"
    runner = {"rsi": run_rsi, "donchian": run_donchian, "hull": run_hull}.get(strat, run_rsi)
    print(f"strategy={strat}  OOS={OOS}  MC=1000  random=200 sims")
    print(f"{'symbol':12} {'n':>4} {'wr':>6} {'exp':>8} {'net':>8} {'dd':>8} "
          f"{'MC>0':>6} {'MCp5':>8} {'rndMed':>8} {'rndP90':>8}")
    for sym, (kind, cost) in SYMBOLS.items():
        try:
            df = yf.download(sym, start="2010-01-01", auto_adjust=False, progress=False)
            if df is None or len(df) < 800:
                print(f"{sym:12} insufficient data")
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            df = df[["Open", "High", "Low", "Close"]].dropna()
            tr = runner(df, cost)
            oos_t = [t for t in tr if t[0] >= pd.Timestamp(OOS)]
            st = stats(oos_t)
            if st is None:
                print(f"{sym:12} no OOS trades")
                continue
            mc = monte_carlo(oos_t)
            rnd = random_net(df, cost, len(oos_t), 5, pd.Timestamp(OOS))
            print(f"{sym:12} {st['n']:4d} {st['wr']:6.1%} {st['exp']:8.3%} {st['net']:8.2%} "
                  f"{st['dd']:8.2%} {mc[0]:6.0%} {mc[1]:8.2%} "
                  f"{rnd['median'] if rnd else float('nan'):8.2%} "
                  f"{rnd['p90'] if rnd else float('nan'):8.2%}")
        except Exception as e:
            print(f"{sym:12} ERROR {e}")


if __name__ == "__main__":
    main()
