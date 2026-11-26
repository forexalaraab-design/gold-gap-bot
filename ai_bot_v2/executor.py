# -*- coding: utf-8 -*-
"""
ai_bot_v2/executor.py — MT5 execution for short trades.
Guards: one position per symbol, SL/TP direction validation, fail-closed.
"""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import MetaTrader5 as mt5

MAGIC = 20261126

def initialize():
    path = os.environ.get("MT5_TERMINAL_PATH", "")
    login = int(os.environ.get("MT5_LOGIN", "0"))
    password = os.environ.get("MT5_PASSWORD", "")
    server = os.environ.get("MT5_SERVER", "")
    if path and os.path.exists(path):
        ok = mt5.initialize(path, login=login, password=password, server=server)
    else:
        ok = mt5.initialize(login=login, password=password, server=server)
    return ok, mt5.last_error() if not ok else "connected"

def open_buy(symbol, lots=0.01, sl=None, tp=None):
    """Open BUY with one-position-per-symbol guard."""
    sym = symbol.upper()
    existing = mt5.positions_get()
    if existing:
        for p in existing:
            if p.symbol.upper() == sym:
                return None, f"already_open:{sym}"
    mt5.symbol_select(sym, True)
    tick = mt5.symbol_info_tick(sym)
    if not tick:
        return None, "no_tick"
    price = tick.ask
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": sym,
        "volume": float(lots),
        "type": mt5.ORDER_TYPE_BUY,
        "price": price,
        "deviation": 15,
        "magic": MAGIC,
        "comment": "",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if sl and sl < price:
        request["sl"] = float(sl)
    if tp and tp > price:
        request["tp"] = float(tp)
    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        err = result.retcode if result else mt5.last_error()
        return None, f"rejected:{err}"
    return {"ticket": result.order, "symbol": sym, "price": result.price,
            "sl": request.get("sl"), "tp": request.get("tp"),
            "time": datetime.now(timezone.utc).isoformat()}, "ok"

def close_all_symbol(symbol):
    """Close all positions on a symbol (by ticket)."""
    sym = symbol.upper()
    positions = mt5.positions_get()
    if not positions:
        return 0, "none"
    closed = 0
    for p in positions:
        if p.symbol.upper() != sym:
            continue
        tick = mt5.symbol_info_tick(sym)
        price = tick.bid if p.type == mt5.ORDER_TYPE_BUY else tick.ask
        otype = mt5.ORDER_TYPE_SELL if p.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": sym, "volume": p.volume,
               "type": otype, "position": p.ticket, "price": price,
               "deviation": 15, "magic": MAGIC, "comment": "",
               "type_time": mt5.ORDER_TIME_GTC}
        res = mt5.order_send(req)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            closed += 1
    return closed, "ok"

def open_positions():
    ps = mt5.positions_get()
    return {p.symbol.upper(): p for p in ps} if ps else {}

def shutdown():
    mt5.shutdown()
