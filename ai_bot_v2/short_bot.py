# -*- coding: utf-8 -*-
"""
ai_bot_v2/short_bot.py — Short-trade bot (3-5 days), verified in backtest.
Rules (from backtest_short_tsmom.py):
  Entry: close < 5-day low AND IBS < 0.25  (Connors-style dip)
         XAUUSD only: require monthly (63d) uptrend
  Exit:  after hold days OR 2% stop
  Sizing: fixed 0.01 lot, 1 risk unit
  Guards: one position per symbol, no re-entry until closed
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backtest_engine as be
from backtest_connors import ibs

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
STATE_FILE = os.path.join(DATA_DIR, "short_bot_state.json")
CONFIG = {
    "XAUUSD": {"hold": 3, "trend": True,  "look": 63, "stop": 0.02},
    "NAS100": {"hold": 3, "trend": False, "look": 63, "stop": 0.02},
    "USDJPY": {"hold": 5, "trend": False, "look": 63, "stop": 0.02},
}

def fetch_all():
    return {s: be.fetch(be.SYMBOLS[s], range_="1y") for s in CONFIG}

def signal_for(sym, bars):
    cfg = CONFIG[sym]
    if len(bars) < cfg["look"] + 10:
        return None
    i = len(bars) - 1  # last closed daily bar
    low5 = min(b["l"] for b in bars[i-5:i])
    if bars[i]["c"] >= low5:
        return None
    if ibs(bars[i]) >= 0.25:
        return None
    if cfg["trend"] and bars[i]["c"] <= bars[i - cfg["look"]]["c"]:
        return None
    return {"symbol": sym, "side": "BUY", "hold": cfg["hold"], "stop": cfg["stop"],
            "entry_ref": bars[i]["c"], "ts": datetime.now(timezone.utc).isoformat()}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"open": {}, "closed": []}

def save_state(st):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)

def run_scan():
    data = fetch_all()
    st = load_state()
    signals = []
    for sym, bars in data.items():
        if sym in st["open"]:
            print(f"[short] {sym}: already open, skip")
            continue
        s = signal_for(sym, bars)
        if s:
            signals.append(s)
            print(f"[short] SIGNAL {sym} BUY entry_ref={s['entry_ref']} hold={s['hold']}d")
        else:
            print(f"[short] {sym}: no signal")
    st["last_scan"] = datetime.now(timezone.utc).isoformat()
    st["signals"] = signals
    save_state(st)
    return signals

if __name__ == "__main__":
    run_scan()
