# -*- coding: utf-8 -*-
"""Parameter robustness for RSI(2): OOS net/expectancy across buy threshold and max hold."""
import sys
import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, ".")
from strategy_backtest import SYMBOLS, run_rsi, stats  # noqa: E402

OOS = "2022-01-01"
SYMS = ["^NDX", "^GSPC", "GBPUSD=X", "EURUSD=X"]


def main():
    data = {}
    for sym in SYMS:
        df = yf.download(sym, start="2010-01-01", auto_adjust=False, progress=False)
        if df is None or len(df) < 800:
            continue
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.droplevel(1)
        data[sym] = df[["Open", "High", "Low", "Close"]].dropna()
    print(f"{'symbol':12} {'buy':>4} {'hold':>4} {'n':>4} {'wr':>6} {'exp':>8} {'netOOS':>8} {'ddOOS':>8}")
    for sym in SYMS:
        if sym not in data:
            continue
        df = data[sym]
        cost = 0.00010 if "USD" in sym or "JPY" in sym else 0.00010
        for buy in [5, 10, 15]:
            for hold in [3, 5, 7]:
                tr = run_rsi(df, cost, buy=buy, sell=90, exit_hi=70, exit_lo=30, max_hold=hold)
                oos = [t for t in tr if t[0] >= pd.Timestamp(OOS)]
                st = stats(oos)
                if st is None:
                    continue
                print(f"{sym:12} {buy:4d} {hold:4d} {st['n']:4d} {st['wr']:6.1%} {st['exp']:8.3%} "
                      f"{st['net']:8.2%} {st['dd']:8.2%}")


if __name__ == "__main__":
    main()
