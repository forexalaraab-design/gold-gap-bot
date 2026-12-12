# -*- coding: utf-8 -*-
"""
gate7_engine.py — Full 7-gate validation engine.
Methods (matching the supplied +EV prompt):
  Gate 1 Reason, Gate 2 Costs x2, Gate 3 Walk-forward OOS,
  Gate 4 Robustness (neighbours + other assets), Gate 5 Monte Carlo (real shuffles),
  Gate 6 Baseline (buy&hold + random entries, BOTH risk-adjusted to equal vol),
  Gate 7 Sample (100+ OOS trades, 50+ slow swing).
"""
import math
import random
import statistics
import backtest_engine as be

# ---------- strategy: diversified TSMOM (1/3/12-month trend, vol-scaled) ----------
ASSETS = {
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "USDJPY": "USDJPY=X",
    "USDCHF": "USDCHF=X", "AUDUSD": "AUDUSD=X", "NZDUSD": "NZDUSD=X",
    "USDCAD": "USDCAD=X", "XAUUSD": "GC=F", "XAGUSD": "SI=F",
    "NAS100": "^NDX", "DXY": "DX-Y.NYB",
}

def load_data():
    return {s: be.fetch(y, range_="10y", interval="1d") for s, y in ASSETS.items()}

def bars_returns(bars):
    return [bars[i]["c"] / bars[i-1]["c"] - 1 for i in range(1, len(bars))]

def tsmom_trades(bars, look=252, hold=21, cost=0.00012, i_start=260, i_end=None):
    """Return list of R-multiples (pnl / stop_distance) for each monthly position."""
    if i_end is None:
        i_end = len(bars) - 1
    trades = []
    i = i_start
    while i < i_end:
        if i < look:
            i += 1
            continue
        past = bars[i]["c"] / bars[i-look]["c"] - 1
        if abs(past) < 1e-10:
            i += 1
            continue
        direction = 1 if past > 0 else -1
        entry = bars[i+1]["o"] if i+1 < len(bars) else bars[i]["c"]
        exit_i = min(i + hold, i_end)
        exit_p = bars[exit_i]["c"]
        pnl = direction * ((exit_p - entry) / entry) - 2 * cost
        # stop distance = 2% (risk unit)
        trades.append({"r": pnl / 0.02, "entry_i": i+1, "exit_i": exit_i,
                       "dir": direction, "pnl": pnl})
        i = exit_i + 1
    return trades

def equity_curve(trades, risk=0.01):
    eq = 1.0
    curve = [eq]
    for t in trades:
        eq *= (1 + risk * t["r"])
        curve.append(eq)
    return eq, curve

def stats(trades, risk=0.01):
    if not trades:
        return {"eq": 1.0, "dd": 0.0, "n": 0, "win": 0.0, "avg_r": 0.0, "sharpe": 0.0}
    eq, curve = equity_curve(trades, risk)
    peak = curve[0]; mdd = 0.0
    for v in curve:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak)
    rs = [t["r"] for t in trades]
    win = sum(1 for r in rs if r > 0) / len(rs)
    sharpe = (statistics.mean(rs) / statistics.stdev(rs) * math.sqrt(12)) if len(rs) > 2 and statistics.stdev(rs) > 0 else 0.0
    return {"eq": eq, "dd": mdd, "n": len(rs), "win": win,
            "avg_r": statistics.mean(rs), "sharpe": sharpe}

def buyhold_riskadjusted(bars, target_vol_trades, risk=0.01, i_start=260, i_end=None):
    """Buy&hold scaled to the SAME volatility as the strategy (proper baseline)."""
    if i_end is None:
        i_end = len(bars) - 1
    rets = bars_returns(bars)[i_start:i_end]
    if not rets or statistics.stdev(rets) == 0:
        return {"eq":1.0,"dd":0.0,"sharpe":0.0}
    strat_vol = statistics.stdev([t["r"] for t in target_vol_trades]) if target_vol_trades else 0.01
    bh_vol = statistics.stdev(rets)
    scale = min(5.0, strat_vol / bh_vol) if bh_vol else 1.0
    eq = 1.0; curve = [eq]; peak = eq; mdd = 0.0
    for r in rets:
        eq *= (1 + scale * r)
        curve.append(eq); peak = max(peak, eq); mdd = max(mdd, (peak-eq)/peak)
    sharpe = statistics.mean(rets)/bh_vol*math.sqrt(252) if bh_vol else 0
    return {"eq": eq, "dd": mdd, "sharpe": sharpe, "scale": scale}

def random_entries_same_exits(bars, n_trades, hold=21, cost=0.00012,
                              risk=0.01, i_start=260, i_end=None, seed=42):
    """Bootstrap: random entry dates, same hold/exit/risk. 200 draws."""
    if i_end is None:
        i_end = len(bars)-1
    rng = random.Random(seed)
    outcomes = []
    for _ in range(200):
        eq = 1.0
        for _ in range(n_trades):
            i = rng.randint(i_start, max(i_start+1, i_end-hold-2))
            entry = bars[i]["c"]; exit_p = bars[min(i+hold, i_end)]["c"]
            dr = rng.choice([1,-1])
            pnl = dr*((exit_p-entry)/entry) - 2*cost
            eq *= (1 + risk*(pnl/0.02))
        outcomes.append(eq)
    outcomes.sort()
    return {"median": statistics.median(outcomes),
            "p95": outcomes[int(len(outcomes)*0.95)],
            "p05": outcomes[int(len(outcomes)*0.05)]}

def monte_carlo_shuffle(trades, risk=0.01, draws=1000, seed=7):
    """Gate 5: shuffle trade order 1000x, report worst 5% equity."""
    rng = random.Random(seed)
    rs = [t["r"] for t in trades]
    finals = []; maxdds = []
    for _ in range(draws):
        rng.shuffle(rs)
        eq = 1.0; peak = eq; mdd = 0.0
        for r in rs:
            eq *= (1 + risk*r)
            peak = max(peak, eq); mdd = max(mdd, (peak-eq)/peak)
        finals.append(eq); maxdds.append(mdd)
    finals.sort(); maxdds.sort()
    return {"worst5_eq": finals[int(draws*0.05)],
            "median_eq": statistics.median(finals),
            "worst5_dd": maxdds[int(draws*0.95)]}
