# -*- coding: utf-8 -*-
"""Search-and-test classic rules on daily data, net of costs, with OOS split."""
import sys
import numpy as np
import pandas as pd
import yfinance as yf

SYMBOLS = {
    "EURUSD=X": ("fx", 0.00010),
    "GBPUSD=X": ("fx", 0.00010),
    "USDJPY=X": ("fx", 0.00010),
    "GC=F": ("gold", 0.00010),
    "^NDX": ("idx", 0.00020),
    "^GSPC": ("idx", 0.00020),
}


def rsi(c, n=2):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def run_rsi(df, cost, buy=10, sell=90, exit_hi=70, exit_lo=30, max_hold=5):
    """RSI(2) pullback in trend, max hold days. Returns per-trade list."""
    cser = df["Close"].astype(float)
    c = cser.to_numpy()
    r = rsi(cser, 2).to_numpy()
    sma = cser.rolling(200).mean().to_numpy()
    trades = []
    pos = 0
    entry_i = -1
    entry_p = 0.0
    for i in range(201, len(c)):
        if pos == 0:
            if np.isfinite(sma[i]) and c[i] > sma[i] and r[i] < buy:
                pos, entry_i, entry_p = 1, i, c[i] + cost
            elif np.isfinite(sma[i]) and c[i] < sma[i] and r[i] > sell:
                pos, entry_i, entry_p = -1, i, c[i] - cost
        else:
            exit_now = (r[i] > exit_hi and pos == 1) or (r[i] < exit_lo and pos == -1) or (i - entry_i >= max_hold)
            if np.isfinite(sma[i]) and ((pos == 1 and c[i] < sma[i]) or (pos == -1 and c[i] > sma[i])):
                exit_now = True
            if exit_now:
                exit_p = c[i] - pos * cost
                ret = pos * (exit_p - entry_p) / entry_p
                trades.append((df.index[i], ret))
                pos = 0
    if pos != 0:
        exit_p = c[-1] - pos * cost
        ret = pos * (exit_p - entry_p) / entry_p
        trades.append((df.index[-1], ret))
    return trades


def run_donchian(df, cost, lookback=20, exit_lookback=10, max_hold=5):
    """Donchian breakout: enter on 20-high/low, exit on 10 opposite extreme or 5 days."""
    cser = df["Close"].astype(float)
    hser = df["High"].astype(float)
    lser = df["Low"].astype(float)
    c = cser.to_numpy()
    h = hser.to_numpy()
    l = lser.to_numpy()
    upper = hser.rolling(lookback).max().shift(1).to_numpy()
    lower = lser.rolling(exit_lookback).min().shift(1).to_numpy()
    trades = []
    pos = 0
    entry_i = -1
    entry_p = 0.0
    for i in range(lookback + 1, len(c)):
        if pos == 0:
            if np.isfinite(upper[i]) and c[i] > upper[i]:
                pos, entry_i, entry_p = 1, i, c[i] + cost
            elif np.isfinite(lower[i]) and c[i] < lower[i]:
                pos, entry_i, entry_p = -1, i, c[i] - cost
        else:
            exit_now = (i - entry_i >= max_hold)
            if pos == 1 and np.isfinite(lower[i]) and c[i] < lower[i]:
                exit_now = True
            if pos == -1 and np.isfinite(upper[i]) and c[i] > upper[i]:
                exit_now = True
            if exit_now:
                exit_p = c[i] - pos * cost
                ret = pos * (exit_p - entry_p) / entry_p
                trades.append((df.index[i], ret))
                pos = 0
    if pos != 0:
        exit_p = c[-1] - pos * cost
        ret = pos * (exit_p - entry_p) / entry_p
        trades.append((df.index[-1], ret))
    return trades


def wma(s, n):
    w = np.arange(1, n + 1, dtype=float)
    return s.rolling(n).apply(lambda x: float(np.dot(x, w) / w.sum()), raw=True)


def hma(s, n):
    half = max(1, n // 2)
    root = max(1, int(n ** 0.5))
    return wma(2 * wma(s, half) - wma(s, n), root)


def run_hull(df, cost, fast=9, slow=21, max_hold=5):
    """Hull MA crossover, max 5-day hold."""
    cser = df["Close"].astype(float)
    c = cser.to_numpy()
    f = hma(cser, fast).to_numpy()
    s = hma(cser, slow).to_numpy()
    trades = []
    pos = 0
    entry_i = -1
    entry_p = 0.0
    for i in range(max(fast, slow) + 2, len(c)):
        if pos == 0:
            cross_up = np.isfinite(f[i]) and np.isfinite(s[i]) and f[i] > s[i] and f[i - 1] <= s[i - 1]
            cross_dn = np.isfinite(f[i]) and np.isfinite(s[i]) and f[i] < s[i] and f[i - 1] >= s[i - 1]
            if cross_up:
                pos, entry_i, entry_p = 1, i, c[i] + cost
            elif cross_dn:
                pos, entry_i, entry_p = -1, i, c[i] - cost
        else:
            exit_now = (i - entry_i >= max_hold)
            if pos == 1 and np.isfinite(f[i]) and np.isfinite(s[i]) and f[i] < s[i]:
                exit_now = True
            if pos == -1 and np.isfinite(f[i]) and np.isfinite(s[i]) and f[i] > s[i]:
                exit_now = True
            if exit_now:
                exit_p = c[i] - pos * cost
                ret = pos * (exit_p - entry_p) / entry_p
                trades.append((df.index[i], ret))
                pos = 0
    if pos != 0:
        exit_p = c[-1] - pos * cost
        ret = pos * (exit_p - entry_p) / entry_p
        trades.append((df.index[-1], ret))
    return trades


def stats(trades, equity0=1.0):
    if not trades:
        return None
    rets = np.array([t[1] for t in trades], dtype=float)
    eq = equity0 * np.cumprod(1 + rets)
    net = eq[-1] - 1
    wins = rets[rets > 0]
    losses = rets[rets < 0]
    n = len(rets)
    wr = len(wins) / n
    aw = wins.mean() if len(wins) else 0.0
    al = abs(losses.mean()) if len(losses) else 0.0
    exp = wr * aw - (1 - wr) * al
    peak = np.maximum.accumulate(np.concatenate([[equity0], eq]))
    dd = (np.concatenate([[equity0], eq]) / peak - 1).min()
    return dict(n=n, wins=len(wins), wr=wr, aw=aw, al=al, exp=exp, net=net, dd=dd)


def main():
    strat = sys.argv[1].lower() if len(sys.argv) > 1 else "rsi"
    runner = run_rsi if strat == "rsi" else run_donchian
    start, oos = "2010-01-01", "2022-01-01"
    print(f"strategy={strat}")
    print(f"{'symbol':12} {'n':>4} {'wr':>6} {'avgW':>8} {'avgL':>8} {'exp':>9} {'netOOS':>9} {'ddOOS':>8}")
    for sym, (kind, cost) in SYMBOLS.items():
        try:
            df = yf.download(sym, start=start, auto_adjust=False, progress=False)
            if df is None or len(df) < 800:
                print(f"{sym:12} insufficient data")
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            df = df[["Open", "High", "Low", "Close"]].dropna()
            tr = runner(df, cost)
            st = stats(tr)
            if st is None:
                print(f"{sym:12} no trades")
                continue
            oos_t = [t for t in tr if t[0] >= pd.Timestamp(oos)]
            so = stats(oos_t)
            tr2 = runner(df, cost * 2)
            so2 = stats([t for t in tr2 if t[0] >= pd.Timestamp(oos)])
            def f(x, k):
                return f"{x[k]:.2%}" if x else "n/a"
            print(f"{sym:12} IS n={st['n']:4d} wr={st['wr']:5.1%} exp={st['exp']:7.3%} | "
                  f"OOS n={so['n'] if so else 0:4d} wr={f(so,'wr'):>6} exp={f(so,'exp'):>8} "
                  f"net={f(so,'net'):>8} dd={f(so,'dd'):>7} | 2xcost net={f(so2,'net'):>8}")
        except Exception as e:
            print(f"{sym:12} ERROR {e}")


if __name__ == "__main__":
    main()
