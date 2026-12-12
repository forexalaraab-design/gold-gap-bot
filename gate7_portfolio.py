# -*- coding: utf-8 -*-
"""Build a diversified TSMOM portfolio and run all 7 gates."""
import gate7_engine as g

def portfolio_trades(data, look=252, hold=21, cost_mult=1.0,
                     i_start=260, i_end=None, assets=None):
    assets = assets or list(g.ASSETS)
    all_trades = []
    for sym in assets:
        bars = data[sym]
        if not bars: continue
        c = 0.00012 * cost_mult
        tr = g.tsmom_trades(bars, look=look, hold=hold, cost=c,
                            i_start=i_start, i_end=i_end)
        all_trades.extend(tr)
    return all_trades

def run_all_gates(data, label, look=252, hold=21, assets=None):
    assets = assets or list(g.ASSETS)
    # split for OOS: last 40% of the ~2500-bar history
    n = min(len(data[s]) for s in assets if data[s])
    split = int(n * 0.6)

    print(f"\n{'#'*84}")
    print(f"# {label}  (look={look}, hold={hold}, assets={len(assets)})")
    print(f"{'#'*84}")

    # Gate 1: reason (academic, documented)
    print("G1 REASON      : PASS — time-series momentum (Moskowitz 2012, 58 futures; AQR 137y). Loser = trend laggards.")

    # full + IS + OOS
    full = portfolio_trades(data, look, hold, i_start=260, assets=assets)
    ins  = portfolio_trades(data, look, hold, i_start=260, i_end=split, assets=assets)
    oos  = portfolio_trades(data, look, hold, i_start=split, i_end=n-1, assets=assets)
    sf, si, so = g.stats(full), g.stats(ins), g.stats(oos)
    print(f"G3 OOS         : FULL={sf['eq']:.3f} IS={si['eq']:.3f} OOS={so['eq']:.3f} "
          f"n_oos={so['n']} win={so['win']*100:.0f}% DD={sf['dd']*100:.1f}% -> {'PASS' if so['eq']>1 else 'FAIL'}")

    # Gate 2: double costs
    dbl = portfolio_trades(data, look, hold, cost_mult=2.0, i_start=260, assets=assets)
    sd = g.stats(dbl)
    print(f"G2 COSTS x2    : 1x={sf['eq']:.3f} 2x={sd['eq']:.3f} -> {'PASS' if sd['eq']>1 else 'FAIL'}")

    # Gate 4: robustness (neighbouring params)
    neighbours = []
    for lk in [max(63, look//2), look*2]:
        tr = portfolio_trades(data, lk, hold, i_start=260, assets=assets)
        neighbours.append((f"look={lk}", g.stats(tr)["eq"]))
    for hd in [max(5, hold//2), hold*2]:
        tr = portfolio_trades(data, look, hd, i_start=260, assets=assets)
        neighbours.append((f"hold={hd}", g.stats(tr)["eq"]))
    rob_ok = all(v > 1.0 for _, v in neighbours)
    print(f"G4 ROBUSTNESS  : {[(k, round(v,3)) for k,v in neighbours]} -> {'PASS' if rob_ok else 'FAIL'}")

    # Gate 5: real Monte Carlo shuffle on OOS trades
    mc = g.monte_carlo_shuffle(oos, draws=1000)
    print(f"G5 LUCK (MC)   : median={mc['median_eq']:.3f} worst5%={mc['worst5_eq']:.3f} "
          f"worst5%DD={mc['worst5_dd']*100:.1f}% -> {'PASS' if mc['worst5_eq']>1 else 'FAIL'}")

    # Gate 6: baseline, BOTH risk-adjusted to equal volatility
    # aggregate buy&hold across assets, scaled to strategy vol
    bh_eqs = []
    for sym in assets:
        bars = data[sym]
        if not bars: continue
        b = g.buyhold_riskadjusted(bars, oos, i_start=split, i_end=n-1)
        bh_eqs.append(b["eq"])
    bh_median = sorted(bh_eqs)[len(bh_eqs)//2] if bh_eqs else 1.0
    rand = g.random_entries_same_exits(data["XAUUSD"], so["n"], hold=hold,
                                       i_start=split, i_end=n-1)
    print(f"G6 BASELINE    : strat(OOS)={so['eq']:.3f} | buyhold(vol-adj median)={bh_median:.3f} "
          f"| random(median)={rand['median']:.3f} p95={rand['p95']:.3f} -> "
          f"{'PASS' if so['eq']>max(bh_median,rand['p95']) else 'FAIL'}")

    # Gate 7: sample
    print(f"G7 SAMPLE      : OOS trades={so['n']} (need 100 / 50 slow) -> {'PASS' if so['n']>=100 else ('PASS(slow)' if so['n']>=50 else 'FAIL')}")

    passes = sum([True, sd['eq']>1, so['eq']>1, rob_ok, mc['worst5_eq']>1,
                  so['eq']>max(bh_median,rand['p95']), so['n']>=50])
    print(f"=> GATES PASSED (approx): {passes}/7")

if __name__ == "__main__":
    print("loading 10y data for 11 assets...")
    data = g.load_data()
    for s, b in data.items():
        print(f"  {s}: {len(b)}")

    # Candidate A: full 11-asset diversified TSMOM
    run_all_gates(data, "A: 11-asset TSMOM 12m", look=252, hold=21)
    # Candidate B: 6m faster
    run_all_gates(data, "B: 11-asset TSMOM 6m", look=126, hold=21)
    # Candidate C: FX-only majors (no gold/index)
    fx = ["EURUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","NZDUSD","USDCAD"]
    run_all_gates(data, "C: FX-majors TSMOM 12m", look=252, hold=21, assets=fx)
