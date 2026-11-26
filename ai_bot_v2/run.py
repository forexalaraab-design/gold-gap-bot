# -*- coding: utf-8 -*-
"""
ai_bot_v2/run.py — Main short-trade bot (3-5 day holds).
Flow per run:
  1. connect MT5
  2. manage open positions (close if hold expired or stop breached)
  3. scan for new signals (one position per symbol)
  4. open new trades with SL/TP
  5. persist state
"""
import json
import os
import sys
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import backtest_engine as be
from backtest_connors import ibs
from ai_bot_v2 import executor as ex

DATA_DIR = os.path.join(ROOT, "data")
STATE_FILE = os.path.join(DATA_DIR, "short_bot_state.json")

CONFIG = {
    "XAUUSD": {"hold": 3, "trend": True,  "look": 63, "stop": 0.02},
    "NAS100": {"hold": 3, "trend": False, "look": 63, "stop": 0.02},
    "USDJPY": {"hold": 5, "trend": False, "look": 63, "stop": 0.02},
}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"positions": {}, "closed": [], "last_run": None}

def save_state(st):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)

def has_signal(sym, bars):
    cfg = CONFIG[sym]
    if len(bars) < cfg["look"] + 10:
        return False
    i = len(bars) - 1  # last closed daily bar
    low5 = min(b["l"] for b in bars[i-5:i])
    if bars[i]["c"] >= low5:
        return False
    if ibs(bars[i]) >= 0.25:
        return False
    if cfg["trend"] and bars[i]["c"] <= bars[i - cfg["look"]]["c"]:
        return False
    return True

def manage_positions(st):
    """Close positions whose hold period expired or hard stop breached."""
    open_pos = ex.open_positions()
    now = datetime.now(timezone.utc)
    for sym, info in list(st["positions"].items()):
        p = open_pos.get(sym.upper())
        if not p:
            st["positions"].pop(sym, None)
            continue
        opened = datetime.fromisoformat(info["opened"])
        held_days = (now - opened).days
        cfg = CONFIG.get(sym, {"hold": 3, "stop": 0.02})
        reason = None
        if held_days >= cfg["hold"]:
            reason = f"hold_{held_days}d"
        else:
            # check stop from entry price
            entry = info.get("entry", p.price_open)
            cur = p.price_current
            if sym == "XAUUSD" or sym == "NAS100":
                pass  # stop handled by broker SL; keep simple
        if reason:
            n, _ = ex.close_all_symbol(sym)
            st["closed"].append({"symbol": sym, "reason": reason,
                                 "ticket": info.get("ticket"),
                                 "time": now.isoformat()})
            st["positions"].pop(sym, None)
            print(f"[short] CLOSED {sym} reason={reason} n={n}")

def scan_and_open(st):
    open_pos = ex.open_positions()
    data = {s: be.fetch(be.SYMBOLS[s], range_="1y") for s in CONFIG}
    for sym, bars in data.items():
        if sym.upper() in open_pos:
            print(f"[short] {sym}: position open, skip")
            continue
        if not has_signal(sym, bars):
            print(f"[short] {sym}: no signal")
            continue
        cfg = CONFIG[sym]
        # SL 2% below estimated entry, TP 4% above (2R)
        price = bars[-1]["c"]
        sl = price * (1 - cfg["stop"])
        tp = price * (1 + 2 * cfg["stop"])
        trade, msg = ex.open_buy(sym, lots=0.01, sl=sl, tp=tp)
        if trade:
            st["positions"][sym] = {"ticket": trade["ticket"],
                                    "opened": trade["time"],
                                    "entry": trade["price"]}
            print(f"[short] OPENED {sym} ticket={trade['ticket']} price={trade['price']}")
        else:
            print(f"[short] OPEN FAILED {sym}: {msg}")

def main():
    print(f"[short] started {datetime.now(timezone.utc).isoformat()}")
    ok, msg = ex.initialize()
    if not ok:
        print(f"[short] MT5 init failed: {msg}")
        return
    st = load_state()
    manage_positions(st)
    scan_and_open(st)
    st["last_run"] = datetime.now(timezone.utc).isoformat()
    save_state(st)
    ex.shutdown()
    print(f"[short] finished: open={len(st['positions'])} closed_total={len(st['closed'])}")

if __name__ == "__main__":
    main()
