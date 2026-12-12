# -*- coding: utf-8 -*-
"""
اختبارات `multi_bot/executor.py` — **جافة بالكامل**: لا اتصال، لا شبكة، لا أوامر.

تُستخدم واجهة MT5 وهمية (`FakeMT5`) تفشل صراحةً عند أي استدعاء، كي يُثبَت
كل اختبار أن المسار المُختبَر لا يلمس الوسيط إطلاقاً قبل أن تسمح البوابات.
"""
import ast
import inspect

import pytest

from multi_bot import config, executor


# ------------------------------------------------------------- واجهة وهمية

class _Info:
    digits = 2
    point = 0.01
    trade_stops_level = 0
    trade_freeze_level = 0


class _Tick:
    def __init__(self, price):
        self.ask = price
        self.bid = price


class FakeMT5:
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    TRADE_ACTION_DEAL = 5
    ORDER_TIME_GTC = 0

    def __init__(self, price=2000.00, stops_level=0):
        self.price = price
        self.info = _Info()
        self.info.trade_stops_level = stops_level
        self.calls = []

    def symbol_select(self, sym, select):
        self.calls.append(("symbol_select", sym))
        return True

    def symbol_info(self, sym):
        self.calls.append(("symbol_info", sym))
        return self.info

    def symbol_info_tick(self, sym):
        self.calls.append(("symbol_info_tick", sym))
        return _Tick(self.price)

    # لا يُعرَض أي من هاتين الدالتين في الاختبارات الجافة — إن استُدعيتا فهذا فشل.
    def order_check(self, request):      # pragma: no cover
        raise AssertionError("order_check must not be reached in a dry test")

    def order_send(self, request):       # pragma: no cover
        raise AssertionError("order_send must never be called by a test")


class ExplodingMT5:
    """أي محاولة للاتصال بالوسيط تُفشل الاختبار فوراً."""

    def __getattr__(self, name):         # pragma: no cover
        raise AssertionError("broker touched: %s" % name)


@pytest.fixture
def fake_mt5(monkeypatch):
    def _install(price=2000.00, stops_level=0):
        fake = FakeMT5(price, stops_level)
        monkeypatch.setattr(executor, "_mt5", lambda: fake)
        return fake
    return _install


# --------------------------------------------------------- تحقّق التحضير

def test_rejects_unknown_side(fake_mt5):
    fake_mt5()
    assert executor._prepare("XAUUSD", "HOLD", 0.01, 1990.0, 2010.0)[1] == "invalid_side"


def test_rejects_non_numeric_stops(fake_mt5):
    fake_mt5()
    assert executor._prepare("XAUUSD", "BUY", 0.01, None, 2010.0)[1] == "invalid_stops"


def test_rejects_non_finite_stops(fake_mt5):
    fake_mt5()
    why = executor._prepare("XAUUSD", "BUY", 0.01, float("nan"), 2010.0)[1]
    assert why == "non_finite_price_or_stops"


def test_rejects_buy_stop_above_the_price(fake_mt5):
    fake_mt5(price=2000.0)
    why = executor._prepare("XAUUSD", "BUY", 0.01, 2010.0, 2020.0)[1]
    assert why == "bad_stops_buy"


def test_rejects_sell_stop_below_the_price(fake_mt5):
    fake_mt5(price=2000.0)
    why = executor._prepare("XAUUSD", "SELL", 0.01, 1990.0, 1980.0)[1]
    assert why == "bad_stops_sell"


def test_rejects_stops_inside_the_broker_distance(fake_mt5):
    # trade_stops_level=10 × point=0.01 → 0.10 على كل جانب
    fake_mt5(price=2000.0, stops_level=10)
    why = executor._prepare("XAUUSD", "BUY", 0.01, 1999.95, 2010.0)[1]
    assert why == "stops_too_close"


def test_valid_buy_produces_a_clean_request(fake_mt5):
    fake_mt5(price=2000.0)
    prepared, why = executor._prepare("XAUUSD", "BUY", 0.01, 1990.0, 2010.0)
    assert why == "ok"
    req = prepared["request"]
    assert req["comment"] == ""            # قاعدة الخصوصية: لا تعليق يُرسل للوسيط
    assert req["volume"] == 0.01           # اللوت ثابت 0.01
    assert req["sl"] < req["price"] < req["tp"]


# ------------------------------------------------------------- بوابات الفتح

def test_dry_run_blocks_before_touching_the_broker(monkeypatch):
    monkeypatch.setattr(executor, "_mt5", lambda: ExplodingMT5())
    monkeypatch.setattr(config, "DRY_RUN", True)
    assert executor.open_position("XAUUSD", "BUY", 0.01, 1990.0, 2010.0) == \
        (None, "dry_run_enabled")


def test_execution_gate_blocks_before_touching_the_broker(monkeypatch):
    monkeypatch.setattr(executor, "_mt5", lambda: ExplodingMT5())
    monkeypatch.setattr(config, "DRY_RUN", False)
    monkeypatch.setattr(config, "EXECUTE_ENABLED", False)
    assert executor.open_position("XAUUSD", "BUY", 0.01, 1990.0, 2010.0) == \
        (None, "execution_disabled")


def test_lot_cap_blocks_before_touching_the_broker(monkeypatch):
    monkeypatch.setattr(executor, "_mt5", lambda: ExplodingMT5())
    monkeypatch.setattr(config, "DRY_RUN", False)
    monkeypatch.setattr(config, "EXECUTE_ENABLED", True)
    blocked = executor.open_position("XAUUSD", "BUY", 0.05, 1990.0, 2010.0)
    assert blocked == (None, "lot_cap:%s" % config.MAX_LOT)


def test_check_order_reports_prepare_failure(fake_mt5):
    fake_mt5()
    status, detail = executor.check_order("XAUUSD", "HOLD", 0.01, 1990.0, 2010.0)
    assert status == "prepare_failed"
    assert detail["error"] == "invalid_side"


def test_check_order_stops_at_the_lot_cap_without_the_broker(fake_mt5):
    fake_mt5(price=2000.0)
    status, detail = executor.check_order("XAUUSD", "BUY", 0.05, 1990.0, 2010.0)
    assert status == "lot_cap"
    assert detail["error"].startswith("0.05>")


def test_check_order_never_sends_an_order():
    """ثابت أمان: دالة الفحص الجاف لا تستدعي `order_send` إطلاقاً (يُفحص الـ AST)."""
    tree = ast.parse(inspect.getsource(executor))
    func = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "check_order")
    called = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            fn = node.func
            called.add(fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", ""))
        if isinstance(node, ast.Attribute):
            called.add(node.attr)
    assert "order_send" not in called
