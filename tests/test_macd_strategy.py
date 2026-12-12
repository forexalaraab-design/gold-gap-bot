# -*- coding: utf-8 -*-
"""
اختبارات `multi_bot/strat_macd_ma200.py` — **جافة بالكامل**: بيانات
اصطناعية فقط، لا MT5 ولا شبكة ولا أوامر.

الغرض: تثبيت منطق الإشارة كي لا يُكسَر صامتاً — خصوصاً الأربعة:
(1) التقاطع يُقيَّم على آخر شمعة مغلقة فقط، (2) حداثة الإشارة،
(3) ترتيب الوقف/الهدف بعد التشويش، (4) اللوت 0.01 الثابت.
"""
import pytest

from multi_bot import config
from multi_bot import strat_macd_ma200 as strat

BASE = 1700000000          # زمن اصطناعي (epoch ثابت)


def _make(closes, spread=0.3):
    """أشرطة H1 اصطناعية حول سلسلة إغلاقات (شمعة في الساعة)."""
    n = len(closes)
    return {
        "time": [BASE + i * 3600 for i in range(n)],
        "open": list(closes),
        "high": [c + spread for c in closes],
        "low": [c - spread for c in closes],
        "close": list(closes),
    }


def _pattern():
    """
    نمط مُعايَر: ثابت → صعود → تصحيح → ارتداد قصير.
    (مُضبوط عملياً ليقع التقاطع MACD تحت الصفر على آخر شمعة مع إغلاق
    فوق EMA200 — انظر جدول الشبكة في سجل الغرفة.)
    """
    c = [100.0] * 200
    for i in range(1, 31):                       # صعود 100 → 106
        c.append(100.0 + 6.0 * i / 30)
    for i in range(1, 13):                       # تصحيح 106 → 101
        c.append(106.0 - 5.0 * i / 12)
    for i in range(1, 9):                        # ارتداد 101 → 103
        c.append(101.0 + 2.0 * i / 8)
    return c


def _now(closes, extra_sec=60):
    """الآن = إغلاق آخر شمعة + extra (الشمعة مغلقة إذا extra < 3600)."""
    return BASE + (len(closes) - 1) * 3600 + 3600 + extra_sec


# ------------------------------------------------------------- مؤشرات

def test_ema_series_is_empty_below_the_period():
    assert strat.ema_series([1.0] * 199, 200) == []


def test_ema_series_of_a_constant_equals_the_constant():
    out = strat.ema_series([5.0] * 300, 200)
    assert len(out) == 300
    assert out[199] == pytest.approx(5.0)
    assert out[-1] == pytest.approx(5.0)


def test_macd_series_is_aligned_and_none_before_warmup():
    closes = [100.0 + 0.01 * i for i in range(300)]
    macd, sig = strat.macd_series(closes)
    assert len(macd) == len(sig) == len(closes)
    assert macd[0] is None and sig[0] is None      # قبل جاهزية slow+signal
    assert macd[34] is not None and sig[34] is not None
    # خط MACD = فرق المتوسطين الأسويين
    ef = strat.ema_series(closes, 12)
    es = strat.ema_series(closes, 26)
    assert macd[100] == pytest.approx(ef[100] - es[100])


def test_atr_none_for_short_history():
    assert strat.atr14([1.0] * 10, [1.0] * 10, [1.0] * 10) is None


# ------------------------------------------------------------- الإشارة

def test_signal_buy_on_the_last_closed_bar():
    closes = _pattern()
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is not None, why
    assert sig["side"] == "BUY"
    assert sig["macd"] < 0                       # تقاطع تحت الصفر
    assert sig["close"] > sig["ema200"]           # إغلاق خلف المتوسط
    assert sig["stop"] < sig["close"]             # وقف شرائي أسفل السعر
    assert sig["age_min"] <= strat.MAX_SIGNAL_AGE_MIN


def test_signal_sell_is_the_mirrored_pattern():
    closes = [200.0 - v for v in _pattern()]      # انعكاس خطي كامل
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is not None, why
    assert sig["side"] == "SELL"
    assert sig["macd"] > 0                        # تقاطع فوق الصفر
    assert sig["close"] < sig["ema200"]
    assert sig["stop"] > sig["close"]


def test_no_signal_on_a_flat_market():
    closes = [100.0] * 300
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is None
    assert why == "no_signal"


def test_stale_signal_is_rejected():
    closes = _pattern()
    now = _now(closes) + (strat.MAX_SIGNAL_AGE_MIN + 1) * 60
    sig, why = strat.signal_from_bars(_make(closes), now)
    assert sig is None
    assert why.startswith("stale_signal")


def test_forming_bar_is_ignored():
    """الشمعة غير المُغلقة لا تُقيَّم — لا إشارة من شمعة قيد التشكّل."""
    closes = _pattern()
    now = BASE + (len(closes) - 1) * 3600 + 60     # الشمعة الأخيرة مفتوحة
    sig, why = strat.signal_from_bars(_make(closes), now)
    assert sig is None
    assert why == "no_signal"


def test_insufficient_bars_reports_the_count():
    closes = [100.0] * 100
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is None
    assert why.startswith("insufficient_bars")


# ------------------------------------------------------- بناء الفرصة

def _buy_sig():
    closes = _pattern()
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is not None, why
    return sig


def test_build_opportunity_buy_orders_and_sizes():
    sig = _buy_sig()
    tick = {"bid": 103.0, "ask": 103.2, "spread": 0.2}
    opp, why = strat.build_opportunity(sig, tick, "XAUUSD")
    assert opp is not None, why
    assert opp["side"] == "BUY"
    assert opp["sl"] < opp["entry"] < opp["tp"]
    assert opp["lots"] == config.MAX_LOT == 0.01   # اللوت ثابت في الكود
    rr = (opp["tp"] - opp["entry"]) / (opp["entry"] - opp["sl"])
    assert 1.3 <= rr <= 1.7                        # 1.5 ± تشويش (10%)


def test_build_opportunity_sell_orders_the_stops():
    closes = [200.0 - v for v in _pattern()]
    sig, why = strat.signal_from_bars(_make(closes), _now(closes))
    assert sig is not None, why
    tick = {"bid": 96.8, "ask": 97.0, "spread": 0.2}
    opp, why = strat.build_opportunity(sig, tick, "XAUUSD")
    assert opp is not None, why
    assert opp["side"] == "SELL"
    assert opp["sl"] > opp["entry"] > opp["tp"]
    assert opp["lots"] == 0.01


def test_build_opportunity_rejects_a_wide_spread():
    sig = _buy_sig()
    tick = {"bid": 103.0, "ask": 103.2, "spread": config.MAX_SPREAD_USD + 1.0}
    opp, why = strat.build_opportunity(sig, tick, "XAUUSD")
    assert opp is None
    assert why.startswith("spread_wide")


def test_build_opportunity_rejects_a_stop_on_the_wrong_side():
    sig = _buy_sig()
    # سعر دخول أسفل الوقف (قفزة سفلية) → لا صفقة
    tick = {"bid": sig["stop"] - 1.0, "ask": sig["stop"] - 0.8, "spread": 0.2}
    opp, why = strat.build_opportunity(sig, tick, "XAUUSD")
    assert opp is None
    assert why == "stop_invalid"


def test_build_opportunity_never_flips_the_order(monkeypatch):
    """مهما كان التشويش: الترتيب محفوظ على300 بذرة."""
    import random
    sig = _buy_sig()
    tick = {"bid": 103.0, "ask": 103.2, "spread": 0.2}
    for seed in range(300):
        random.seed(seed)
        opp, why = strat.build_opportunity(sig, tick, "XAUUSD")
        assert opp is not None, why
        assert opp["sl"] < opp["entry"] < opp["tp"], "seed=%s" % seed
