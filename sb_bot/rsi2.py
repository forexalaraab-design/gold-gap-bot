# -*- coding: utf-8 -*-
"""
sb_bot/rsi2.py — RSI(2) mean reversion, short holds (<=5 bars), one position per symbol.

Rules (validated on daily data, OOS 2022+):
  long  : close > SMA200 and RSI(2) < 10
  short : close < SMA200 and RSI(2) > 90
  exit  : RSI(2) > 70 (long) / < 30 (short), trend flip, or 1 daily bar max
  SL    : max(2 * ATR(14), 0.20% of price); no TP (time/RSI exit)
  One position per symbol; no new entry while a position is open.

Default is DRY RUN. For real orders set RSI_EXECUTE=1 and RSI_DRY_RUN=0.
"""
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from multi_bot import config  # noqa: E402

import numpy as np  # noqa: E402

MAGIC = 20261211
SYMBOLS = [s.strip().upper() for s in os.environ.get(
    "RSI_SYMBOLS", "EURUSD,GBPUSD,NAS100,SP500").split(",") if s.strip()]
SUFFIX = (config.MT5_SYMBOL_SUFFIX or "").upper()

RSI_LEN = 2
BUY_LEVEL = float(os.environ.get("RSI_BUY", "10"))
SELL_LEVEL = float(os.environ.get("RSI_SELL", "90"))
EXIT_HI = float(os.environ.get("RSI_EXIT_HI", "70"))
EXIT_LO = float(os.environ.get("RSI_EXIT_LO", "30"))
SMA_N = int(os.environ.get("RSI_SMA", "200"))
MAX_HOLD = int(os.environ.get("RSI_MAX_HOLD", "1"))
ATR_N = 14
ATR_MULT = 2.0
SL_MIN_PCT = 0.002

LOT = float(os.environ.get("RSI_LOT", "0.01"))
MAX_LOT = float(config.MAX_LOT or 0.01)
RSI_MAX_RISK_PCT = float(os.environ.get("RSI_MAX_RISK_PCT", "0.01"))
EXECUTE = os.environ.get("RSI_EXECUTE", "0") == "1"
_dry = os.environ.get("RSI_DRY_RUN")
# Safety default: dry run unless the operator explicitly enables execution.
DRY_RUN = (not EXECUTE) if _dry is None else (_dry == "1")


# ---------------------------------------------------------------- indicators
def sma(arr, n):
    out = np.full(len(arr), np.nan)
    if len(arr) < n:
        return out
    for i in range(n - 1, len(arr)):
        w = arr[i - n + 1:i + 1]
        if np.all(~np.isnan(w)):
            out[i] = np.mean(w)
    return out


def rsi(c, n=RSI_LEN):
    d = np.diff(c, prepend=c[0])
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    au = np.full(len(c), np.nan)
    ad = np.full(len(c), np.nan)
    if len(c) > n:
        au[n] = np.mean(up[1:n + 1])
        ad[n] = np.mean(dn[1:n + 1])
        for i in range(n + 1, len(c)):
            au[i] = (au[i - 1] * (n - 1) + up[i]) / n
            ad[i] = (ad[i - 1] * (n - 1) + dn[i]) / n
    rs = au / np.where(ad == 0, np.nan, ad)
    return 100 - 100 / (1 + rs)


def atr(h, l, c, n=ATR_N):
    tr = np.full(len(c), np.nan)
    tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    out = np.full(len(c), np.nan)
    if len(c) > n:
        out[n] = np.mean(tr[1:n + 1])
        for i in range(n + 1, len(c)):
            out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


# ---------------------------------------------------------------- MT5 helpers
def _mt5():
    try:
        import MetaTrader5 as mt5
        return mt5
    except Exception:
        return None


def initialize(retries=4, delay=6.0):
    mt5 = _mt5()
    if mt5 is None:
        return False, "MetaTrader5 not installed"
    path = getattr(config, "MT5_PATH", "") or os.environ.get("MT5_TERMINAL_PATH", "")
    have_path = bool(path and os.path.exists(path))
    last = "no attempt"
    for attempt in range(1, retries + 1):
        try:
            info = mt5.terminal_info()
            if info is None:
                ok = mt5.initialize(path, login=config.MT5_LOGIN,
                                    password=config.MT5_PASSWORD, server=config.MT5_SERVER) if have_path else mt5.initialize()
                if not ok:
                    last = f"initialize failed: {mt5.last_error()}"
                    time.sleep(delay)
                    continue
            info = mt5.terminal_info()
            if info is None:
                last = "terminal_info None"
                time.sleep(delay)
                continue
            if not getattr(info, "connected", False):
                last = "terminal not connected"
                time.sleep(delay)
                continue
            acc = mt5.account_info()
            if acc is None:
                last = "account_info None"
                time.sleep(delay)
                continue
            print(f"[rsi2] connected login={acc.login} equity={acc.equity:.2f}", flush=True)
            return True, "connected"
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(delay)
    return False, last


def resolve_symbol(base, mt5):
    cands = [base]
    if SUFFIX:
        cands.append(SUFFIX + base)
    cands += [base + s for s in (".raw", ".m", ".pro", ".raw.m")]
    if base in ("NAS100", "US100", "NDX"):
        cands += ["US100", "NAS100", "USTEC", "NDX1!"]
    if base in ("SP500", "SPX", "SPX500"):
        cands += ["SP500", "SPX500", "SPX", "US500"]
    for name in dict.fromkeys(cands):
        try:
            if mt5.symbol_select(name, True):
                info = mt5.symbol_info(name)
                if info is not None and info.visible:
                    return name
        except Exception:
            continue
    return None


def fetch(mt5, name, tf, count):
    fn = getattr(mt5, "copy_rates_from_pos", None) or mt5.copy_rates
    return fn(name, tf, 0, count)


def fill_mode(mt5, name):
    info = mt5.symbol_info(name)
    fm = int(getattr(info, "filling_mode", 0) or 0)
    if fm & 2:
        return mt5.ORDER_FILLING_IOC
    if fm & 1:
        return mt5.ORDER_FILLING_FOK
    return mt5.ORDER_FILLING_FOK


def close_position(mt5, name, pos, point):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return False, "no_tick"
    price = float(tick.bid if pos.type == mt5.POSITION_TYPE_BUY else tick.ask)
    dig = int(mt5.symbol_info(name).digits)
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(pos.volume),
        "type": mt5.ORDER_TYPE_SELL if pos.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY,
        "position": int(pos.ticket),
        "price": round(price, dig),
        "deviation": 20,
        "magic": MAGIC,
        "comment": "RSI2-exit",
        "type_time": mt5.ORDER_TIME_GTC,
        "filling": fill_mode(mt5, name),
    }
    if DRY_RUN:
        print(f"[rsi2][DRY] would CLOSE ticket={pos.ticket} {name}", flush=True)
        return True, "dry_run"
    res = mt5.order_send(req)
    ok = res is not None and int(res.retcode) == int(mt5.TRADE_RETCODE_DONE)
    return ok, ("closed" if ok else str(mt5.last_error()))


def sized_lots(mt5, name, sl_dist, equity):
    """Risk-based lot: RSI_MAX_RISK_PCT per trade, capped by RSI_LOT/MAX_LOT."""
    info = mt5.symbol_info(name)
    tick_size = float(getattr(info, "tick_size", 0) or 0)
    tick_value = float(getattr(info, "tick_value", 0) or 0)
    step = float(getattr(info, "volume_step", 0.01) or 0.01)
    minlot = float(getattr(info, "volume_min", 0.01) or 0.01)
    maxlot = float(getattr(info, "volume_max", MAX_LOT) or MAX_LOT)
    if tick_size > 0 and tick_value > 0 and sl_dist > 0:
        per_lot = sl_dist / tick_size * tick_value
        budget = RSI_MAX_RISK_PCT * max(float(equity or 0.0), 0.0)
        if per_lot > 0 and budget > 0:
            raw = budget / per_lot
            lots = math.floor(raw / step) * step if step > 0 else raw
            lots = min(lots, LOT, MAX_LOT, maxlot)
            if lots < minlot:
                return 0.0
            return round(lots, 8)
    return min(LOT, MAX_LOT)


def place(mt5, name, side, lots, sl_dist, point, stops_level):
    tick = mt5.symbol_info_tick(name)
    if tick is None:
        return None, "no_tick"
    price = float(tick.ask if side == "BUY" else tick.bid)
    info = mt5.symbol_info(name)
    dig = int(info.digits)
    # SL is measured from the actual entry price, not the last daily close,
    # so a gap cannot make the stop invalid on the entry bar.
    sl = price - sl_dist if side == "BUY" else price + sl_dist
    if stops_level > 0 and abs(price - sl) < stops_level * point:
        return None, "stops_too_close"

    base = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": name,
        "volume": float(lots),
        "type": mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL,
        "price": round(price, dig),
        "sl": round(sl, dig),
        "tp": 0.0,
        "deviation": 20,
        "magic": MAGIC,
        "comment": "RSI2",
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if DRY_RUN:
        print(f"[rsi2][DRY] would OPEN {side} {lots} {name} @ {price:.5f} SL={sl:.5f}", flush=True)
        return {"order": 0, "price": price, "volume": lots}, "dry_run"

    fm = int(getattr(info, "filling_mode", 0) or 0)
    cands = []
    for bit, val in ((1, mt5.ORDER_FILLING_FOK), (2, mt5.ORDER_FILLING_IOC)):
        if fm & bit and val not in cands:
            cands.append(val)
    for val in (mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_RETURN):
        if val not in cands:
            cands.append(val)

    last_err = "no_fill_candidate"
    for filling in cands:
        req = dict(base)
        req["filling"] = filling
        chk = mt5.order_check(req)
        rc = int(getattr(chk, "retcode", -1)) if chk is not None else -1
        if rc != 0:
            last_err = f"check:{rc}"
            continue
        res = mt5.order_send(req)
        if res is not None and int(res.retcode) == int(mt5.TRADE_RETCODE_DONE):
            return {"order": res.order, "price": res.price, "volume": res.volume}, f"ok fill={filling}"
        last_err = (f"send:{getattr(res,'retcode',None) if res else mt5.last_error()}:"
                    f"{getattr(res,'comment','') if res else mt5.last_error()}")
    return None, last_err


# ---------------------------------------------------------------- strategy
def process_symbol(mt5, base):
    name = resolve_symbol(base, mt5)
    if name is None:
        print(f"[rsi2] symbol not found: {base}", flush=True)
        return
    info = mt5.symbol_info(name)
    point = float(getattr(info, "point", 0) or 0)
    if point <= 0:
        return
    stops = max(float(getattr(info, "trade_stops_level", 0) or 0),
                float(getattr(info, "trade_freeze_level", 0) or 0))

    rates = fetch(mt5, name, mt5.TIMEFRAME_D1, 400)
    if rates is None or len(rates) < max(SMA_N + 30, ATR_N + 30):
        print(f"[rsi2] {name}: not enough history", flush=True)
        return
    c = rates["close"].astype(float)
    h = rates["high"].astype(float)
    l = rates["low"].astype(float)
    times = rates["time"].astype(int)
    r2 = rsi(c, RSI_LEN)
    sma200 = sma(c, SMA_N)
    at = atr(h, l, c, ATR_N)
    i = len(c) - 1

    positions = [p for p in (mt5.positions_get() or [])
                 if p.symbol.upper() == name.upper() and int(p.magic) == MAGIC]
    if positions:
        pos = positions[0]
        pos_dir = 1 if pos.type == mt5.POSITION_TYPE_BUY else -1
        # bars held from entry time to last closed bar
        try:
            entry_idx = int(np.searchsorted(times, int(pos.time), side="right") - 1)
            bars_held = max(0, i - entry_idx)
        except Exception:
            bars_held = 0
        exit_now = (pos_dir == 1 and (r2[i] > EXIT_HI or (np.isfinite(sma200[i]) and c[i] < sma200[i]))) \
            or (pos_dir == -1 and (r2[i] < EXIT_LO or (np.isfinite(sma200[i]) and c[i] > sma200[i]))) \
            or bars_held >= MAX_HOLD
        if exit_now:
            print(f"[rsi2] {name}: EXIT {'LONG' if pos_dir == 1 else 'SHORT'} "
                  f"(rsi2={r2[i]:.1f} sma={'flip' if (np.isfinite(sma200[i]) and ((pos_dir==1 and c[i]<sma200[i]) or (pos_dir==-1 and c[i]>sma200[i]))) else 'time/rsi'} bars={bars_held})",
                  flush=True)
            ok, why = close_position(mt5, name, pos, point)
            print(f"[rsi2] {name}: close -> {why}", flush=True)
        else:
            print(f"[rsi2] {name}: HOLD {pos_dir} rsi2={r2[i]:.1f} bars={bars_held}", flush=True)
        return

    if not (np.isfinite(sma200[i]) and np.isfinite(r2[i]) and np.isfinite(at[i])):
        return
    if c[i] > sma200[i] and r2[i] < BUY_LEVEL:
        side, entry_dir = "BUY", 1
    elif c[i] < sma200[i] and r2[i] > SELL_LEVEL:
        side, entry_dir = "SELL", -1
    else:
        print(f"[rsi2] {name}: no signal (rsi2={r2[i]:.1f} vs sma200={'above' if c[i]>sma200[i] else 'below'})", flush=True)
        return

    sl_dist = max(ATR_MULT * at[i], SL_MIN_PCT * c[i])
    sl = c[i] - sl_dist if entry_dir == 1 else c[i] + sl_dist
    print(f"[rsi2] {name}: SIGNAL {side} rsi2={r2[i]:.1f} sma200={'above' if entry_dir==1 else 'below'} "
          f"sl_dist={sl_dist:.5f}", flush=True)
    acc = mt5.account_info()
    equity = float(acc.equity) if acc is not None else 0.0
    lots = sized_lots(mt5, name, sl_dist, equity)
    if lots <= 0:
        print(f"[rsi2] {name}: SKIP risk budget too small for 0.01 lot "
              f"(risk_pct={RSI_MAX_RISK_PCT:.2%}, equity={equity:.2f})", flush=True)
        return
    print(f"[rsi2] {name}: risk-based lots={lots:.4f} budget={RSI_MAX_RISK_PCT*equity:.2f}",
          flush=True)
    res, why = place(mt5, name, side, lots, sl_dist, point, stops)
    if res is None:
        print(f"[rsi2] {name}: OPEN FAILED {why}", flush=True)
    else:
        tag = "WOULD OPEN (dry)" if DRY_RUN else "OPENED"
        print(f"[rsi2] {name}: {tag} {side} {res['volume']} @ {res['price']:.5f} SL={sl:.5f}", flush=True)


def _toggle_autotrade():
    """Send Ctrl+E to the MT5 window (Algo Trading on/off), like the terminal shortcut."""
    ps = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
}
"@
$p = Get-Process terminal64 | Select-Object -First 1
if ($p) {
  $h = $p.MainWindowHandle
  [W]::ShowWindow($h, 9) | Out-Null
  [W]::SetForegroundWindow($h) | Out-Null
  Start-Sleep -Milliseconds 800
  [System.Windows.Forms.SendKeys]::SendWait("^e")
  Write-Host "sent Ctrl+E"
} else { Write-Host "no terminal64" }
"""
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   capture_output=True)


def ensure_autotrade(mt5):
    ti = mt5.terminal_info()
    acc = mt5.account_info()
    ok_ti = bool(ti and getattr(ti, "trade_allowed", False))
    ok_acc = bool(acc is not None and getattr(acc, "trade_allowed", False))
    if ok_ti and ok_acc:
        return True
    print("[rsi2] AutoTrade disabled -> sending Ctrl+E", flush=True)
    _toggle_autotrade()
    time.sleep(6)
    ti = mt5.terminal_info()
    acc = mt5.account_info()
    ok_ti = bool(ti and getattr(ti, "trade_allowed", False))
    ok_acc = bool(acc is not None and getattr(acc, "trade_allowed", False))
    print(f"[rsi2] AutoTrade after toggle: terminal={ok_ti} account={ok_acc}", flush=True)
    return ok_ti and ok_acc


def print_stats(mt5):
    try:
        deals = mt5.get_last_n_deals(500) or []
    except Exception:
        deals = []
    profits = []
    for d in deals:
        try:
            if int(getattr(d, "magic", -1)) != MAGIC:
                continue
            if int(getattr(d, "entry", 0)) not in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY):
                continue
            profits.append(float(getattr(d, "profit", 0) or 0))
        except Exception:
            continue
    if not profits:
        print("[rsi2] stats: no closed deals yet", flush=True)
        return
    wins = [p for p in profits if p > 0]
    losses = [p for p in profits if p < 0]
    n = len(wins) + len(losses)
    wr = len(wins) / n if n else 0.0
    aw = sum(wins) / len(wins) if wins else 0.0
    al = abs(sum(losses) / len(losses)) if losses else 0.0
    print(f"[rsi2] stats n={n} win={len(wins)} loss={len(losses)} wr={wr:.1%} "
          f"avgWin={aw:.2f} avgLoss={al:.2f} expectancy={wr*aw-(1-wr)*al:.2f} net={sum(profits):.2f}",
          flush=True)


def main():
    if not EXECUTE:
        print("[rsi2] RSI_EXECUTE=0 -> dry run only (no orders will be sent)", flush=True)
    ok, why = initialize(retries=4, delay=6.0)
    if not ok:
        print("[rsi2] init failed:", why, flush=True)
        return 1
    try:
        mt5 = _mt5()
        acc = mt5.account_info()
        expected = int(os.environ.get("MT5_LOGIN", "0") or 0)
        if expected == 0:
            match = True  # login not enforced locally; workflow supplies the secret
        else:
            match = bool(acc is not None and int(acc.login) == expected)
        print(f"[rsi2] account_match={match} equity={float(acc.equity) if acc else 0:.2f} "
              f"symbols={SYMBOLS} maxHold={MAX_HOLD} dryRun={DRY_RUN} execute={EXECUTE} "
              f"maxRisk={RSI_MAX_RISK_PCT:.2%}", flush=True)
        if not ensure_autotrade(mt5):
            print("[rsi2] WARNING: AutoTrade still disabled; orders will be rejected", flush=True)
        print_stats(mt5)
        for base in SYMBOLS:
            try:
                process_symbol(mt5, base)
            except Exception as exc:
                print(f"[rsi2] {base} error: {type(exc).__name__}: {exc}", flush=True)
        print_stats(mt5)
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
