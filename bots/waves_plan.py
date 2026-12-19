# -*- coding: utf-8 -*-
"""إسقاط الموجات بحسابات موثّقة: لكل نقطة متوقعة سعر رئيسي ونطاق ووقت/يوم والسبب والمصدر،
ومعها مستويات حقيقية من السوق (أمس، الأسبوع الماضي، الشهر الماضي). وخطة أسبوعية تُقارن بالفعلي نهاية الأسبوع.

النسب كلها إرشادات (مو قواعد) من المصادر في SOURCES. القواعد الصارمة (لا يُلغى النموذج إلا بكسرها) في waves.py.
الدقة الفعلية تُقاس تاريخياً بـ backtests/waves_projection_backtest.py وتظهر في الرسائل (stats/waves_projection_backtest.json).
"""
import csv
import json
import os
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
STATS_DIR = os.getenv("STATS_DIR", "stats")

SOURCES = {
    1: "Frost & Prechter, Elliott Wave Principle (إرشادات النسب والزمن)",
    2: "eSignal manual ch.10 Wave Ratios and Measurements: esignal.com/publicdocs/eSignal_Manual_ch10.pdf",
    3: "MetaTrader 5 Help, Elliott Wave Theory: metatrader5.com/en/terminal/help/objects/elliott/elliott_theory",
    4: "BabyPips, The 3 cardinal rules and some guidelines: babypips.com/learn/forex/the-3-cardinal-rules-and-some-guidelines",
    5: "LuxAlgo Library, Fib Wave Relationships: luxalgo.com/library/concept/fib-wave-relationships",
    7: "باكتست البوت على بيانات حقيقية: stats/waves_projection_backtest.md",
    6: "TradingView, A Comprehensive Guide to Elliott Wave Rules and Guidelines (الزمن): tradingview.com/chart/BTCUSD/xepjxoEQ",
}
TIME_BASIS = {
    ("main", "3"): "الزمن = 1.618× زمن الموجة 1 (من 1 إلى 2.618) [1,6]",
    ("main", "4"): "الزمن = 1-2.7× زمن الموجة 2 [6]",
    ("main", "5"): "الزمن ≈ زمن الموجة 1 (0.618-1.618) [1,6]",
    ("main", "C"): "الزمن = زمن A (0.618-1.618) [1]",
    ("abc", "A"): "الزمن بالمساواة مع زمن الموجة 5 (تقدير) [1]",
    ("abc", "B"): "الزمن بالمساواة مع زمن A (تقدير) [1]",
    ("abc", "C"): "الزمن بالمساواة مع زمن A (تقدير) [1]",
}
AR_DAY = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
HOLIDAYS = {date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
            date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25),
            date(2027, 12, 24)}
FR_FRAME = {5: "5د", 15: "ربع ساعة", 60: "ساعة", "D": "يومي"}
BASIS = {"v": None}
EN_FRAME = {5: "5m", 15: "15m", 60: "1H", "D": "Daily"}


# ───────────────────────── التقويم ─────────────────────────
def _trading(d):
    return d.weekday() < 5 and d not in HOLIDAYS


def _next_day(d):
    d += timedelta(days=1)
    while not _trading(d):
        d += timedelta(days=1)
    return d


def _open(d):
    return datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY)


def future_time(last_t, k, frame, symbol):
    """وقت بداية الشمعة رقم k بعد آخر شمعة. يتجاوز العطل والويكند وإغلاق السوق."""
    naive = last_t.tzinfo is None
    t = last_t.replace(tzinfo=NY) if naive else last_t
    for _ in range(max(k, 0)):
        if frame == "D":
            t = _open(_next_day(t.date()))
        elif symbol == "ES":
            t2 = t + timedelta(minutes=frame)
            if t2.hour == 17:
                t2 = t2.replace(hour=18, minute=0)
            if t2.weekday() == 4 and t2.hour >= 17 or t2.weekday() == 5 or (t2.weekday() == 6 and t2.hour < 18):
                t2 = (t2 + timedelta(days=(6 - t2.weekday()) % 7)).replace(hour=18, minute=0)
            t = t2
        else:
            t2 = t + timedelta(minutes=frame)
            end = datetime(t.year, t.month, t.day, 16, 0, tzinfo=NY)
            t = t2 if t2 < end else _open(_next_day(t.date()))
    return t.replace(tzinfo=None) if naive else t


def bar_time(series, idx, frame, symbol):
    """وقت الشمعة رقم idx، موجودة أو مستقبلية. ثاني قيمة: True إذا الوقت مضى."""
    n = len(series)
    if idx <= n - 1:
        return series[max(idx, 0)].t, True
    return future_time(series[-1].t, idx - (n - 1), frame, symbol), False


EN_DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
EN_LEVEL = {"أعلى أمس": "prev-day high", "أدنى أمس": "prev-day low", "إغلاق أمس": "prev-day close",
            "أعلى الأسبوع الماضي": "prev-week high", "أدنى الأسبوع الماضي": "prev-week low",
            "أعلى الشهر الماضي": "prev-month high", "أدنى الشهر الماضي": "prev-month low"}


def fmt_time(t, frame, en=False):
    t = t.replace(tzinfo=NY) if t.tzinfo is None else t.astimezone(NY)
    d = f"{(EN_DAY if en else AR_DAY)[t.weekday()]} {t.month}/{t.day}"
    return d if frame == "D" else f"{d} {t.strftime('%H:%M')}"


# ───────────────────────── مستويات حقيقية ─────────────────────────
def real_levels(series):
    """أعلى وأدنى وإغلاق أمس، والأسبوع الماضي، والشهر الماضي من نفس الشموع."""
    if not series:
        return []
    days = {}
    for c in series:
        d = c.t.date()
        a = days.setdefault(d, [c.h, c.l, c.c])
        a[0], a[1], a[2] = max(a[0], c.h), min(a[1], c.l), c.c
    ds = sorted(days)
    out = []
    if len(ds) >= 2:
        h, l, cl = days[ds[-2]]
        out += [("أعلى أمس", h), ("أدنى أمس", l), ("إغلاق أمس", cl)]

    def group(keyf, hn, ln):
        g = {}
        for d in ds:
            a = g.setdefault(keyf(d), [days[d][0], days[d][1]])
            a[0], a[1] = max(a[0], days[d][0]), min(a[1], days[d][1])
        ks = sorted(g)
        if len(ks) >= 2:
            return [(hn, g[ks[-2]][0]), (ln, g[ks[-2]][1])]
        return []

    out += group(lambda d: d.isocalendar()[:2], "أعلى الأسبوع الماضي", "أدنى الأسبوع الماضي")
    out += group(lambda d: (d.year, d.month), "أعلى الشهر الماضي", "أدنى الشهر الماضي")
    return out


def near_levels(levels, lo, hi, tol):
    return [(n, p) for n, p in levels if lo - tol <= p <= hi + tol]


# ───────────────────────── المعايرة من الباكتست ─────────────────────────
_CAL = {"data": None, "mtime": None}


def set_cal(ratios):
    """للباكتست: يفرض نسب معايرة معينة (أو None لإلغائها)."""
    _CAL["data"], _CAL["mtime"] = ratios, "forced"


def cal(kind):
    """النسب التاريخية لنهاية الموجة التالية: dict(n, r=[ربع، وسيط، ثلاثة أرباع], t=[...]) أو None."""
    if _CAL["mtime"] == "forced":
        return (_CAL["data"] or {}).get(kind)
    path = os.path.join(STATS_DIR, "waves_projection_backtest.json")
    try:
        m = os.path.getmtime(path)
        if _CAL["mtime"] != m:
            with open(path, encoding="utf-8") as fh:
                _CAL["data"], _CAL["mtime"] = json.load(fh).get("ratios"), m
    except (OSError, ValueError):
        _CAL["data"], _CAL["mtime"] = None, None
    row = (_CAL["data"] or {}).get(kind)
    return row if row and row.get("n", 0) >= 40 else None


def _ratios(kind, book_r, book_t):
    """يرجع (نسب السعر [أدنى، رئيسي، أعلى]، نسب الوقت، نص السبب) من التاريخ إذا موجود وإلا من الكتب."""
    c = cal(kind)
    if not c:
        return None
    r, t = c["r"], c["t"]
    why = (f"التاريخ ({c['n']} حالة): الوسيط {r[1]:.2f}× (ربعي 25-75%: {r[0]:.2f}-{r[2]:.2f}) "
           f"| المرجع النظري {book_r}")
    return r, t, why


# ───────────────────────── الإسقاط ─────────────────────────
def _pt(name, x, lo, hi, basis, src, i0, dur, dlo, dhi, group="main"):
    """نقطة متوقعة. x/lo/hi بالإشارة الموحدة (الصعود موجب). الوقت بعدد الشموع من i0."""
    return dict(name=name, x=x, lo=min(lo, hi), hi=max(lo, hi), basis=basis, src=src, group=group,
                i=i0 + max(1, round(dur)), ilo=i0 + max(1, round(dlo)), ihi=i0 + max(1, round(dhi)))


def _abc(x0, x4, x5, i5, d5):
    """تصحيح بعد الدفعة: A قرب نطاق الموجة 4 وبعمق 38-62% من الدفعة، B نصف A، C يساوي A."""
    whole = x5 - x0
    a = x4
    out = [_pt("A", a, x5 - 0.618 * whole, x5 - 0.382 * whole, "نهاية الموجة 4 / تراجع 38-62% من الدفعة", "1",
               i5, d5, 0.618 * d5, 1.618 * d5, "abc")]
    la = x5 - a
    b = a + 0.5 * la
    out.append(_pt("B", b, a + 0.382 * la, a + 0.786 * la, "50% من A (38-79%)", "3", out[0]["i"],
                   max(d5, 1), 0.5 * d5, 1.618 * d5, "abc"))
    c = b - la
    out.append(_pt("C", c, b - 1.618 * la, b - 0.618 * la, "تساوي A (0.618-1.618 من A)", "1,3", out[1]["i"],
                   max(d5, 1), 0.618 * d5, 1.618 * d5, "abc"))
    return out


def project(item):
    """يرجع (المعلومة المعروفة، النقاط المتوقعة). الأسعار الحقيقية (مو الموحدة)."""
    kind, piv = item["kind"], item["piv"]
    s = -item["side"] if kind == "C" else item["side"]
    x = [s * q.p for q in piv]
    ii = [q.i for q in piv]
    names = {"W3": "012", "W5": "01234", "C": ["0", "1", "2", "3", "4", "5", "A", "B"]}[kind]
    known = [(q.i, q.p, str(n)) for q, n in zip(piv, names)]
    pts = []
    if kind == "W3":
        w1, d1, d2 = x[1] - x[0], max(ii[1] - ii[0], 1), max(ii[2] - ii[1], 1)
        p3 = x[2] + 1.618 * w1
        emp = _ratios("W3", "1.618× الموجة 1 [1,2,3]", None)
        if emp:
            (rl, rm, rh), (tl, tm, th), why = emp
            p3 = x[2] + rm * w1
            pts.append(_pt("3", p3, x[2] + rl * w1, x[2] + rh * w1, why, "7", ii[2], tm * d1, tl * d1, th * d1))
        else:
            pts.append(_pt("3", p3, x[2] + 1.618 * w1, x[2] + 2.618 * w1, "1.618 من الموجة 1 (حتى 2.618)", "1,2,3",
                           ii[2], 1.618 * d1, d1, 2.618 * d1))
        w3 = p3 - x[2]
        p4 = max(p3 - 0.382 * w3, x[1])
        pts.append(_pt("4", p4, max(p3 - 0.5 * w3, x[1]), p3 - 0.236 * w3,
                       "تراجع 38.2% من الموجة 3 (23.6-50%) ولا تدخل منطقة الموجة 1", "1,3,4",
                       pts[0]["i"], 1.0 * d2, 1.0 * d2, 2.7 * d2))
        p5 = p4 + 0.618 * (p3 - x[0])
        pts.append(_pt("5", p5, p4 + 0.382 * (p3 - x[0]), p4 + max(0.618 * (p3 - x[0]), w1),
                       "61.8% من (بداية 1 إلى نهاية 3)، أو تساوي الموجة 1", "1,2,5",
                       pts[1]["i"], d1, 0.618 * d1, 1.618 * d1))
        pts += _abc(x[0], p4, p5, pts[2]["i"], max(pts[2]["i"] - pts[1]["i"], 1))
    elif kind == "W5":
        w1, d1 = x[1] - x[0], max(ii[1] - ii[0], 1)
        p5 = x[4] + 0.618 * (x[3] - x[0])
        emp = _ratios("W5", "0.618× (0→3) [1,2,5]", None)
        if emp:
            (rl, rm, rh), (tl, tm, th), why = emp
            net = x[3] - x[0]
            p5 = x[4] + rm * net
            pts.append(_pt("5", p5, x[4] + rl * net, x[4] + rh * net, why, "7", ii[4], tm * d1, tl * d1, th * d1))
        else:
            pts.append(_pt("5", p5, x[4] + 0.382 * (x[3] - x[0]), x[4] + max(0.618 * (x[3] - x[0]), w1),
                           "61.8% من (بداية 1 إلى نهاية 3)، أو تساوي الموجة 1", "1,2,5",
                           ii[4], d1, 0.618 * d1, 1.618 * d1))
        pts += _abc(x[0], x[4], p5, pts[0]["i"], max(pts[0]["i"] - ii[4], 1))
    else:
        a = x[5] - x[6]
        dA = max(ii[6] - ii[5], 1)
        c = x[7] - 1.618 * a
        emp = _ratios("C", "1.618× A [3,5]", None)
        if emp:
            (rl, rm, rh), (tl, tm, th), why = emp
            c = x[7] - rm * a
            pts.append(_pt("C", c, x[7] - rl * a, x[7] - rh * a, why, "7", ii[7], tm * dA, tl * dA, th * dA))
        else:
            pts.append(_pt("C", c, x[7] - 1.618 * a, x[7] - 1.0 * a, "1.618 من A (1.0-1.618) من نهاية B", "3,5",
                           ii[7], dA, 0.618 * dA, 1.618 * dA))
    for p in pts:
        p["price"] = s * p["x"]
        p["plo"], p["phi"] = min(s * p["lo"], s * p["hi"]), max(s * p["lo"], s * p["hi"])
    return known, pts


def enrich(item, symbol, now=None):
    """يضيف لكل نقطة: الأوقات الحقيقية والمستويات القريبة. item فيه series و frame."""
    series, frame = item["series"], item["frame"]
    known, pts = project(item)
    n = len(series)
    if pts and pts[0]["i"] <= n - 1:
        # الوقت المتوقع للنقطة الأولى مضى والسعر ما وصلها: نحسب من الحين بدل ما نرسمها في الماضي
        p0 = pts[0]
        span = max(p0["ihi"] - p0["ilo"], 2)
        lo_i = max(p0["ilo"], n)
        hi_i = max(p0["ihi"], lo_i + max(2, span // 2))
        new_i = (lo_i + hi_i) // 2
        delta = new_i - p0["i"]
        for q in pts:
            q["i"] += delta
            q["ilo"] += delta
            q["ihi"] += delta
        p0["ilo"], p0["ihi"], p0["late"] = lo_i, hi_i, True
    if pts and pts[0]["ilo"] < n <= pts[0]["i"]:
        pts[0]["ilo"] = n                       # بداية نطاق الوقت ما تكون قبل الحين
    levels = real_levels(series)
    atr = sum(c.h - c.l for c in series[-14:]) / max(len(series[-14:]), 1)
    for p in pts:
        p["t"], p["past"] = bar_time(series, p["i"], frame, symbol)
        p["t_lo"], _ = bar_time(series, p["ilo"], frame, symbol)
        p["t_hi"], _ = bar_time(series, p["ihi"], frame, symbol)
        p["levels"] = near_levels(levels, p["plo"], p["phi"], 0.25 * atr)
    return known, pts


# ───────────────────────── النصوص ─────────────────────────
def _hist():
    try:
        with open(os.path.join(STATS_DIR, "waves_projection_backtest.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _calib(item):
    """سطر الدقة التاريخية: يقول بصراحة كم النطاق يصيب خارج العينة مقابل نطاق الكتب والعشوائي."""
    h = _hist()
    row = (h.get("hold") or {}).get(item["kind"])
    if row and row.get("n", 0) >= 20:
        return (f"\n📊 تاريخياً (اختبار خارج العينة، {row['n']} حالة): نهاية الموجة وقعت داخل النطاق {row['emp']:.0f}% "
                f"(نطاق الكتب {row['book']:.0f}%، نطاق عشوائي {row['rand']:.0f}%)")
    row = h.get(f"{item['kind']}|{item['frame']}")
    if row and row.get("n", 0) >= 20:
        return (f"\n📊 تاريخياً ({row['n']} حالة): نطاق الكتب أصاب {row['band']:.0f}% "
                f"مقابل {row['rand']:.0f}% لنطاق عشوائي")
    return ""


def _range_hist():
    w = _hist().get("weekly_range")
    if not w:
        return ""
    return (f"\n📊 تاريخياً ({w['n']} أسبوع): الإغلاق داخل النطاق {w['tube']:.0f}%، "
            f"وإذا انكسر أحد المستويين وصل هدفه {w['target']:.0f}%")


def _weekly_hist():
    w = _hist().get("weekly")
    if not w:
        return ""
    return (f"\n📊 تاريخياً ({w['n']} أسبوع): اتجاه الخطة صح {w['direction']:.0f}% (عملة 50%)، "
            f"والإغلاق داخل النطاق {w['tube']:.0f}%")


def lines(item, symbol):
    """التفاصيل: كل نقطة بسعرها ونطاقها ووقتها وسببها ومستويات السوق القريبة."""
    known, pts = enrich(item, symbol)
    frame = item["frame"]
    out = []
    for p in pts:
        when = "الوقت مضى" if p["past"] else fmt_time(p["t"], frame)
        if p.get("late"):
            when += " (تأخرت عن وقتها المتوقع، فالحساب من الحين)"
        span = "" if p["past"] else f" (من {fmt_time(p['t_lo'], frame)} إلى {fmt_time(p['t_hi'], frame)})"
        lv = " | عند " + "، ".join(f"{n} {v:,.1f}" for n, v in p["levels"]) if p["levels"] else ""
        tag = "تصحيح " if p["group"] == "abc" else ""
        out.append(f"• {tag}{p['name']}: {p['price']:,.1f} (نطاق {p['plo']:,.1f}–{p['phi']:,.1f}) — {when}{span}\n"
                   f"  السعر: {p['basis']} [{p['src']}]\n  {'الزمن من التاريخ (نفس الإحصاء)' if p['src'] == '7' else TIME_BASIS.get((p['group'], p['name']), '')}{lv}")
    return out, known, pts


def details(item, symbol):
    L, _, pts = lines(item, symbol)
    note = ("\nملاحظة: النقطة الأولى فقط معايرة من التاريخ، وما بعدها مرجع نظري ما انقاس."
            if pts and pts[0]["src"] == "7" else "")
    base = "الإبطال: إغلاق " + ("تحت" if item["side"] > 0 else "فوق") + f" {item['stop']:,.1f}"
    sp = (f"الأسعار بمعيار SPX (محسوبة من ES بعد طرح الأساس {BASIS['v']:+.1f})\n"
          if symbol == "ES" and BASIS["v"] is not None else "")
    return ("📐 تفاصيل الحساب (تقديرات، مو أكيدة):\n" + sp + "\n".join(L) + "\n" + base + note +
            _calib(item) + "\nالمصادر: [1] Frost & Prechter  [2] eSignal manual ch.10  [3] MetaTrader5 Elliott  "
                           "[4] BabyPips  [5] LuxAlgo  [6] TradingView guide  [7] باكتست البوت. الأوقات بتوقيت نيويورك.")


# ───────────────────────── الرسم ─────────────────────────
def draw(item, symbol, title_extra="", overlay=None):
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    bars, frame = item["series"], item["frame"]
    known, pts = enrich(item, symbol)
    n = len(bars)
    lo = max(0, known[0][0] - 12)
    right = max([n - 1] + [p["ihi"] for p in pts]) - lo + 3
    fig, ax = plt.subplots(figsize=(10.5, 6))
    ax.axhspan(min(item["level"], item["target"]), max(item["level"], item["target"]), color="#0a8f55", alpha=0.05)
    ax.axhspan(min(item["level"], item["stop"]), max(item["level"], item["stop"]), color="#c62828", alpha=0.05)
    for i in range(lo, n):
        c = bars[i]
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i - lo, c.l, c.h, color=col, lw=1.0, zorder=2)
        ax.add_patch(Rectangle((i - lo - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6),
                               facecolor=col, edgecolor=col, lw=0.6, zorder=3))
    ax.plot([i - lo for i, _, _ in known], [p for _, p, _ in known], color="#1565c0", lw=2.2, marker="o", ms=6, zorder=6)
    prev = None
    for i, p, name in known:
        ax.annotate(name, (i - lo, p), xytext=(0, 10 if prev is None or p >= prev else -17),
                    textcoords="offset points", ha="center", fontsize=12, fontweight="bold", color="#1565c0", zorder=7)
        prev = p
    cur = (known[-1][0] - lo, known[-1][1])
    for group, col in (("main", "#6a1b9a"), ("abc", "#8d8d8d")):
        gp = [p for p in pts if p["group"] == group]
        if not gp:
            continue
        ax.plot([cur[0]] + [p["i"] - lo for p in gp], [cur[1]] + [p["price"] for p in gp], color=col, lw=1.8,
                ls="--", marker="o", ms=6, mfc="white", zorder=5)
        pv = cur[1]
        for p in gp:
            ax.add_patch(Rectangle((p["ilo"] - lo, p["plo"]), max(p["ihi"] - p["ilo"], 0.6), p["phi"] - p["plo"],
                                   facecolor=col, alpha=0.13, edgecolor=col, lw=0.6, zorder=1))
            when = "" if p["past"] else "\n" + fmt_time(p["t"], frame, True)
            ax.annotate(f"{p['name']}?  {p['price']:,.0f}{when}", (p["i"] - lo, p["price"]),
                        xytext=(0, 10 if p["price"] >= pv else -30), textcoords="offset points", ha="center",
                        fontsize=8.5, fontweight="bold", color=col)
            pv = p["price"]
        cur = (gp[-1]["i"] - lo, gp[-1]["price"])
    for val, col, name in ((item["level"], "#e6a100", "break"), (item["stop"], "#c62828", "stop"),
                           (item["target"], "#0a8f55", "target")):
        ax.axhline(val, color=col, lw=1, ls=":", zorder=1)
        ax.text(-0.8, val, f"{name} {val:,.1f} ", color=col, fontsize=8.5, va="center", ha="right",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec=col, lw=0.6), clip_on=False)
    shown = None
    for name, v in sorted({nm: pv for p in pts for nm, pv in p["levels"]}.items(), key=lambda kv: kv[1]):
        ax.axhline(v, color="#555555", lw=0.6, ls="-.", alpha=0.6, zorder=1)
        if shown is None or abs(v - shown) > 0.004 * v:      # ما نكتب أسماء فوق بعض
            ax.text(right, v, f" {EN_LEVEL.get(name, name)}", fontsize=7, color="#555555", va="center", ha="right")
            shown = v
    if "entry" in item and "t" in item:
        for i in range(lo, n):
            if bars[i].t == item["t"]:
                ax.scatter([i - lo], [item["entry"]], marker="^" if item["side"] > 0 else "v", s=130, color="k", zorder=8)
                break
    if overlay:
        overlay(ax, lo, n)
    ticks, labels, last_day = [], [], None
    step = max(1, (n - lo) // 7)
    for t in range(0, n - lo, step):
        b = bars[lo + t].t
        ticks.append(t)
        labels.append(b.strftime("%m/%d") if frame == "D" else
                      (b.strftime("%m/%d\n%H:%M") if b.date() != last_day else b.strftime("%H:%M")))
        last_day = b.date()
    ax.set_xticks(ticks)
    ax.set_xticklabels(labels, fontsize=8)
    ax.axvline(n - 1 - lo + 0.5, color="#999999", lw=0.8)
    ax.set_xlim(-1, right)
    y0, y1 = ax.get_ylim()
    ax.set_ylim(y0 - 0.04 * (y1 - y0), y1 + 0.10 * (y1 - y0))
    shown = f"SPX (from ES, basis {BASIS['v']:+.1f})" if symbol == "ES" and BASIS["v"] is not None else symbol
    ax.set_title(f"{shown} {EN_FRAME[frame]} - Elliott {item['kind']}   solid = done, dashed = projected, "
                 f"boxes = price/time range {title_extra}", fontsize=9.5)
    ax.grid(alpha=0.18)
    ax.yaxis.tick_right()
    fig.subplots_adjust(left=0.16)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# ═════════════════════════ الخطة الأسبوعية ═════════════════════════
WEEKLY_FIELDS = ["week", "kind", "side", "ref_price", "expected_end", "actual_close", "exp_move", "act_move",
                 "direction_ok", "tube_ok", "invalidated", "verdict", "points_reached"]
_LASTW = {"t": 0.0}
DAILY_SYMBOL = "%5EGSPC"


def monday_of(now):
    """الويكند (وجمعة بعد الإغلاق) تتبع للأسبوع الجاي."""
    d = now.date()
    this_monday = d - timedelta(days=d.weekday())
    if d.weekday() >= 5 or (d.weekday() == 4 and now.hour >= 16):
        return this_monday + timedelta(days=7)
    return this_monday


def _p(name):
    return os.path.join(STATS_DIR, name)


def _load():
    try:
        with open(_p("waves_weekly.json"), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    d.setdefault("plans", {})
    return d


def _save(d):
    os.makedirs(STATS_DIR, exist_ok=True)
    keep = sorted(d["plans"])[-12:]
    d["plans"] = {k: d["plans"][k] for k in keep}
    with open(_p("waves_weekly.json"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False)


def item_from_bars(bars):
    """أوضح عد موجي على شموع يومية مكتملة، أو None."""
    import waves
    if len(bars) < 80:
        return None
    atr = waves.atr_series(bars)
    piv = waves.zigzag(bars, atr)
    best = None
    order = {"C": 3, "W5": 2, "W3": 1}
    for cand in waves.candidates(piv[max(len(piv) - 8, 0):]):
        if cand["last"] is not piv[-1] or waves.broken(bars[cand["last"].i + 1:], cand["side"], cand["base"]):
            continue
        key = (cand["q"], order[cand["kind"]])
        if best is None or key > best[0]:
            best = (key, cand)
    if not best:
        return None
    cand = best[1]
    return dict(cand, series=bars, frame="D", stop=cand["base"] - cand["side"] * 0.25 * atr[-1])


def daily_bars(api, now):
    cs = api._fetch(DAILY_SYMBOL, "1d", "2y")
    bars = [SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c) for c in cs]
    if bars and bars[-1].t.date() == now.date() and now.weekday() < 5 and now.hour < 16:
        bars = bars[:-1]                      # شمعة اليوم ما أغلقت
    return bars


def daily_item(api, now):
    """أوضح عد موجي على اليومي من Yahoo. يرجع (العنصر، السعر المرجعي)."""
    bars = daily_bars(api, now)
    if not bars:
        return None, None
    return item_from_bars(bars), bars[-1].c


def _ema(vals, n):
    k, e = 2 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def day_plan(bars, monday, ref, sigma):
    """خطة كل يوم: الافتتاح (إغلاق أمس المتوقع)، المدى المعتاد لنفس اليوم من الأسبوع (وسيط آخر سنة)،
    وميل خفيف من الاتجاه (متوسط 20/50 + حركة 5 أيام). بدون ميل واضح يكون الإغلاق قريب من الافتتاح."""
    rec = bars[-260:]
    closes = [b.c for b in rec]
    e20, e50 = _ema(closes, 20), _ema(closes, 50)
    sg = lambda x: 1 if x > 0 else -1 if x < 0 else 0
    score = sg(ref - e20) + sg(e20 - e50) + sg(ref - closes[-6])
    side = sg(score) if score else sg(ref - closes[-11])      # دائماً فيه ميل، بحجم يتبع قوة الاتفاق
    force = max(abs(score), 1) / 3
    out, op = [], ref
    for i in range(5):
        rs = sorted(b.h - b.l for b in rec if b.t.weekday() == i)
        rng = rs[len(rs) // 2] if rs else sigma / 2.2
        cl = op + side * 0.3 * force * rng
        extra = max(rng - abs(cl - op), 0) / 2
        out.append(dict(day=i, date=(monday + timedelta(days=i)).isoformat(), open=op, close=cl,
                        high=max(op, cl) + extra, low=min(op, cl) - extra, rng=rng, side=side))
        op = cl
    return out


def range_plan(bars, monday, E, now_iso=""):
    """سيناريو الأسبوع بدون عد موجي: نطاق ±1σ (σ = انحراف حركة 5 أيام آخر سنة)، وكسر أعلى/أدنى آخر 5 أيام مع هدف كل جهة."""
    if len(bars) < 60:
        return None
    ref = bars[-1].c
    closes = [b.c for b in bars[-260:]]
    ch = [closes[i] - closes[i - 5] for i in range(5, len(closes))]
    mean = sum(ch) / len(ch)
    sigma = (sum((x - mean) ** 2 for x in ch) / len(ch)) ** 0.5
    wk = bars[-5:]
    cap = 0.6 * sigma                       # المستوى ما يبعد عن المرجع أكثر من 0.6σ، وإلا السيناريو ما يمثل الأسبوع
    up_t, up_src = max(b.h for b in wk), "أعلى آخر 5 أيام"
    dn_t, dn_src = min(b.l for b in wk), "أدنى آخر 5 أيام"
    if up_t > ref + cap:
        up_t, up_src = ref + cap, "مرجع + 0.6σ"
    if dn_t < ref - cap:
        dn_t, dn_src = ref - cap, "مرجع − 0.6σ"
    lv = [p for _, p in real_levels(bars)]
    above = [p for p in lv if p > up_t]
    below = [p for p in lv if p < dn_t]
    up_target = min(above) if above and min(above) <= up_t + 1.5 * sigma else up_t + 0.5 * sigma
    dn_target = max(below) if below and max(below) >= dn_t - 1.5 * sigma else dn_t - 0.5 * sigma
    days = day_plan(bars, monday, ref, sigma)
    return dict(week=monday.isoformat(), created=now_iso, status="ok", kind="R", side=0, ref_price=ref, E=E,
                ref_t=bars[-1].t.isoformat(), stop=0.0, sigma=sigma, up_trigger=up_t, up_target=up_target,
                dn_trigger=dn_t, dn_target=dn_target, up_src=up_src, dn_src=dn_src, days=days, anchors=[(0, ref), (E, ref)], end_price=ref,
                end_lo=ref - sigma, end_hi=ref + sigma, points=[], resolved=False)


def _interp(anchors, x):
    """anchors: [(x, v)] مرتبة. استيفاء خطي، وبعد آخر نقطة نثبت القيمة."""
    if x <= anchors[0][0]:
        return anchors[0][1]
    for (x0, v0), (x1, v1) in zip(anchors, anchors[1:]):
        if x <= x1:
            return v0 + (v1 - v0) * (x - x0) / max(x1 - x0, 1e-9)
    return anchors[-1][1]


def plan_from_item(item, ref, monday, E, now_iso=""):
    """خطة أسبوع من عنصر موجي. E = عدد أيام التداول من آخر إغلاق لنهاية الأسبوع."""
    known, pts = enrich(item, "SPX")
    n = len(item["series"])
    main = [p for p in pts if p["group"] == "main"]
    anc, alo, ahi = [(0, ref)], [(0, ref)], [(0, ref)]
    for p in main:
        o = p["i"] - (n - 1)
        if o > 0:
            anc.append((o, p["price"]))
            alo.append((o, p["plo"]))
            ahi.append((o, p["phi"]))
    if len(anc) == 1:                       # النقطة التالية وقتها مضى: نمشي لها خلال الأسبوع
        anc.append((E, main[0]["price"]))
        alo.append((E, main[0]["plo"]))
        ahi.append((E, main[0]["phi"]))
    lo_e, hi_e = _interp(alo, E), _interp(ahi, E)
    return dict(week=monday.isoformat(), created=now_iso, status="ok", kind=item["kind"], side=item["side"],
                ref_price=ref, E=E, ref_t=item["series"][-1].t.isoformat(), stop=item["stop"],
                anchors=anc, end_price=_interp(anc, E), end_lo=min(lo_e, hi_e), end_hi=max(lo_e, hi_e),
                points=[dict(name=p["name"], group=p["group"], price=p["price"], plo=p["plo"], phi=p["phi"],
                             t=p["t"].isoformat(), t_lo=p["t_lo"].isoformat(), t_hi=p["t_hi"].isoformat())
                        for p in pts], resolved=False)


def build_plan(api, now):
    """يرجع (الخطة، العنصر الموجي أو None، الشموع اليومية). لو ما فيه عد موجي نبني سيناريو النطاق."""
    bars = daily_bars(api, now)
    monday = monday_of(now)
    if len(bars) < 60:
        return dict(week=monday.isoformat(), created=now.isoformat(), status="none"), None, bars
    E, t = 0, bars[-1].t
    while t.date() < monday + timedelta(days=4):
        t = future_time(t, 1, "D", "SPX")
        E += 1
    E = max(E, 1)
    item = item_from_bars(bars)
    if item:
        return plan_from_item(item, bars[-1].c, monday, E, now.isoformat()), item, bars
    return range_plan(bars, monday, E, now.isoformat()), None, bars


def plan_text(plan):
    if plan["kind"] == "R":
        return (f"🗓️ سيناريو الأسبوع (بدون عد موجي واضح) — SPX\n"
                f"الإغلاق المرجعي {plan['ref_price']:,.1f}\n"
                f"النطاق المتوقع: {plan['end_lo']:,.1f} – {plan['end_hi']:,.1f} (±{plan['sigma']:,.0f} نقطة = انحراف حركة الأسبوع آخر سنة)\n"
                f"🟢 إغلاق فوق {plan['up_trigger']:,.1f} ({plan.get('up_src','أعلى آخر 5 أيام')}): الهدف {plan['up_target']:,.1f}\n"
                f"🔴 إغلاق تحت {plan['dn_trigger']:,.1f} ({plan.get('dn_src','أدنى آخر 5 أيام')}): الهدف {plan['dn_target']:,.1f}\n"
                f"بينهما: تذبذب داخل النطاق.\n"
                f"⚠️ هذا نطاق إحصائي مو توقع اتجاه، ونهاية الأسبوع تنقارن بالفعلي تلقائياً.{_range_hist()}")
    d = "صعود" if plan["end_price"] >= plan["ref_price"] else "هبوط"
    pct = (plan["end_price"] / plan["ref_price"] - 1) * 100
    first = next((p for p in plan["points"] if p["group"] == "main"), None)
    nxt = ""
    if first:
        t = datetime.fromisoformat(first["t"])
        nxt = f"\nالنقطة الجاية: {first['name']} عند {first['price']:,.1f} (نطاق {first['plo']:,.1f}–{first['phi']:,.1f}) " \
              f"تقريباً {fmt_time(t, 'D')}"
    return (f"🗓️ خطة الأسبوع (موجات إليوت على اليومي) — SPX\n"
            f"الإغلاق المرجعي {plan['ref_price']:,.1f}\n"
            f"المتوقع نهاية الأسبوع: {d} نحو {plan['end_price']:,.1f} ({pct:+.1f}%) | نطاق {plan['end_lo']:,.1f}–{plan['end_hi']:,.1f}"
            f"{nxt}\nالإبطال: إغلاق يومي {'تحت' if plan['side'] > 0 else 'فوق'} {plan['stop']:,.1f}\n"
            f"⚠️ مسار تقديري، ونهاية الأسبوع تنقارن بالفعلي تلقائياً.{_weekly_hist()}")


def _week_path(plan):
    """المسار المتوقع داخل الأسبوع فقط: النقاط قبل نهاية الأسبوع ثم نقطة النهاية المستوفاة."""
    anc = [tuple(a) for a in plan["anchors"]]
    out = [a for a in anc if a[0] < plan["E"]]
    out.append((plan["E"], _interp(anc, plan["E"])))
    return out


def _overlay_plan(plan):
    def f(ax, lo, n):
        x0 = n - 1 - lo
        path = _week_path(plan)
        ax.plot([x0 + a for a, _ in path], [v for _, v in path], color="#ef6c00", lw=3, alpha=0.9, zorder=9)
        ax.axvspan(x0, x0 + plan["E"], color="#ef6c00", alpha=0.07)
        ax.errorbar([x0 + plan["E"]], [plan["end_price"]], yerr=[[plan["end_price"] - plan["end_lo"]],
                                                                  [plan["end_hi"] - plan["end_price"]]],
                    color="#ef6c00", capsize=6, lw=2, zorder=9)
        ax.annotate("week end", (x0 + plan["E"], plan["end_price"]), xytext=(8, -3), textcoords="offset points",
                    fontsize=8, color="#ef6c00")
    return f


def draw_range(plan, bars):
    """سيناريو الأسبوع: شموع يومية + ثلاثة مسارات يوم بيوم (صعود، تذبذب، هبوط) داخل نطاق ±σ."""
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    seg = bars[-30:]
    n = len(seg)
    monday = date.fromisoformat(plan["week"])
    days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    x0 = n - 1                                    # آخر شمعة (المرجع)
    xs = [x0 + 1 + i for i in range(5)]           # الأيام الخمسة القادمة
    ref, lo, hi = plan["ref_price"], plan["end_lo"], plan["end_hi"]
    ut, ug, dt_, dg = plan["up_trigger"], plan["up_target"], plan["dn_trigger"], plan["dn_target"]
    fig, ax = plt.subplots(figsize=(10.5, 6))
    for i, c in enumerate(seg):
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i, c.l, c.h, color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6), facecolor=col, edgecolor=col))
    ax.add_patch(Rectangle((x0 + 0.5, lo), 5, hi - lo, facecolor="#ef6c00", alpha=0.10, edgecolor="#ef6c00", lw=1))
    ax.axhline(ref, color="#777", ls="--", lw=0.8)
    up = [ref, ref + (ut - ref) * 0.6, ut, (ut + ug) / 2, ug]
    dn = [ref, ref + (dt_ - ref) * 0.5, dt_, (dt_ + dg) / 2, dg]
    mid = [ref + (hi - ref) * 0.35, ref - (ref - lo) * 0.3, ref + (hi - ref) * 0.2, ref - (ref - lo) * 0.15, ref]
    ax.plot([x0] + xs, up + [ug], color="#0a8f55", lw=2.2, marker="o", ms=4)
    ax.plot([x0] + xs, dn + [dg], color="#c62828", lw=2.2, marker="o", ms=4)
    ax.plot([x0] + xs, [ref] + mid, color="#555", lw=1.6, ls="--", marker="o", ms=3)
    # أسماء المستويات بدون تداخل
    items = sorted([(ug, "target up", "#0a8f55"), (hi, "+1 sigma", "#ef6c00"), (ut, "break up", "#e6a100"),
                    (ref, "ref close", "#777"), (dt_, "break down", "#e6a100"), (lo, "-1 sigma", "#ef6c00"),
                    (dg, "target down", "#c62828")])
    gap = (max(c.h for c in seg) - min(c.l for c in seg)) * 0.035
    ys = [v for v, _, _ in items]
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    for (v, name, col), y in zip(items, ys):
        ax.text(x0 + 5.8, y, f"{name} {v:,.0f}", color=col, fontsize=8.5, va="center")
        ax.hlines(v, x0 + 0.5, x0 + 5.5, color=col, lw=0.8, ls=":")
    ax.set_xticks(list(range(0, n, max(1, n // 6))) + xs)
    ax.set_xticklabels([seg[i].t.strftime("%m/%d") for i in range(0, n, max(1, n // 6))] +
                       [days[i] for i in range(5)], fontsize=8)
    ax.set_xlim(-1, x0 + 10)
    ax.set_title(f"SPX weekly scenario {plan['week']}: green = up break, red = down break, "
                 f"dashed = chop inside range", fontsize=10)
    ax.grid(alpha=0.2)
    ax.yaxis.tick_right()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة"]


def days_text(plan):
    d = plan.get("days") or []
    if not d:
        return ""
    way = {1: "صاعد 🟢", -1: "هابط 🔴", 0: "عرضي ⚪"}
    L = ["📅 خطة الأسبوع يوم بيوم — SPX"]
    for x in d:
        L.append(f"{AR_DAYS[x['day']]} {x['date'][5:]}: {way[x['side']]} | يفتح {x['open']:,.1f} | "
                 f"الأعلى {x['high']:,.1f} والأدنى {x['low']:,.1f} | الإغلاق {x['close']:,.1f}")
    L.append("المدى اليومي = وسيط مدى نفس اليوم من الأسبوع آخر سنة. الميل من متوسط 20/50 وحركة 5 أيام، "
             "وحجمه يتبع قوة الاتفاق بين المؤشرات الثلاثة (حتى 30% من مدى اليوم) لأن الاتجاه ما ثبتت دقته. تنقارن بالفعلي كل يوم.")
    return "\n".join(L)


def draw_days(plan, bars):
    """رسم يوم بيوم: شمعة متوقعة لكل يوم (الافتتاح والإغلاق والمدى)، فواصل الأيام، وخط الإغلاقات."""
    import matplotlib
    matplotlib.use("Agg")
    import io
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    seg = bars[-12:]
    n = len(seg)
    days = plan["days"]
    en = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    fig, ax = plt.subplots(figsize=(10.5, 6))
    for i, c in enumerate(seg):
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i, c.l, c.h, color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6), facecolor=col, edgecolor=col))
    top = max(max(x["high"] for x in days), max(c.h for c in seg))
    bot = min(min(x["low"] for x in days), min(c.l for c in seg))
    pad = (top - bot) * 0.12
    xs = []
    for k, x in enumerate(days):
        cx = n + 1.5 + k * 2.6
        xs.append(cx)
        col = "#0a8f55" if x["close"] > x["open"] else "#c62828" if x["close"] < x["open"] else "#777"
        ax.axvline(cx - 1.3, color="#999", ls="--", lw=0.8)
        ax.add_patch(Rectangle((cx - 0.8, x["low"]), 1.6, x["high"] - x["low"], facecolor=col, alpha=0.08, edgecolor=col, lw=0.8, ls=":"))
        ax.vlines(cx, x["low"], x["high"], color=col, lw=1.3)
        ax.add_patch(Rectangle((cx - 0.3, min(x["open"], x["close"])), 0.6, max(abs(x["close"] - x["open"]), (top - bot) * 0.004),
                               facecolor="none", edgecolor=col, lw=2))
        ax.text(cx, top + pad * 0.55, f"{en[x['day']]} {x['date'][5:]}", ha="center", fontsize=8, fontweight="bold")
        ax.text(cx, x["high"] + pad * 0.12, f"H {x['high']:,.0f}", ha="center", fontsize=7.5, color=col)
        ax.text(cx, x["low"] - pad * 0.28, f"L {x['low']:,.0f}", ha="center", fontsize=7.5, color=col)
        ax.text(cx + 0.4, x["close"], f"C {x['close']:,.0f}", fontsize=8, color=col, va="bottom", fontweight="bold")
        if k == 0:
            ax.text(cx - 0.45, x["open"], f"O {x['open']:,.0f}", fontsize=7, color="#555", va="center", ha="right")
    ax.plot([n - 1] + xs, [plan["ref_price"]] + [x["close"] for x in days], color="#1565c0", lw=1.8, marker="o", ms=4)
    ax.axvline(n - 1 + 0.0, color="#999", ls="--", lw=0.8)
    ax.axhline(plan["ref_price"], color="#777", ls=":", lw=0.8)
    ax.set_xlim(-1, xs[-1] + 2.2)
    ax.set_ylim(bot - pad * 0.8, top + pad)
    ax.set_xticks(range(0, n, 2))
    ax.set_xticklabels([seg[i].t.strftime("%m/%d") for i in range(0, n, 2)], fontsize=8)
    ax.set_title(f"SPX day-by-day plan, week {plan['week']} (box = expected range, outlined body = open to close)", fontsize=10)
    ax.grid(alpha=0.2)
    ax.yaxis.tick_right()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def send_plan(send, plan, item, photo, bars=None):
    if plan["kind"] == "R":
        sent = photo(draw_range(plan, bars), plan_text(plan))
        if not sent:
            send(plan_text(plan))
        photo(draw_days(plan, bars), days_text(plan))
        return
    png = draw(item, "SPX", "| orange = this week", overlay=_overlay_plan(plan))
    sent = photo(png, plan_text(plan) + "\n" + _calib(item))
    if sent:
        send(details(item, "SPX"), None, sent)
    else:
        send(plan_text(plan))


# ───────── المقارنة نهاية الأسبوع ─────────
def _day_closes(bars):
    out = {}
    for b in bars:
        out[b.t.date()] = b
    return out


def resolve(plan, bars5):
    """يقارن المسار المتوقع بالفعلي. bars5: شموع 5 دقايق SPX. يرجع dict النتيجة أو None إذا الأسبوع ما اكتمل."""
    monday = date.fromisoformat(plan["week"])
    friday = monday + timedelta(days=4)
    week = [b for b in bars5 if monday <= b.t.date() <= friday]
    if not week:
        return None
    ref, exp = plan["ref_price"], plan["end_price"]
    close = week[-1].c
    hi_w, lo_w = max(b.h for b in week), min(b.l for b in week)
    if plan["kind"] == "R":
        up = hi_w >= plan["up_trigger"]
        dn = lo_w <= plan["dn_trigger"]
        up_ok = up and hi_w >= plan["up_target"]
        dn_ok = dn and lo_w <= plan["dn_target"]
        tube = plan["end_lo"] <= close <= plan["end_hi"]
        worked = int(up_ok or dn_ok)
        verdict = "✅ النطاق صح" if tube else "❌ خرج عن النطاق"
        return dict(week=plan["week"], kind="R", side=0, ref_price=ref, expected_end=exp, actual_close=close,
                    exp_move=0.0, act_move=close - ref, direction_ok=worked, tube_ok=int(tube), invalidated=0,
                    verdict=verdict, hi=hi_w, lo=lo_w, reached=[], points_reached=0, bars=week,
                    up=up, dn=dn, up_ok=up_ok, dn_ok=dn_ok)
    dcl = _day_closes(week)
    inv = any((c.c <= plan["stop"] if plan["side"] > 0 else c.c >= plan["stop"]) for c in dcl.values())
    direction = (close - ref) * (exp - ref) > 0
    tube = plan["end_lo"] <= close <= plan["end_hi"]
    reached = []
    for p in plan["points"]:
        if p["group"] != "main":
            continue
        hit = next((b for b in week if b.l <= p["phi"] and b.h >= p["plo"]), None)
        reached.append((p["name"], hit.t if hit else None, datetime.fromisoformat(p["t"])))
    verdict = ("✅ المسار صح" if direction and tube and not inv else
               "🟡 الاتجاه صح والمسافة غلط" if direction and not inv else "❌ المسار غلط")
    return dict(week=plan["week"], kind=plan["kind"], side=plan["side"], ref_price=ref, expected_end=exp,
                actual_close=close, exp_move=exp - ref, act_move=close - ref, direction_ok=int(direction),
                tube_ok=int(tube), invalidated=int(inv), verdict=verdict, hi=hi_w, lo=lo_w, reached=reached,
                points_reached=sum(1 for r in reached if r[1]), bars=week)


def result_text(plan, r):
    if plan["kind"] == "R":
        trig = ("انكسر الأعلى" + (" ووصل هدفه" if r["up_ok"] else " وما وصل هدفه") if r["up"] else "") + \
               (" | " if r["up"] and r["dn"] else "") + \
               ("انكسر الأدنى" + (" ووصل هدفه" if r["dn_ok"] else " وما وصل هدفه") if r["dn"] else "")
        dl = []
        byday = {b.t.weekday(): b for b in r["bars"]}
        for x in plan.get("days") or []:
            b = byday.get(x["day"])
            if b:
                ok = (b.c > b.o) == (x["close"] > x["open"]) if x["side"] else abs(b.c - b.o) <= 0.5 * x["rng"]
                dl.append(f"{AR_DAYS[x['day']]}: متوقع {x['close']:,.0f} | فعلي {b.c:,.0f} "
                          f"(مدى متوقع {x['rng']:.0f} فعلي {b.h - b.l:.0f}) {'✅' if ok else '❌'}")
        return (f"🗓️ مقارنة الأسبوع {plan['week']} — SPX: {r['verdict']}\n"
                f"النطاق المتوقع {plan['end_lo']:,.1f}–{plan['end_hi']:,.1f} | الإغلاق الفعلي {r['actual_close']:,.1f} "
                f"({r['act_move']:+,.1f} نقطة)\nأعلى {r['hi']:,.1f} وأدنى {r['lo']:,.1f}\n"
                f"المستويات: {trig or 'ما انكسر أي مستوى (تذبذب)'}" + ("\n" + "\n".join(dl) if dl else ""))
    fm = lambda t: fmt_time(t, 'D')
    L = [f"🗓️ مقارنة الأسبوع {plan['week']} — SPX: {r['verdict']}",
         f"المتوقع: {r['expected_end']:,.1f} ({r['exp_move']:+,.1f} نقطة) | نطاق {plan['end_lo']:,.1f}–{plan['end_hi']:,.1f}",
         f"الفعلي: إغلاق {r['actual_close']:,.1f} ({r['act_move']:+,.1f} نقطة) | أعلى {r['hi']:,.1f} وأدنى {r['lo']:,.1f}",
         f"الفرق: {r['actual_close'] - r['expected_end']:+,.1f} نقطة",
         f"الاتجاه: {'صح' if r['direction_ok'] else 'غلط'} | داخل النطاق: {'نعم' if r['tube_ok'] else 'لا'} | "
         f"الإبطال ({plan['stop']:,.1f}): {'انكسر' if r['invalidated'] else 'ما انكسر'}"]
    for name, hit, exp_t in r["reached"]:
        if hit:
            L.append(f"النقطة {name}: لمس نطاقها {fm(hit)} (المتوقع {fm(exp_t)})")
        else:
            L.append(f"النقطة {name}: ما وصل نطاقها هذا الأسبوع (المتوقع {fm(exp_t)})")
    return "\n".join(L)


def draw_result(plan, r):
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ref_date = datetime.fromisoformat(plan["ref_t"]).date()
    days = sorted({b.t.date() for b in r["bars"]})
    idx = {}
    for d in days:
        k, cur = 0, ref_date
        while cur < d:
            cur, k = _next_day(cur), k + 1
        idx[d] = k - 1
    hour, cur = [], None
    for b in r["bars"]:                                      # شموع ساعة من الخمس دقايق
        k = (b.t.date(), (b.t.hour * 60 + b.t.minute - 570) // 60)
        if k != cur:
            hour.append([b.t, b.o, b.h, b.l, b.c])
            cur = k
        else:
            hour[-1][2], hour[-1][3], hour[-1][4] = max(hour[-1][2], b.h), min(hour[-1][3], b.l), b.c
    fig, ax = plt.subplots(figsize=(10, 5.6))
    for t, o, h, l, c in hour:
        x = idx[t.date()] + (t.hour * 60 + t.minute - 570) / 390
        col = "#0a8f55" if c >= o else "#c62828"
        ax.vlines(x + 0.07, l, h, color=col, lw=1)
        ax.vlines(x + 0.07, min(o, c), max(o, c), color=col, lw=5)
    anc = _week_path(plan)
    ax.plot([a for a, _ in anc], [v for _, v in anc], color="#ef6c00", lw=3, label="expected path")
    ax.errorbar([plan["E"]], [plan["end_price"]], yerr=[[plan["end_price"] - plan["end_lo"]],
                                                         [plan["end_hi"] - plan["end_price"]]],
                color="#ef6c00", capsize=7, lw=2)
    ax.scatter([plan["E"]], [r["actual_close"]], marker="*", s=220, color="#1565c0", zorder=9, label="actual close")
    if plan.get("stop"):
        ax.axhline(plan["stop"], color="#c62828", ls=":", lw=1)
        ax.text(0, plan["stop"], " invalidation", color="#c62828", fontsize=8, va="bottom")
    if plan["kind"] == "R":
        for val, col in ((plan["up_trigger"], "#e6a100"), (plan["up_target"], "#0a8f55"),
                         (plan["dn_trigger"], "#e6a100"), (plan["dn_target"], "#c62828")):
            ax.axhline(val, color=col, ls=":", lw=1)
    ax.axhline(plan["ref_price"], color="#777", ls="--", lw=0.8)
    ax.set_xticks([idx[d] + 0.5 for d in days])
    ax.set_xticklabels([f"{EN_DAY[d.weekday()]} {d.month}/{d.day}" for d in days], fontsize=8)
    ax.set_title(f"SPX week {plan['week']}  expected (orange) vs actual   [{'OK' if r['verdict'].startswith('✅') else 'partial' if r['verdict'].startswith('🟡') else 'wrong'}]", fontsize=10)
    ax.grid(alpha=0.2)
    ax.legend(fontsize=8, loc="upper left")
    ax.yaxis.tick_right()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def log_result(r):
    os.makedirs(STATS_DIR, exist_ok=True)
    path = _p("waves_weekly_log.csv")
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, WEEKLY_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(dict(r, side="CALL" if r["side"] > 0 else "PUT" if r["side"] < 0 else "-"))
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    n = len(rows)
    ok = lambda k: sum(int(r[k]) for r in rows)
    L = ["# خطة الأسبوع بموجات إليوت: المتوقع مقابل الفعلي", "",
         f"أسابيع مقارنة: {n} | الاتجاه صح: {ok('direction_ok')}/{n} | داخل النطاق: {ok('tube_ok')}/{n} | "
         f"الإبطال انكسر: {ok('invalidated')}/{n}", "",
         "| الأسبوع | النوع | المرجع | المتوقع | الفعلي | الاتجاه | النطاق | الحكم |", "|---|---|---|---|---|---|---|---|"]
    for r in rows[::-1]:
        L.append(f"| {r['week']} | {r['kind']} | {float(r['ref_price']):,.0f} | {float(r['expected_end']):,.0f} | "
                 f"{float(r['actual_close']):,.0f} | {'✓' if r['direction_ok'] == '1' else '✗'} | "
                 f"{'✓' if r['tube_ok'] == '1' else '✗'} | {r['verdict']} |")
    with open(_p("waves_weekly.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return n, ok("direction_ok"), ok("tube_ok")


def weekly_tick(api, send, photo, fetch5, now=None):
    """يشتغل مع كل دورة (يفحص كل 15 دقيقة). يقارن الأسابيع المنتهية، وينشئ خطة الأسبوع الجاري إذا ما فيه."""
    if time.time() - _LASTW["t"] < 900:
        return
    _LASTW["t"] = time.time()
    now = now or datetime.now(NY)
    st = _load()
    wk = monday_of(now).isoformat()
    changed = False
    for w, plan in sorted(st["plans"].items()):
        if w >= wk or plan.get("resolved") or plan.get("status") != "ok":
            continue
        r = resolve(plan, fetch5())
        if not r:
            continue
        plan["resolved"] = True
        changed = True
        n, dir_ok, tube_ok = log_result(r)
        text = result_text(plan, r) + f"\n📊 حصيلة {n} أسبوع: الاتجاه صح {dir_ok}، داخل النطاق {tube_ok}"
        sent = photo(draw_result(plan, r), text)
        if not sent:
            send(text)
    cur = st["plans"].get(wk)
    if not cur or cur.get("status") != "ok":
        plan, item, bars = build_plan(api, now)
        st["plans"][wk] = plan
        changed = True
        if plan["status"] == "ok":
            send_plan(send, plan, item, photo, bars)
        elif not cur:
            send("🗓️ خطة الأسبوع: ما وصلت بيانات يومية كافية الحين. أعيد المحاولة.")
    if changed:
        _save(st)
