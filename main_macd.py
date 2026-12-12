#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
main_macd.py — نقطة بداية استراتيجية MACD+EMA200 (إطار H1) — ذهب فقط افتراضياً.

2026-12-12 (team_room/2026-12-12-deploy-macd-ma200-live.md):
  • مسار **مستقل** عن main_multi.py — لا يمسّ بوت الأزواج ولا workflow-ه.
  • نفس طبقات الأمان حرفياً: execution_gate + open_position
    (exposure, kill_daily/monthly, lot cap, risk budget, same_symbol,
    history synced) — لا ممر تجاوز جديد.
  • حدّ السلسلة يُقرأ من env هذا السياق فقط (الworkflow يضبط
    MULTI_MAX_CONSEC_LOSSES=4 — قرار المستخدم المسجَّل في البوابة).
  • كل رفض يُسجَّل بسببه في data/macd_reasons.json — لا صمت.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

from multi_bot import config as mconfig
from multi_bot import guard
from multi_bot import strat_macd_ma200 as strat
from multi_bot.executor import (check_order, initialize, open_position,
                                save_trade, shutdown)
from multi_bot.risk import risk_usd
from multi_bot.scheduler import execution_gate, record_trade

# ملفات هذا السياق (مستقلة عن ملفات multi-bot)
MACD_OPPORTUNITIES_FILE = os.path.join(mconfig.DATA_DIR, "macd_opportunities.json")
MACD_REASONS_FILE = os.path.join(mconfig.DATA_DIR, "macd_reasons.json")
MACD_DRY_RUN_FILE = os.path.join(mconfig.DATA_DIR, "macd_dry_run.json")


def utcnow_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print(f"[macd] {msg}", flush=True)


def _write_json(path, payload):
    try:
        mconfig.ensure_data_dir()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log(f"save skipped {os.path.basename(path)}: {type(exc).__name__}")


def run_signals():
    """(فرص, أسباب). إشارة لكل رمز — أو سبب رفضه، بلا استثناء صامت."""
    log(f"scan start | symbols={strat.SYMBOLS} max_age={strat.MAX_SIGNAL_AGE_MIN}min")
    equity = guard.equity()
    opportunities, reasons = {}, {}
    for symbol in strat.SYMBOLS:
        bars, why = strat.fetch_h1(symbol)
        if bars is None:
            reasons[symbol] = {"reason": why}
            log(f"  {symbol}: REJECT {why}")
            continue
        tick, why = strat.fetch_tick(symbol)
        if tick is None:
            reasons[symbol] = {"reason": why}
            log(f"  {symbol}: REJECT {why}")
            continue
        sig, why = strat.signal_from_bars(bars, time.time())
        if sig is None:
            reasons[symbol] = {"reason": why, "spread": round(tick["spread"], 3)}
            log(f"  {symbol}: REJECT {why}")
            continue
        opp, why = strat.build_opportunity(sig, tick, symbol)
        if opp is None:
            reasons[symbol] = {"reason": why, "side": sig["side"]}
            log(f"  {symbol}: REJECT {why} (side={sig['side']})")
            continue

        # بوابة المخاطرة بالدولار (الطبقة الأولى — executor يعيد فحصها)
        loss = risk_usd(symbol, opp["entry"], opp["sl"], opp["lots"])
        budget = mconfig.MAX_RISK_PCT_PER_TRADE * equity
        if loss is None:
            reasons[symbol] = {"reason": "risk_unknown", "side": opp["side"]}
            log(f"  {symbol}: REJECT risk_unknown")
            continue
        if loss > budget:
            reasons[symbol] = {"reason": "risk_over_budget", "side": opp["side"],
                               "risk_usd": round(loss, 2),
                               "budget": round(budget, 2)}
            log(f"  {symbol}: REJECT risk_over_budget ${loss:.2f}>${budget:.2f}")
            continue
        opp["risk_usd"] = round(loss, 2)
        opportunities[symbol] = opp
        reasons[symbol] = {"reason": "signal", "side": opp["side"],
                           "entry": opp["entry"], "sl": opp["sl"], "tp": opp["tp"],
                           "age_min": opp.get("age_min"), "risk_usd": opp["risk_usd"]}
        log(f"  {symbol}: SIGNAL {opp['side']} entry={opp['entry']} "
            f"sl={opp['sl']} tp={opp['tp']} risk=${opp['risk_usd']} "
            f"age={opp.get('age_min')}min")

    _write_json(MACD_OPPORTUNITIES_FILE,
                {"ts": utcnow_iso(), "count": len(opportunities),
                 "opportunities": list(opportunities.values())})
    _write_json(MACD_REASONS_FILE,
                {"ts": utcnow_iso(), "symbols": len(reasons), "reasons": reasons})
    log(f"scan done: {len(opportunities)} opportunities "
        f"| rejects: {_counts(reasons)}")
    return list(opportunities.values())


def _counts(reasons):
    out = {}
    for info in reasons.values():
        r = str((info or {}).get("reason") or "passed").split(":")[0]
        out[r] = out.get(r, 0) + 1
    return out


def run_execute(opportunities):
    if not opportunities:
        log("no signals — nothing to execute")
        return []
    ok, why = execution_gate()
    if not ok:
        log(f"execution blocked: {why}")
    if ok and not mconfig.DRY_RUN:
        return _execute_real(opportunities)
    if mconfig.DRY_RUN:
        _dry_run(opportunities, blocked_reason="" if ok else why)
    return []


def _execute_real(opportunities):
    executed = []
    for opp in opportunities:
        symbol, side, lots = opp["symbol"], opp["side"], opp["lots"]
        trade, msg = open_position(symbol, side, lots, opp["sl"], opp["tp"])
        if trade:
            log(f"OPENED {symbol} {side} lots={lots} entry={trade['price']} "
                f"sl={opp['sl']} tp={opp['tp']}")
            save_trade(trade)
            record_trade(trade, pnl=0.0)
            executed.append(trade)
        else:
            log(f"OPEN FAILED {symbol} {side}: {msg}")
    return executed


def _dry_run(opportunities, blocked_reason=""):
    """فحص جاف: order_check فقط — لا order_send في هذا المسار إطلاقاً."""
    log("dry-run: checking orders against broker validator (nothing is sent)")
    records = []
    for opp in opportunities:
        verdict, detail = check_order(opp["symbol"], opp["side"], opp["lots"],
                                      opp["sl"], opp["tp"])
        detail.update({"side": opp["side"], "verdict": verdict,
                       "blocked_by": blocked_reason})
        records.append(detail)
        log(f"  DRY-RUN {opp['symbol']} {opp['side']} -> {verdict} "
            f"retcode={detail.get('retcode')} {detail.get('comment', '')}")
    _write_json(MACD_DRY_RUN_FILE,
                {"ts": utcnow_iso(), "count": len(records), "checks": records})


def main():
    log(f"started at {utcnow_iso()}")
    ok, msg = initialize()
    if not ok:
        log(f"FATAL: MT5 unavailable — {msg}")
        print("::error::MT5 unavailable in cloud — aborting run", flush=True)
        shutdown()
        sys.exit(2)
    log(f"MT5 connected | equity={guard.equity():.2f} "
        f"positions={len(guard.live_positions())}")
    synced, detail = guard.warmup_history()
    log(f"history warmup: synced={synced} {detail}")
    log(f"broker truth | opened_today={guard.trades_opened_today()} "
        f"equity={guard.equity():.2f} positions={len(guard.live_positions())}")
    risk_now = guard.open_risk_usd()
    budget = mconfig.MAX_TOTAL_RISK_PCT * max(guard.equity(), 0.0)
    log(f"risk budget | open=${risk_now} of ${budget:.2f} "
        f"({mconfig.MAX_TOTAL_RISK_PCT * 100:.0f}% of equity)")

    opportunities = run_signals()
    executed = run_execute(opportunities)

    blocked, why, detail = guard.kill_switch()
    log(f"safety: {'blocked' if blocked else 'clear'} {why} {detail} "
        f"(streak_limit={mconfig.MAX_CONSECUTIVE_LOSSES} in this scope)")
    log(f"finished: signals={len(opportunities)}, executed={len(executed)}")
    shutdown()


if __name__ == "__main__":
    main()
