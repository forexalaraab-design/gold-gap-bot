# -*- coding: utf-8 -*-
"""
multi_bot/strat_macd_ma200.py — إشارة EMA200 + MACD(12,26,9) على إطار H1.

المنشأ (2026-12-12): استراتيجية الفيديو المُختبَرة في
`team_room/2026-12-12-backtest-macd-ma200.md` — النسخة الصامدة خارج
العينة (XAUUSD H1: PF 1.95 بناء / 1.56 اختبار): وقف آخر 10 شرط موسّع
بـATR×2، هدف 1:1.5، ودخول مع الاتجاه بعد التقاطع.

الافتراضات المعلنة (كما في الاختبار حرفياً):
  1. الإشارة تُقيَّم على **آخر شمعة H1 مغلقة فقط** (لا الشمعة قيد
     التشكّل) — التقاطع يحدث في شمعة واحدة، فلا إعادة دخول.
  2. حداثة: عمر الإشارة ≤ MACD_MAX_SIGNAL_AGE_MIN (90 دقيقة افتراضياً
     — تأخير GitHub cron المقاس 44 دقيقة)؛ المتأخر يُرفض بدل دخول مشوَّه.
  3. لوت ثابت 0.01 (قاعدة المشروع — لا env يتجاوزه).
  4. لا بصمة آلية: entry/SL/TP تمرّ عبر jitter_price + jitter_sl_tp
     (بند AGENTS.md §1)، والتعليق فارغ دائماً (§0).

هذه الوحدة **لا ترسل أوامر إطلاقاً** — إشارة فقط؛ التنفيذ عبر
`main_macd.py` بنفس طبقات الأمان של multi-bot.
"""
import os
import time

from multi_bot import config
from multi_bot.risk import jitter_price, jitter_sl_tp

# ---- ثوابت الاستراتيجية (مطابقة للاختبار) ----
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
EMA_PERIOD = 200
ATR_PERIOD = 14
SWING_N = 10
ATR_WIDEN = 2.0
RR = 1.5
DEFAULT_BARS = 300
H1_SEC = 3600

# ---- إعدادات تشغيل (env اختيارية — الافتراضيات محلية آمنة) ----
SYMBOLS = [s.strip().upper() for s in
           os.environ.get("MACD_SYMBOLS", "XAUUSD").split(",") if s.strip()]
BARS_N = int(os.environ.get("MACD_BARS", str(DEFAULT_BARS)))
MAX_SIGNAL_AGE_MIN = int(os.environ.get("MACD_MAX_SIGNAL_AGE_MIN", "90"))


# --------------------------------------------------------------- مؤشرات
def ema_series(vals, period):
    """EMA على كامل السلسلة — قيم None قبل الجاهزية (مثل backtest)."""
    if len(vals) < period:
        return []
    k = 2.0 / (period + 1)
    out = [None] * (period - 1)
    e = sum(vals[:period]) / period
    out.append(e)
    for v in vals[period:]:
        e = v * k + e * (1 - k)
        out.append(e)
    return out


def macd_series(closes, fast=MACD_FAST, slow=MACD_SLOW, signal=MACD_SIGNAL):
    """(خط MACD, خط الإشارة) بالتاريخ نفسه — None قبل الجاهزية."""
    ef = ema_series(closes, fast)
    es = ema_series(closes, slow)
    macd = [(f - s) if (f is not None and s is not None) else None
            for f, s in zip(ef, es)]
    ready = [m for m in macd if m is not None]
    sig = ema_series(ready, signal)
    sig_full = [None] * (len(macd) - len(sig)) + sig
    return macd, sig_full


def atr14(highs, lows, closes, period=ATR_PERIOD):
    """ATR بسيط (متوسط TR) — None عند نقص البيانات."""
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    return sum(trs[-period:]) / period


# --------------------------------------------------------------- بيانات
def _mt5():
    try:
        import MetaTrader5 as mt5
        return mt5
    except Exception:
        return None


def fetch_h1(symbol, bars=None):
    """(بيانات H1, سبب) من MT5 — بلا احتياطي ياهو (السحابة تملك MT5)."""
    mt5 = _mt5()
    if mt5 is None:
        return None, "mt5_missing"
    sym = (config.MT5_SYMBOL_SUFFIX + symbol).upper()
    count = int(bars or BARS_N)
    rates = None
    for attempt in (1, 2, 3):
        try:
            mt5.symbol_select(sym, True)
            rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_H1, 0, count)
        except Exception:
            rates = None
        if rates is not None and len(rates) >= EMA_PERIOD + SWING_N + 2:
            break
        if attempt < 3:
            time.sleep(2.0)
    if rates is None or len(rates) < EMA_PERIOD + SWING_N + 2:
        return None, "no_h1_bars:%s" % sym
    return {
        "time": [int(v) for v in rates["time"]],
        "open": [float(v) for v in rates["open"]],
        "high": [float(v) for v in rates["high"]],
        "low": [float(v) for v in rates["low"]],
        "close": [float(v) for v in rates["close"]],
    }, "ok"


def fetch_tick(symbol):
    """(tick: bid/ask/spread, سبب) — من الوسيط مباشرة."""
    mt5 = _mt5()
    if mt5 is None:
        return None, "mt5_missing"
    sym = (config.MT5_SYMBOL_SUFFIX + symbol).upper()
    try:
        mt5.symbol_select(sym, True)
        tick = mt5.symbol_info_tick(sym)
    except Exception:
        return None, "tick_failed"
    if tick is None or tick.bid <= 0 or tick.ask <= 0:
        return None, "no_tick"
    return {"bid": float(tick.bid), "ask": float(tick.ask),
            "spread": float(tick.ask - tick.bid)}, "ok"


# --------------------------------------------------------------- الإشارة
def signal_from_bars(bars, now_ts):
    """
    (إشارة | None, سبب). تُقيَّم على آخر شمعة **مغلقة** فقط:
    تقاطع MACD تحت/فوق الصفر + إغلاق خلف/أمام EMA200 + حداثة + وقف swing±ATR.
    """
    times = bars.get("time") or []
    closes = bars.get("close") or []
    highs = bars.get("high") or []
    lows = bars.get("low") or []
    if len(times) != len(closes) or len(times) != len(highs) or len(times) != len(lows):
        return None, "ragged_bars"

    # إسقاط الشمعة قيد التشكّل (لم تُغلق بعد)
    n_closed = len(times)
    while n_closed > 0 and times[n_closed - 1] + H1_SEC > now_ts:
        n_closed -= 1
    if n_closed < EMA_PERIOD + SWING_N + 2:
        return None, "insufficient_bars:%d" % n_closed

    c = closes[:n_closed]
    h = highs[:n_closed]
    l = lows[:n_closed]
    ema = ema_series(c, EMA_PERIOD)
    macd, sig = macd_series(c)
    i = n_closed - 1
    if (macd[i] is None or sig[i] is None
            or macd[i - 1] is None or sig[i - 1] is None):
        return None, "warmup"

    cross_up = macd[i - 1] <= sig[i - 1] and macd[i] > sig[i]
    cross_dn = macd[i - 1] >= sig[i - 1] and macd[i] < sig[i]
    side = None
    if cross_up and macd[i] < 0 and c[i] > ema[i]:
        side = "BUY"
    elif cross_dn and macd[i] > 0 and c[i] < ema[i]:
        side = "SELL"
    if side is None:
        return None, "no_signal"

    age_min = (now_ts - (times[i] + H1_SEC)) / 60.0
    if age_min > MAX_SIGNAL_AGE_MIN:
        return None, "stale_signal:%.0fmin" % age_min

    a = atr14(h, l, c)
    if side == "BUY":
        swing = min(l[i - SWING_N:i])          # 10 شرط قبل شمعة الإشارة
        stop = swing - ATR_WIDEN * a if a else swing
    else:
        swing = max(h[i - SWING_N:i])
        stop = swing + ATR_WIDEN * a if a else swing
    return {"side": side, "stop": stop, "swing": swing, "atr": a,
            "macd": macd[i], "sig": sig[i], "ema200": ema[i], "close": c[i],
            "signal_time": times[i], "age_min": round(age_min, 1)}, "ok"


def build_opportunity(sig, tick, symbol):
    """
    (فرصة | None, سبب). سعر السوق الحيّ + حارس سبريد + تشويش بصمة
    + لوت 0.01 ثابت. (فحص المخاطرة بالدولار في main_macd — يحتاج MT5.)
    """
    side = sig["side"]
    if tick.get("spread", 0.0) > config.MAX_SPREAD_USD:
        return None, "spread_wide:%.2f>%.2f" % (
            tick["spread"], config.MAX_SPREAD_USD)
    entry = float(tick["ask"] if side == "BUY" else tick["bid"])
    stop = float(sig["stop"])
    if side == "BUY" and not (stop < entry):
        return None, "stop_invalid"
    if side == "SELL" and not (stop > entry):
        return None, "stop_invalid"

    entry_j = jitter_price(entry, config.ENTRY_JITTER_FRAC)
    dist = abs(entry_j - stop)
    if dist <= 0:
        return None, "zero_distance"
    tp = entry_j + RR * dist if side == "BUY" else entry_j - RR * dist
    sl_j, tp_j = jitter_sl_tp(stop, tp, ref=entry_j)
    # تحقق دفاعي: التشويش لا يقلب الترتيب (مُختبَر في test_risk)
    if side == "BUY" and not (sl_j < entry_j < tp_j):
        sl_j, tp_j = stop, tp
    if side == "SELL" and not (sl_j > entry_j > tp_j):
        sl_j, tp_j = stop, tp

    return {
        "symbol": symbol,
        "side": side,
        "score": 1.0,
        "entry": round(entry_j, 5),
        "sl": round(sl_j, 5),
        "tp": round(tp_j, 5),
        "lots": float(config.MAX_LOT),
        "reasons": ["macd_cross_%s_zero" % ("under" if side == "BUY" else "over"),
                    "ema200_trend", "swing_%d_atrx2" % SWING_N],
        "signal_time": sig.get("signal_time"),
        "age_min": sig.get("age_min"),
        "macd": round(float(sig.get("macd") or 0.0), 6),
    }, "ok"
