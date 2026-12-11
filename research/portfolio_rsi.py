# -*- coding: utf-8 -*-
"""Portfolio backtest: RSI(2) mean reversion on 4 symbols, equal-weight sleeves.

Rules (validated OOS 2022+):
  long  : close > SMA200 and RSI(2) < 10
  short : close < SMA200 and RSI(2) > 90
  exit  : RSI > 70 (long) / < 30 (short), trend flip, or max 5 bars
  one position per symbol, no re-entry while open, 1 bp/side cost.
"""
import sys
import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, ".")
from strategy_backtest import run_rsi, stats  # noqa: E402

ASSETS = {"EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "^NDX": "^NDX", "^GSPC": "^GSPC"}
COST = 0.00010
WEIGHT = 0.25
OOS = "2022-01-01"


def load():
    data = {}
    for name, y in ASSETS.items():
        df = yf.download(y, start="2010-01-01", auto_adjust=False, progress=False)
        if df is None or len(df) < 800:
            print(f"  {name}: insufficient data")
            continue
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.droplevel(1)
        data[name] = df[["Open", "High", "Low", "Close"]].dropna()
    return data


def daily_returns(df, trades):
    r = pd.Series(0.0, index=df.index, dtype=float)
    for date, ret in trades:
        if date in r.index:
            r.loc[date] += ret
    return r


def portfolio_eq(daily, weights=None, start=None):
    weights = weights or {k: WEIGHT for k in daily}
    rets = []
    for i, dt in enumerate(daily["__date"]):
        rets.append(sum(weights.get(k, 0) * daily[k].iloc[i] for k in daily if k != "__date"))
    rets = np.array(rets, dtype=float)
    eq = np.cumprod(1 + rets)
    if start is not None:
        eq = eq[daily["__date"] >= start]
    return eq, rets


def stats_eq(eq, rets, n_trades, wins):
    if len(eq) == 0:
        return None
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
    full = np.concatenate([[1.0], eq])
    dd = float((full / peak - 1).min())
    return {"net": float(eq[-1] - 1), "dd": dd, "n": int(n_trades),
            "win": float(wins / n_trades) if n_trades else 0.0,
            "exp": float(np.mean(rets)) if len(rets) else 0.0}


def mc_portfolio(rets, sims=1000, seed=3):
    rng = np.random.default_rng(seed)
    nets = np.empty(sims)
    for i in range(sims):
        s = rng.choice(rets, size=len(rets), replace=True)
        nets[i] = np.prod(1 + s) - 1
    return float(np.mean(nets > 0)), float(np.percentile(nets, 5)), float(np.mean(nets))


def random_portfolio(data, oos_trades_by_sym, hold=5, sims=200, seed=5):
    rng = np.random.default_rng(seed)
    nets = []
    for _ in range(sims):
        eq = 1.0
        for name, df in data.items():
            c = df["Close"].to_numpy()
            lo = max(250, df.index.searchsorted(OOS))
            hi = len(c) - hold - 1
            n = int(oos_trades_by_sym.get(name, 0))
            starts = []
            guard = 0
            while len(starts) < n and guard < 20000:
                guard += 1
                i = int(rng.integers(lo, hi))
                if all(abs(i - j) >= hold for j in starts):
                    starts.append(i)
            eq_i = 1.0
            for i in starts:
                d = 1 if rng.random() < 0.5 else -1
                entry = c[i] - d * COST
                exit_p = c[i + hold] - d * COST
                eq_i *= 1 + d * (exit_p - entry) / entry
            eq *= (1 + WEIGHT * (eq_i - 1))
        nets.append(eq - 1)
    return float(np.median(nets)), float(np.percentile(nets, 90))


def main():
    print("loading data...")
    data = load()
    print(f"symbols: {list(data)}\n")
    all_trades, daily = {}, {}
    for name, df in data.items():
        tr = run_rsi(df, COST, buy=10, sell=90, exit_hi=70, exit_lo=30, max_hold=5)
        all_trades[name] = tr
        daily[name] = daily_returns(df, tr)
        oos = [t for t in tr if t[0] >= pd.Timestamp(OOS)]
        st = stats(oos)
        print(f"{name:8} OOS n={st['n'] if st else 0:3d} win={st['wr'] if st else 0:5.1%} "
              f"exp={st['exp'] if st else 0:7.3%} net={st['net'] if st else 0:8.2%}")

    # portfolio daily frame
    idx = None
    for df in data.values():
        idx = df.index if idx is None else idx.union(df.index)
    frame = pd.DataFrame({"__date": idx})
    for name in data:
        frame[name] = np.nan
    for name in data:
        r = daily[name].reindex(idx).fillna(0.0)
        frame[name] = r.values
    eq_full, rets_full = portfolio_eq(frame)
    eq_oos, rets_oos = portfolio_eq(frame, start=OOS)
    # OOS trade stats
    oos_trades = []
    wins = 0
    for name, tr in all_trades.items():
        for date, ret in tr:
            if date >= pd.Timestamp(OOS):
                oos_trades.append(ret)
                wins += int(ret > 0)
    st = stats_eq(eq_oos, rets_oos, len(oos_trades), wins)
    print("\nPORTFOLIO (equal 25% sleeves, OOS 2022+):")
    print(f"  net={st['net']:.2%}  dd={st['dd']:.2%}  trades={st['n']}  "
          f"win={st['win']:.1%}  dailyExp={st['exp']:.5%}")
    mc_p, mc_p5, mc_mean = mc_portfolio(rets_oos)
    print(f"  MC(1000): P(>0)={mc_p:.0%}  p5={mc_p5:.2%}  mean={mc_mean:.2%}")
    oos_counts = {name: len([t for t in tr if t[0] >= pd.Timestamp(OOS)])
                  for name, tr in all_trades.items()}
    rnd_med, rnd_p90 = random_portfolio(data, oos_counts)
    print(f"  random baseline: median={rnd_med:.2%}  p90={rnd_p90:.2%}")
    # cost x2
    data2 = {}
    for name, df in data.items():
        tr2 = run_rsi(df, COST * 2, buy=10, sell=90, exit_hi=70, exit_lo=30, max_hold=5)
        data2[name] = daily_returns(df, tr2).reindex(idx).fillna(0.0)
    frame2 = pd.DataFrame({"__date": idx})
    for name in data:
        frame2[name] = data2[name].values
    eq2, rets2 = portfolio_eq(frame2, start=OOS)
    st2 = stats_eq(eq2, rets2, len(oos_trades), wins)
    print(f"  costs x2: net={st2['net']:.2%}  dd={st2['dd']:.2%}  -> {'PASS' if st2['net'] > 0 else 'FAIL'}")
    # buy & hold equal weight
    bh = pd.Series(1.0, index=idx)
    for name, df in data.items():
        r = df["Close"].pct_change().reindex(idx).fillna(0.0)
        bh = bh * (1 + WEIGHT * r.values)
    bh_oos = bh.loc[pd.Timestamp(OOS):]
    print(f"  buy&hold equal-weight OOS: net={bh_oos.iloc[-1] - 1:.2%}  dd="
          f"{(bh_oos / bh_oos.cummax() - 1).min():.2%}")


if __name__ == "__main__":
    main()
