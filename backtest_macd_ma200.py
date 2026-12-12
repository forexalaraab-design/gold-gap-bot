# -*- coding: utf-8 -*-
"""
backtest_macd_ma200.py — اختبار استراتيجية الفيديو على بياناتنا (بحث تاريخي).

الفيديو: «اختبرت أبسط استراتيجية تداول — مؤشر الماكدي ومتوسط 200 أسي»
(السهم الممتنع، 2023-01-01). النصّ مُستخرج من الترجمة التلقالية ليوتيوب.

الافتراضات المُعلنة (غموض النصّ موثّق في team_room/2026-12-12-backtest-macd-ma200.md):
  1. «متوسط 200 أسي» = EMA200 على الإغلاقات.
  2. إشارة الشراء: تقاطع MACD(12,26,9) الإيجابي **وهو أسفل خط الصفر**
     + الإغلاق أعلى EMA200. البيع مرآته (تقاطع سالب فوق الصفر + إغلاق تحت EMA200).
     («الشمعة التي وقع فيها التقاطع أغلقت فوق المتوسطين» = الإغلاق أعلى EMA200 —
     المُتوسط الثاني غير محدد في النصّ، فاكتُفي بشريط واحد.)
  3. الوقف: أدنى/أعلى 10 شرط قبل شمعة الإشارة. الهدف = 1.5 × مسافة الوقف.
  4. المخاطرة: 2% من حقوق الملكية للصفقة (كما في الفيديو) + سبريد من cost().
  5. التنفيذ: إشارة عند إغلاق شمعة → دخول بسعر افتتاح الشمعة التالية،
     وعند تصادم الوقف والهدف في نفس اليوم: **الوقف أولاً** (محافظ).
  6. نسختان من تقنيات الفيديو: توسيع الوقف بـATR×2، وفلتر «المتوسط المائل».
     (دايفرجنس RSI خارج النطاق — يدوي وذاتي في النصّ.)

هذا السكربت بحثي: لا يستورد أي كود تنفيذ ولا يرسل أي أمر.
"""
import sys
import time

import backtest_engine as be

RISK_PCT = 0.02          # 2% لكل صفقة (كما في الفيديو)
RR = 1.5                 # عائد:مخاطرة
SWING_N = 10             # أدنى/أعلى 10 شرط = الوقف
ATR_WIDEN = 2.0          # تقنية الفيديو #1: توسيع الوقف بـ ATR×2
SLOPE_N = 5              # تقنية الفيديو #3: ميل EMA200 على 5 شرط

SYMS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD",
        "USDCAD", "XAUUSD", "NAS100", "DXY", "XAGUSD"]


# --------------------------------------------------------------- مؤشرات
def ema_series(vals, period):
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


def macd_series(closes, fast=12, slow=26, signal=9):
    """يعيد (macd_line, signal_line) بالتاريخ نفسه (قِيَم None قبل الجاهزية)."""
    ef = ema_series(closes, fast)
    es = ema_series(closes, slow)
    macd = [(f - s) if (f is not None and s is not None) else None
            for f, s in zip(ef, es)]
    ready = [m for m in macd if m is not None]
    sig = ema_series(ready, signal)
    sig_full = [None] * (len(macd) - len(sig)) + sig
    return macd, sig_full


def signal_at(i, closes, macd, sig, ema200, slope_ok_long, slope_ok_short):
    """إغلاق الشمعة i: إشارة LONG/SHORT/None (مع فلاتر الاتجاه والميل)."""
    if i < 1 or macd[i] is None or sig[i] is None or macd[i - 1] is None or sig[i - 1] is None:
        return None
    if ema200[i] is None:
        return None
    cross_up = macd[i - 1] <= sig[i - 1] and macd[i] > sig[i]
    cross_dn = macd[i - 1] >= sig[i - 1] and macd[i] < sig[i]
    if cross_up and macd[i] < 0 and closes[i] > ema200[i]:
        if slope_ok_long and not slope_ok_long(i):
            return None
        return "LONG"
    if cross_dn and macd[i] > 0 and closes[i] < ema200[i]:
        if slope_ok_short and not slope_ok_short(i):
            return None
        return "SHORT"
    return None


# --------------------------------------------------------------- محرّك
def run_symbol(bars, name, widen=False, slope_filter=False, t_from=None, t_to=None):
    """يعيد (stats, trades). مخاطرة 2%، هدف 1.5، وقف آخر قاع/قمة.
    t_from/t_to: نافذة الدخول بالطابع الزمني (الإدارة والمؤشرات على كامل السلسلة)."""
    closes = [b["c"] for b in bars]
    ema200 = ema_series(closes, 200)
    macd, sig = macd_series(closes)
    c = be.cost(name)

    def slope_long(i):
        if ema200[i] is None or ema200[i - SLOPE_N] is None:
            return False
        return ema200[i] > ema200[i - SLOPE_N]

    def slope_short(i):
        if ema200[i] is None or ema200[i - SLOPE_N] is None:
            return False
        return ema200[i] < ema200[i - SLOPE_N]

    s_long = slope_long if slope_filter else None
    s_short = slope_short if slope_filter else None

    equity, peak, max_dd = 1.0, 1.0, 0.0
    trades, pos = [], None
    start = 205  # EMA200 + MACD + slack

    for i in range(start, len(bars)):
        b = bars[i]

        # --- إدارة مركز قائم على شمعة اليوم
        if pos is not None:
            reason = exit_px = None
            if pos["side"] == "LONG":
                if b["l"] <= pos["stop"]:
                    reason, exit_px = "STOP", pos["stop"]
                elif b["h"] >= pos["target"]:
                    reason, exit_px = "TP", pos["target"]
            else:
                if b["h"] >= pos["stop"]:
                    reason, exit_px = "STOP", pos["stop"]
                elif b["l"] <= pos["target"]:
                    reason, exit_px = "TP", pos["target"]
            if reason:
                dist = pos["dist"]
                if pos["side"] == "LONG":
                    raw = (exit_px - pos["entry"]) - c
                else:
                    raw = (pos["entry"] - exit_px) - c
                pnl = pos["exposure"] * raw
                equity += pnl
                trades.append({"side": pos["side"], "reason": reason,
                               "pnl": pnl, "pnl_pct": pnl / pos["eq_before"]})
                peak = max(peak, equity)
                if peak > 0:
                    max_dd = max(max_dd, (peak - equity) / peak)
                pos = None
                if equity <= 0:
                    break
                continue  # لا إعادة دخول في يوم الإغلاق نفسه (سعر الافتتاح أقدم)
            continue  # ما زال في المركز → لا إشارة جديدة

        # --- إشارة عند إغلاق الشمعة السابقة → دخول بافتتاح اليوم
        if t_from is not None and b["t"] < t_from:
            continue
        if t_to is not None and b["t"] >= t_to:
            continue
        sig_side = signal_at(i - 1, closes, macd, sig, ema200, s_long, s_short)
        if sig_side is None or equity <= 0:
            continue

        entry = b["o"]
        if sig_side == "LONG":
            swing = min(x["l"] for x in bars[i - 1 - SWING_N:i - 1])
            stop = swing
            if widen:
                a = be.atr(bars[:i], 14)
                if a:
                    stop = swing - ATR_WIDEN * a
            if not (stop < entry):
                continue
        else:
            swing = max(x["h"] for x in bars[i - 1 - SWING_N:i - 1])
            stop = swing
            if widen:
                a = be.atr(bars[:i], 14)
                if a:
                    stop = swing + ATR_WIDEN * a
            if not (stop > entry):
                continue

        dist = abs(entry - stop)
        if dist <= 0:
            continue
        target = entry + RR * dist if sig_side == "LONG" else entry - RR * dist

        # فجوة تجاوزت الوقف/الهدف عند الافتتاح → لا صفقة (واقعية)
        if sig_side == "LONG" and (entry <= stop or entry >= target):
            continue
        if sig_side == "SHORT" and (entry >= stop or entry <= target):
            continue

        exposure = RISK_PCT * equity / dist
        pos = {"side": sig_side, "entry": entry, "stop": stop,
               "target": target, "dist": dist, "exposure": exposure,
               "eq_before": equity}

        # فحص شمعة الدخول نفسها (الوقف أولاً — محافظ)
        if sig_side == "LONG":
            if b["l"] <= stop:
                raw = (stop - entry) - c
                reason, exit_px = "STOP", stop
            elif b["h"] >= target:
                raw = (target - entry) - c
                reason, exit_px = "TP", target
            else:
                continue
        else:
            if b["h"] >= stop:
                raw = (entry - stop) - c
                reason, exit_px = "STOP", stop
            elif b["l"] <= target:
                raw = (entry - target) - c
                reason, exit_px = "TP", target
            else:
                continue
        pnl = exposure * raw
        equity += pnl
        trades.append({"side": sig_side, "reason": reason, "pnl": pnl,
                       "pnl_pct": pnl / pos["eq_before"]})
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)
        pos = None
        if equity <= 0:
            break

    # مركز مفتوح عند نهاية السجل → يُغلق بسعر الإغلاق الأخير (محايد)
    if pos is not None:
        last = bars[-1]["c"]
        raw = (last - pos["entry"] - c) if pos["side"] == "LONG" else \
              (pos["entry"] - last - c)
        pnl = pos["exposure"] * raw
        equity += pnl
        trades.append({"side": pos["side"], "reason": "EOD", "pnl": pnl,
                       "pnl_pct": pnl / pos["eq_before"]})
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)

    return {"equity": equity, "max_dd": max_dd, "trades": trades,
            "bars": len(bars),
            "range": "%s..%s" % (time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])),
                                 time.strftime("%Y-%m-%d", time.gmtime(bars[-1]["t"])))}


# --------------------------------------------------------------- تقرير
def summarize(results):
    trades = [t for r in results.values() for t in r["trades"]]
    if not trades:
        return {"trades": 0}
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gross_w = sum(t["pnl"] for t in wins)
    gross_l = -sum(t["pnl"] for t in losses)
    rets = [r["equity"] - 1.0 for r in results.values()]
    # أطول سلسلة خسائر متتالية داخل الرمز الواحد
    max_cl = 0
    for r in results.values():
        cl = 0
        for t in r["trades"]:
            cl = cl + 1 if t["pnl"] <= 0 else 0
            max_cl = max(max_cl, cl)
    return {
        "trades": len(trades),
        "win%": 100.0 * len(wins) / len(trades),
        "port_ret%": 100.0 * sum(rets) / len(rets),          # متوسط عائد الرمز (وزن متساوٍ)
        "best%": 100.0 * max(rets),
        "worst%": 100.0 * min(rets),
        "maxDD%": 100.0 * max(r["max_dd"] for r in results.values()),
        "maxConsecLoss": max_cl,
        "PF": (gross_w / gross_l) if gross_l > 0 else float("inf"),
        "long%": 100.0 * sum(1 for t in trades if t["side"] == "LONG") / len(trades),
    }


def fetch_data(interval, range_):
    data, missing = {}, []
    for label in SYMS:
        ysym = be.SYMBOLS.get(label, label)
        bars = be.fetch(ysym, range_=range_, interval=interval)
        if len(bars) < 260:
            missing.append((label, len(bars)))
            continue
        data[label] = bars
        print("data %-8s bars=%4d  %s" % (label, len(bars),
              time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])) + ".." +
              time.strftime("%Y-%m-%d", time.gmtime(bars[-1]["t"]))))
        time.sleep(0.6)
    if missing:
        print("!! MISSING/SHORT DATA:", missing)
    return data


VARIANTS = [
    ("base", False, False),
    ("+ATRx2 stop", True, False),
    ("+slope EMA200", False, True),
    ("+both", True, True),
]


def main_per(tf):
    interval = "1h" if tf == "h1" else "1d"
    range_ = "2y" if tf == "h1" else "10y"
    print("=" * 104)
    print("PER-SYMBOL | tf=%s | MACD(12,26,9)+EMA200 | risk 2%% | RR 1:%s | Yahoo %s %s"
          % (tf, RR, interval, range_))
    print("=" * 104)
    data = fetch_data(interval, range_)

    rows = []
    for label, bars in data.items():
        for vname, widen, slope in VARIANTS:
            r = run_symbol(bars, label, widen=widen, slope_filter=slope)
            s = summarize({label: r})
            rows.append((label, vname, s))

    hdr = "%-8s %-14s %6s %6s %8s %7s %6s %6s"
    print()
    print(hdr % ("symbol", "variant", "trades", "win%", "ret%", "maxCL", "PF", "long%"))
    print("-" * 104)
    for label, vname, s in rows:
        if s["trades"] == 0:
            continue
        print(hdr % (label, vname, s["trades"], "%.1f" % s["win%"],
                     "%.1f" % s["port_ret%"],
                     s["maxConsecLoss"], "%.2f" % s["PF"], "%.0f" % s["long%"]))

    # ترتيب: أفضل نتائج الرمز الواحد (PF) بحدّ أدنى 20 صفقة
    ranked = [(label, vname, s) for label, vname, s in rows if s["trades"] >= 20]
    ranked.sort(key=lambda x: -x[2]["PF"])
    print("\nTOP results (trades>=20, ranked by PF):")
    print(hdr % ("symbol", "variant", "trades", "win%", "ret%", "maxCL", "PF", "long%"))
    for label, vname, s in ranked[:10]:
        print(hdr % (label, vname, s["trades"], "%.1f" % s["win%"],
                     "%.1f" % s["port_ret%"], s["maxConsecLoss"],
                     "%.2f" % s["PF"], "%.0f" % s["long%"]))
    if ranked:
        print("\nWORST:")
        for label, vname, s in ranked[-3:]:
            print(hdr % (label, vname, s["trades"], "%.1f" % s["win%"],
                         "%.1f" % s["port_ret%"], s["maxConsecLoss"],
                         "%.2f" % s["PF"], "%.0f" % s["long%"]))
    return 0


def main_oos(tf):
    """تقسيم زمني: بناء قبل 2026-01-01 · اختبار بعدها (نفس السلسلة للإحماء)."""
    from datetime import datetime, timezone
    cutoff = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()

    interval = "1h" if tf == "h1" else "1d"
    range_ = "2y" if tf == "h1" else "10y"
    print("=" * 110)
    print("OOS SPLIT | tf=%s | cutoff 2026-01-01 | IS=in-sample (build) | OOS=out-of-sample (test)"
          % tf)
    print("=" * 110)
    data = fetch_data(interval, range_)

    hdr = "%-8s %-14s | %5s %5s %6s %6s | %5s %5s %6s %6s"
    print()
    print(hdr % ("symbol", "variant",
                 "IS_n", "IS_PF", "IS_ret", "IS_CL",
                 "OO_n", "OO_PF", "OO_ret", "OO_CL"))
    print("-" * 110)
    for label, bars in data.items():
        for vname, widen, slope in VARIANTS:
            ris = run_symbol(bars, label, widen=widen, slope_filter=slope,
                             t_to=cutoff)
            roo = run_symbol(bars, label, widen=widen, slope_filter=slope,
                             t_from=cutoff)
            si, so = summarize({label: ris}), summarize({label: roo})
            def pf(s):
                return "%.2f" % s["PF"] if s["trades"] else "-"
            def ret(s):
                return "%.1f" % s["port_ret%"] if s["trades"] else "-"
            def cl(s):
                return str(s["maxConsecLoss"]) if s["trades"] else "-"
            def n(s):
                return str(s["trades"])
            print(hdr % (label, vname, n(si), pf(si), ret(si), cl(si),
                         n(so), pf(so), ret(so), cl(so)))
    print("\nIS = first ~all but 2026 (build), OOS = 2026 only (unseen when selecting).")
    print("Selection bias warning: variants were chosen on the FULL period already.")
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "per":
        return main_per(sys.argv[2] if len(sys.argv) > 2 else "d1")
    if len(sys.argv) > 1 and sys.argv[1] == "oos":
        return main_oos(sys.argv[2] if len(sys.argv) > 2 else "h1")
    tf = sys.argv[1] if len(sys.argv) > 1 else "d1"
    if tf not in ("d1", "h1"):
        print("usage: backtest_macd_ma200.py [d1|h1]")
        return 2
    interval = "1h" if tf == "h1" else "1d"
    range_ = "2y" if tf == "h1" else "10y"   # ياهو: البيانات الساعية بحدّ ~730 يوماً

    print("=" * 100)
    print("MACD(12,26,9) + EMA200 | tf=%s | risk 2%%/trade | RR 1:%s | swing-%s stop | Yahoo %s %s"
          % (tf, RR, SWING_N, interval, range_))
    print("=" * 100)

    data, missing = {}, []
    for label in SYMS:
        ysym = be.SYMBOLS.get(label, label)
        bars = be.fetch(ysym, range_=range_, interval=interval)
        if len(bars) < 260:
            missing.append((label, len(bars)))
            continue
        data[label] = bars
        print("data %-8s bars=%4d  %s" % (label, len(bars),
              time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])) + ".." +
              time.strftime("%Y-%m-%d", time.gmtime(bars[-1]["t"]))))
        time.sleep(0.6)
    if missing:
        print("!! MISSING/SHORT DATA:", missing)

    variants = [
        ("base", False, False),
        ("+ATRx2 stop", True, False),
        ("+slope EMA200", False, True),
        ("+both", True, True),
    ]
    rows = []
    for name, widen, slope in variants:
        res = {}
        for label, bars in data.items():
            res[label] = run_symbol(bars, label, widen=widen, slope_filter=slope)
        rows.append((name, summarize(res), res))

    hdr = "%-14s %6s %6s %9s %8s %8s %8s %7s %6s %6s"
    print()
    print(hdr % ("variant", "trades", "win%", "portRet%", "best%", "worst%",
                 "maxDD%", "maxCL", "PF", "long%"))
    print("-" * 100)
    for name, s, _ in rows:
        if s["trades"] == 0:
            print("%-14s no trades" % name)
            continue
        print(hdr % (name, s["trades"], "%.1f" % s["win%"], "%.1f" % s["port_ret%"],
                     "%.1f" % s["best%"], "%.1f" % s["worst%"], "%.1f" % s["maxDD%"],
                     s["maxConsecLoss"], "%.2f" % s["PF"], "%.0f" % s["long%"]))

    print("\nreference (video, 100 trades, one instrument): win 59%, +95% in 3y8m, max consec loss 5")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
