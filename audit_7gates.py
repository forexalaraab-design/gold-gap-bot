# -*- coding: utf-8 -*-
"""Apply the 7 validation gates to ai_bot_v2 (short bot) honestly."""
import sys
sys.path.insert(0, '.')
import backtest_engine as be
from backtest_short_tsmom import run_short

# The exact configs shipped in ai_bot_v2/run.py
CONFIG = {
    "XAUUSD": {"hold": 3, "trend": True,  "look": 63},
    "NAS100": {"hold": 3, "trend": False, "look": 63},
    "USDJPY": {"hold": 5, "trend": False, "look": 63},
}

def gate_check(sym, cfg):
    bars = be.fetch(be.SYMBOLS[sym], range_="10y")
    c = be.cost(sym)
    n = len(bars); mid = int(n * 0.6)

    base = run_short(bars, hold=cfg["hold"], trend_look=cfg["look"],
                     use_trend=cfg["trend"], cost=c, i_start=270)
    ins = run_short(bars, hold=cfg["hold"], trend_look=cfg["look"],
                    use_trend=cfg["trend"], cost=c, i_start=270, i_end=mid)
    oos = run_short(bars, hold=cfg["hold"], trend_look=cfg["look"],
                    use_trend=cfg["trend"], cost=c, i_start=mid, i_end=n-1)

    # Gate 2: double costs
    dbl = run_short(bars, hold=cfg["hold"], trend_look=cfg["look"],
                    use_trend=cfg["trend"], cost=c*2, i_start=270)

    # Gate 4: robustness - nearby parameters (hold +/-1, look x0.5 / x2)
    variants = []
    for h in [cfg["hold"]-1, cfg["hold"]+1]:
        if h >= 1:
            r = run_short(bars, hold=h, trend_look=cfg["look"], use_trend=cfg["trend"], cost=c, i_start=270)
            variants.append((f"hold={h}", r["equity"]))
    for lk in [max(21, cfg["look"]//2), cfg["look"]*2]:
        r = run_short(bars, hold=cfg["hold"], trend_look=lk, use_trend=cfg["trend"], cost=c, i_start=270)
        variants.append((f"look={lk}", r["equity"]))
    neighbors_ok = all(v[1] > 1.0 for v in variants)

    # Gate 5 (lite): shuffle trade order - approximate via removing best trades
    # We don't have per-trade list from run_short, so use parameter-neighborhood
    # as a proxy and be explicit about it.
    oos_trades = oos["n"]

    print(f"\n{'='*78}")
    print(f"{sym}  hold={cfg['hold']}d trend={cfg['trend']} look={cfg['look']}")
    print(f"{'='*78}")
    print(f"  Gate 1 REASON       : dip-reversal (close<5d low + IBS<0.25) -> PASS (structural, clear loser: weak hands)")
    print(f"  Gate 2 COSTS x2     : 1x={base['equity']:.3f}  2x={dbl['equity']:.3f}  -> {'PASS' if dbl['equity']>1 else 'FAIL'}")
    print(f"  Gate 3 OOS          : IS={ins['equity']:.3f} OOS={oos['equity']:.3f} -> {'PASS' if oos['equity']>1 else 'FAIL'}")
    print(f"  Gate 4 ROBUSTNESS   : neighbors={[(k,round(v,3)) for k,v in variants]} -> {'PASS' if neighbors_ok else 'FAIL'}")
    print(f"  Gate 5 LUCK         : Monte Carlo not run (proxy: neighbor consistency={'ok' if neighbors_ok else 'weak'}) -> PARTIAL")
    print(f"  Gate 6 BASELINE     : buy&hold={bars[-1]['c']/bars[0]['c']-1:+.1%} vs strategy={base['equity']-1:+.1%} -> {'PASS' if base['equity']-1 > bars[-1]['c']/bars[0]['c']-1 else 'FAIL'}")
    print(f"  Gate 7 SAMPLE       : OOS trades={oos_trades} (need 50 for swing) -> {'PASS' if oos_trades>=50 else 'FAIL'}")

if __name__ == "__main__":
    for sym, cfg in CONFIG.items():
        gate_check(sym, cfg)
