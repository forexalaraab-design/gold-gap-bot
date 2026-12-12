# -*- coding: utf-8 -*-
"""
اختبارات `multi_bot/risk.py` — **جافة بالكامل**: لا اتصال، لا شبكة، لا أوامر.

الغرض: تثبيت سلوك المخاطر كي لا يُكسَر صامتاً عند أي تعديل لاحق،
وخاصةً قاعدتَي "لا نفرض الحد الأدنى" و"السقف صلب في الكود".
"""
import random

from multi_bot import config, risk


# ---------------------------------------------------------------- حجم الصفقة

def test_position_size_never_forces_the_minimum_lot():
    """خطر ينتج كسور لوت تجاهل الحد الأدنى → الصفقة تُلغى (0.0) لا تُكبَّر."""
    lots = risk.position_size(balance=300, entry_price=4000.0,
                              sl_price=4050.0, symbol="XAUUSD")
    assert lots == 0.0


def test_position_size_rejects_zero_stop_distance():
    assert risk.position_size(1000, 1.1000, 1.1000, "EURUSD") == 0


def test_position_size_is_capped_at_max_lot():
    lots = risk.position_size(balance=100000, entry_price=1.1000,
                              sl_price=1.0990, symbol="EURUSD")
    assert lots == config.MAX_LOT


def test_position_size_never_exceeds_the_hard_cap():
    lots = risk.position_size(balance=10_000_000, entry_price=1.1000,
                              sl_price=1.0999, symbol="EURUSD")
    assert lots <= config.MAX_LOT


# ------------------------------------------------------------------- ATR / SL-TP

def test_atr_returns_none_for_a_short_history():
    assert risk.atr_from_true_range([1.0] * 10, [1.0] * 10,
                                    [1.0] * 10, period=14) is None


def test_calculate_sl_tp_orders_the_stops_for_a_buy():
    sl, tp = risk.calculate_sl_tp("BUY", 1.5,
                                  [2.0] * 30, [1.0] * 30, [1.5] * 30,
                                  symbol="EURUSD")
    assert sl is not None and tp is not None
    assert sl < 1.5 < tp


def test_calculate_sl_tp_orders_the_stops_for_a_sell():
    sl, tp = risk.calculate_sl_tp("SELL", 1.5,
                                  [2.0] * 30, [1.0] * 30, [1.5] * 30,
                                  symbol="EURUSD")
    assert sl is not None and tp is not None
    assert sl > 1.5 > tp


def test_calculate_sl_tp_honours_the_min_rr_gate(monkeypatch):
    """البوابة موجودة فعلاً: عند MIN_RR أعلى من النسبة المحقَّقة تُرفض الصفقة."""
    monkeypatch.setattr(config, "MIN_RR", 3.0)
    sl, tp = risk.calculate_sl_tp("BUY", 1.5,
                                  [2.0] * 30, [1.0] * 30, [1.5] * 30,
                                  symbol="EURUSD")
    assert sl is None and tp is None


# ------------------------------------------------------------------- التشويش

def test_jitter_sl_tp_never_flips_the_stop_side():
    """التشويش لا ينقل الوقف إلى الجانب الخطأ مهما كان البذرة."""
    for seed in range(300):
        random.seed(seed)
        sl, tp = risk.jitter_sl_tp(1.0950, 1.1100, ref=1.1000)
        assert sl < 1.1000 < tp, "seed=%s sl=%s tp=%s" % (seed, sl, tp)


def test_jitter_price_stays_near_the_reference():
    random.seed(7)
    for _ in range(200):
        j = risk.jitter_price(4000.0)
        assert abs(j - 4000.0) <= 4000.0 * config.ENTRY_JITTER_FRAC
