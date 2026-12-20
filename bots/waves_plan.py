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


def _w1_ref(s, x4, w1):
    """قياس الموجة 5 المبدئي بطول الموجة 1 (والامتداد 1.618×). الانقطاع: لو ما تجاوزت قمة 3 تنتهي الدفعة."""
    return f" | مرجع الموجة 1: {s * (x4 + w1):,.1f} (امتداد 1.618× عند {s * (x4 + 1.618 * w1):,.1f})"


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
            pts.append(_pt("5", p5, x[4] + rl * net, x[4] + rh * net, why + _w1_ref(s, x[4], w1), "7", ii[4],
                           tm * d1, tl * d1, th * d1))
        else:
            pts.append(_pt("5", p5, x[4] + 0.382 * (x[3] - x[0]), x[4] + max(0.618 * (x[3] - x[0]), w1),
                           "61.8% من (بداية 1 إلى نهاية 3)، أو تساوي الموجة 1" + _w1_ref(s, x[4], w1), "1,2,5",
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
                           (item["target"], "#0a8f55", "ext target" if item["kind"] == "W3" else "target")):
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


LIVE = {"price": None}      # سعر الليل الحي (SPX تقريباً من العقود) لو متوفر
EARLY = {date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)}      # إغلاق مبكر 1:00 م


def _slots(d):
    """أوقات نهاية شموع الساعة (نيويورك) لليوم: 9:30 افتتاح ثم 10:30…16:00 (أو حتى 13:00 بالإغلاق المبكر)."""
    return [10.5, 11.5, 12.5, 13.0] if d in EARLY else [10.5, 11.5, 12.5, 13.5, 14.5, 15.5, 16.0]


def intraday_profile(hourly):
    """من شموع الساعة: لكل يوم أسبوع، متوسط انحراف مسار اليوم عن الخط المستقيم (بنسبة المدى)،
    وأكثر ساعة تتكرر فيها قمة اليوم وقاعه (حسب اتجاه اليوم صاعد/هابط). يرجع {يوم: dict} أو {}."""
    days = {}
    for c in hourly or []:
        days.setdefault(c.t.date(), []).append(c)
    acc = {}
    for d, cs in sorted(days.items())[-130:]:
        if d in EARLY or len(cs) != 7:
            continue
        o = cs[0].o
        hi, lo = max(c.h for c in cs), min(c.l for c in cs)
        rng = hi - lo
        if rng <= 0:
            continue
        fin = cs[-1].c - o
        dev = [((c.c - o) - fin * (k + 1) / 7) / rng for k, c in enumerate(cs)]
        hs = max(range(7), key=lambda k: cs[k].h)
        ls = min(range(7), key=lambda k: cs[k].l)
        a = acc.setdefault(d.weekday(), dict(dev=[[] for _ in range(7)], hl=[]))
        for k in range(7):
            a["dev"][k].append(dev[k])
        a["hl"].append((1 if fin > 0 else -1, hs, ls))
    out = {}
    med = lambda v: sorted(v)[len(v) // 2]
    mode = lambda v: max(set(v), key=v.count)
    for wd, a in acc.items():
        if len(a["hl"]) < 12:
            continue
        r = dict(dev=[med(x) for x in a["dev"]], n=len(a["hl"]))
        for sd in (1, -1):
            sub = [x for x in a["hl"] if x[0] == sd]
            if len(sub) < 8:
                sub = a["hl"]
            hs = mode([x[1] for x in sub])
            rest = [x[2] for x in sub if x[2] != hs]
            ls = mode(rest) if rest else (0 if hs else 6)
            r[sd] = (hs, ls)
        out[wd] = r
    return out


def order_blocks(bars, ref):
    """أوردر بلوك يومي: آخر شمعة عكسية قبل اندفاع قوي (جسم ≥ 1.2 × متوسط المدى وإغلاق خارج الشمعة السابقة).
    طلب (صاعد) لو الاندفاع صعودي، عرض لو هبوطي. نبقي غير المخترق فقط ونأخذ الأقرب لكل جهة."""
    seg = bars[-90:]
    avg = sum(b.h - b.l for b in seg[-20:]) / max(len(seg[-20:]), 1)
    found = []
    for i in range(1, len(seg)):
        c, pv = seg[i], seg[i - 1]
        body = c.c - c.o
        if abs(body) < 1.2 * avg:
            continue
        if body > 0 and c.c > pv.h and pv.c < pv.o:
            kind = "demand"
        elif body < 0 and c.c < pv.l and pv.c > pv.o:
            kind = "supply"
        else:
            continue
        later = seg[i + 1:]
        if kind == "demand" and any(x.c < pv.l for x in later):
            continue
        if kind == "supply" and any(x.c > pv.h for x in later):
            continue
        found.append((kind, pv.l, pv.h, pv.t.date().isoformat()))
    dem = [f for f in found if f[0] == "demand" and f[2] <= ref]
    sup = [f for f in found if f[0] == "supply" and f[1] >= ref]
    out = []
    if dem:
        out.append(max(dem, key=lambda f: f[2]))
    if sup:
        out.append(min(sup, key=lambda f: f[1]))
    return [dict(kind=k, lo=l, hi=h, date=d) for k, l, h, d in out]


def day_plan(bars, monday, ref, sigma, hourly=None):
    """خطة كل يوم تداول (العطل تنحذف): الافتتاح، المدى المعتاد لنفس اليوم من الأسبوع (وسيط آخر سنة)،
    وميل من الاتجاه (متوسط 20/50 وحركة 5 أيام). ومسار داخل اليوم بالساعة من سلوك نفس اليوم تاريخياً."""
    rec = bars[-260:]
    closes = [b.c for b in rec]
    e20, e50 = _ema(closes, 20), _ema(closes, 50)
    sg = lambda x: 1 if x > 0 else -1 if x < 0 else 0
    score = sg(ref - e20) + sg(e20 - e50) + sg(ref - closes[-6])
    side = sg(score) if score else sg(ref - closes[-11])
    force = max(abs(score), 1) / 3
    prof = intraday_profile(hourly)
    obs = order_blocks(bars, ref)
    lv = real_levels(bars)
    gaps = {}
    for i_ in range(1, len(rec)):
        gaps.setdefault(rec[i_].t.weekday(), []).append(abs(rec[i_].o - rec[i_ - 1].c))
    med_gap = {w: sorted(v)[len(v) // 2] for w, v in gaps.items() if len(v) >= 10}
    out, op = [], ref
    today = datetime.now(NY).date()
    for i in range(5):
        d = monday + timedelta(days=i)
        if not _trading(d):
            continue
        # افتتاح اليوم المتوقع: إغلاق أمس + فجوة الليل. الفجوة = وسيط فجوة نفس اليوم × قوة الاتجاه (بنفس ميله)
        # وأول يوم: لو فيه سعر ليل حي (عقود SPX) نستخدمه مباشرة لأنه أدق من أي تقدير.
        gap = side * force * 0.5 * med_gap.get(i, 0.0)
        src = "gap"
        if not out and LIVE.get("price") and d > today and abs(LIVE["price"] - op) <= 1.5 * sigma:
            gap, src = LIVE["price"] - op, "live"
        prev_close = op
        op = op + gap
        rs = sorted(b.h - b.l for b in rec if b.t.weekday() == i)
        rng = rs[len(rs) // 2] if rs else sigma / 2.2
        if d in EARLY:
            rng *= 0.6
        cl = op + side * 0.3 * force * rng
        extra = max(rng - abs(cl - op), 0) / 2
        hi, lo = max(op, cl) + extra, min(op, cl) - extra
        x = dict(day=i, date=d.isoformat(), open=op, close=cl, high=hi, low=lo, rng=rng, side=side,
                 early=d in EARLY, gap=gap, prev_close=prev_close, open_src=src)
        pr = prof.get(i)
        slots = _slots(d)
        n = len(slots)
        if pr and n == 7:
            path = []
            for k in range(7):
                v = op + (cl - op) * (k + 1) / 7 + pr["dev"][k] * rng
                path.append(min(max(v, lo), hi))
            path[-1] = cl
            hs, ls = pr[1 if cl >= op else -1]
            x["prof_n"] = pr["n"]
        else:                                        # بدون سجل ساعة: خط مستقيم والقمة/القاع أول وآخر اليوم
            path = [op + (cl - op) * (k + 1) / n for k in range(n)]
            hs, ls = (1, 0) if cl >= op else (0, 1)
        x["path"], x["hs"], x["ls"], x["slots"] = path, hs, ls, slots
        if out:       # أمس = اليوم السابق في الخطة، مو آخر جلسة فعلية
            q = out[-1]
            yl = [("أعلى أمس", q["high"]), ("أدنى أمس", q["low"]), ("إغلاق أمس", q["close"])]
        else:
            yl = [(n_, v_) for n_, v_ in lv if "أمس" in n_]
        x["levels"] = [(nm, v) for nm, v in yl + [t for t in lv if "أمس" not in t[0]]
                       if lo - 0.6 * rng <= v <= hi + 0.6 * rng]
        x["obs"] = [o for o in obs if o["hi"] >= lo - 0.6 * rng and o["lo"] <= hi + 0.6 * rng]
        out.append(x)
        op = cl
    return out


def range_plan(bars, monday, E, now_iso="", hourly=None):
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
    days = day_plan(bars, monday, ref, sigma, hourly)
    return dict(week=monday.isoformat(), created=now_iso, status="ok", kind="R", side=0, ref_price=ref, E=E,
                ref_t=bars[-1].t.isoformat(), stop=0.0, sigma=sigma, up_trigger=up_t, up_target=up_target,
                dn_trigger=dn_t, dn_target=dn_target, up_src=up_src, dn_src=dn_src, days=days, v=2, anchors=[(0, ref), (E, ref)], end_price=ref,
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
    try:
        hourly = api._fetch(DAILY_SYMBOL, "1h", "2y")
    except Exception as e:
        print("hourly:", type(e).__name__)
        hourly = []
    return range_plan(bars, monday, E, now.isoformat(), hourly), None, bars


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


AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة"]


def _hm(h):
    return f"{int(h)}:{int(round((h % 1) * 60)):02d}"


def _win(end):
    st = end - (0.5 if end in (13.0, 16.0) else 1)
    return f"{_hm(st)}–{_hm(end)}"


def _fix_overlap(vals, gap):
    ys = list(vals)
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    return ys


def _candles(ax, seg):
    from matplotlib.patches import Rectangle
    for i, c in enumerate(seg):
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i, c.l, c.h, color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6), facecolor=col, edgecolor=col))


def _png(fig):
    import io
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة"]
_HAS_AR = None


def _hm(h):
    return f"{int(h)}:{int(round((h % 1) * 60)):02d}"


def _win(end):
    st = end - (0.5 if end in (13.0, 16.0) else 1)
    return f"{_hm(st)}–{_hm(end)}"


def _fix_overlap(vals, gap):
    ys = list(vals)
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    return ys


def _ar_mode():
    """كيف نكتب العربي داخل الصور: reshape (arabic_reshaper+bidi) أو raqm (Pillow) أو none."""
    global _HAS_AR
    if _HAS_AR is None:
        try:
            import arabic_reshaper  # noqa: F401
            from bidi.algorithm import get_display  # noqa: F401
            _HAS_AR = "reshape"
        except Exception:
            try:
                from PIL import features
                _HAS_AR = "raqm" if features.check("raqm") else "none"
            except Exception:
                _HAS_AR = "none"
    return _HAS_AR


def _is_ar(s):
    return any("\u0600" <= ch <= "\u06FF" for ch in s)


def T(ax, x, y, s, size=9, color="#222", ha="center", va="center", bold=False, bg=None, z=7, tr=None, edge=None):
    """نص عربي/إنجليزي في الرسم. العربي يُشكّل ويُرتّب يمين-يسار (matplotlib لحاله ما يقدر)."""
    kw = dict(transform=tr) if tr is not None else {}
    if not _is_ar(s) or _ar_mode() == "none":
        return ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va, fontweight="bold" if bold else "normal",
                       zorder=z, bbox=dict(fc=bg, ec=edge or "none", pad=1.2) if bg else None, **kw)
    if _ar_mode() == "reshape":
        import arabic_reshaper
        from bidi.algorithm import get_display
        txt = "\n".join(get_display(arabic_reshaper.reshape(l)) for l in s.split("\n"))
        return ax.text(x, y, txt, fontsize=size, color=color, ha=ha, va=va, fontfamily="DejaVu Sans",
                       fontweight="bold" if bold else "normal", zorder=z,
                       bbox=dict(fc=bg, ec=edge or "none", pad=1.2) if bg else None, **kw)
    import numpy as np
    from matplotlib import font_manager as fm
    from matplotlib.offsetbox import AnnotationBbox, OffsetImage
    from matplotlib.colors import to_rgba
    from PIL import Image, ImageDraw, ImageFont
    dpi = ax.figure.dpi
    path = fm.findfont(fm.FontProperties(family="DejaVu Sans", weight="bold" if bold else "normal"))
    font = ImageFont.truetype(path, max(int(size * dpi / 72), 8), layout_engine=ImageFont.Layout.RAQM)
    lines = s.split("\n")
    dr = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    boxes = [dr.textbbox((0, 0), l, font=font, direction="rtl" if _is_ar(l) else "ltr", language="ar" if _is_ar(l) else None)
             for l in lines]
    lh = int(size * dpi / 72 * 1.35)
    w = max(b[2] for b in boxes) + 8
    h = lh * len(lines) + 6
    im = Image.new("RGBA", (w, h), tuple(int(v * 255) for v in to_rgba(bg))) if bg else Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fill = tuple(int(v * 255) for v in to_rgba(color))
    for i, l in enumerate(lines):
        rtl = _is_ar(l)
        bw = boxes[i][2]
        xx = {"left": 4, "center": (w - bw) // 2, "right": w - bw - 4}[ha]
        d.text((xx, 3 + i * lh), l, font=font, fill=fill, direction="rtl" if rtl else "ltr", language="ar" if rtl else None)
    al = ({"left": 0.0, "center": 0.5, "right": 1.0}[ha], {"bottom": 0.0, "center": 0.5, "top": 1.0, "baseline": 0.0}[va])
    ab = AnnotationBbox(OffsetImage(np.asarray(im), zoom=1, dpi_cor=False), (x, y), xycoords=tr if tr is not None else "data",
                        box_alignment=al, frameon=False, pad=0, zorder=z)
    ax.add_artist(ab)
    return ab


def _xlabels(ax, items, size=8, y=-0.035):
    """أسماء تحت المحور: [(x بيانات، نص)]، بدون ticks النصية."""
    import matplotlib.transforms as mt
    tr = mt.blended_transform_factory(ax.transData, ax.transAxes)
    for x, t in items:
        T(ax, x, y, t, size=size, va="top", tr=tr)


def _candles(ax, seg):
    from matplotlib.patches import Rectangle
    for i, c in enumerate(seg):
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i, c.l, c.h, color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6), facecolor=col, edgecolor=col))


def _png(fig):
    import io
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _fig(w, h):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt.subplots(figsize=(w, h), dpi=125)


def draw_range(plan, bars):
    """الأسبوع: الشموع اليومية، المسار الأساسي (نفس أرقام الرسم يوم بيوم) وبديلا كسر الأعلى والأدنى، ونطاق ±σ."""
    from matplotlib.patches import Rectangle

    seg = bars[-20:]
    n = len(seg)
    x0 = n - 1
    days = plan["days"]
    ref, lo, hi = plan["ref_price"], plan["end_lo"], plan["end_hi"]
    ut, ug, dt_, dg = plan["up_trigger"], plan["up_target"], plan["dn_trigger"], plan["dn_target"]
    xs = [x0 + 1 + 2 * d["day"] for d in days]
    m = len(days)
    k1 = max(1, round(0.4 * m))

    def alt(trig, tgt):
        return [ref + (trig - ref) * j / k1 if j <= k1 else trig + (tgt - trig) * (j - k1) / max(m - k1, 1)
                for j in range(1, m + 1)]

    fig, ax = _fig(10.5, 6)
    _candles(ax, seg)
    ax.add_patch(Rectangle((x0 + 0.5, lo), 10, hi - lo, facecolor="#ef6c00", alpha=0.10, edgecolor="#ef6c00", lw=1))
    ax.axhline(ref, color="#777", ls="--", lw=0.8)
    ax.plot([x0] + xs, [ref] + alt(ut, ug), color="#0a8f55", lw=1.6, alpha=0.65, ls="-.", marker="o", ms=3)
    ax.plot([x0] + xs, [ref] + alt(dt_, dg), color="#c62828", lw=1.6, alpha=0.65, ls="-.", marker="o", ms=3)
    ax.plot([x0] + xs, [ref] + [d["close"] for d in days], color="#1565c0", lw=2.8, marker="o", ms=5, zorder=5)
    T(ax, xs[-1] - 0.3, days[-1]["close"] + (hi - lo) * 0.04, f"نهاية المسار الأساسي {days[-1]['close']:,.0f}", size=8.5,
      color="#1565c0", bold=True, ha="center", va="bottom", bg="white")
    items = sorted([(ug, "هدف الصعود", "#0a8f55"), (hi, "حد النطاق الأعلى", "#ef6c00"), (ut, "كسر الأعلى", "#e6a100"),
                    (ref, "الإغلاق المرجعي", "#777"), (dt_, "كسر الأدنى", "#e6a100"), (lo, "حد النطاق الأدنى", "#ef6c00"),
                    (dg, "هدف الهبوط", "#c62828")])
    gap = (hi - lo) * 0.075
    for (v, name, col), y in zip(items, _fix_overlap([v for v, _, _ in items], gap)):
        T(ax, x0 + 11.6, y, f"{name} {v:,.0f}", size=8.5, color=col, ha="left", bg="white")
        ax.hlines(v, x0 + 0.5, x0 + 11.3, color=col, lw=0.8, ls=":")
    step = max(1, n // 6)
    first = date.fromisoformat(plan["week"])
    ax.set_xticks([])
    labs = [(i, seg[i].t.strftime("%m/%d")) for i in range(0, n, step)]
    for i in range(5):
        dd = first + timedelta(days=i)
        labs.append((x0 + 1 + 2 * i, AR_DAYS[i] + ("\n(مقفل)" if not _trading(dd) else "")))
    _xlabels(ax, labs)
    ax.set_xlim(-1, x0 + 19)
    T(ax, 0.5, 1.02, "سيناريو الأسبوع SPX\nالأزرق: المسار الأساسي (نفسه في خطة الأيام) | الأخضر والأحمر المتقطع: سيناريوهات الكسر",
      size=10, bold=True, tr=ax.transAxes, va="bottom")
    ax.grid(alpha=0.2)
    ax.yaxis.tick_right()
    return _png(fig)


def days_text(plan):
    d = plan.get("days") or []
    if not d:
        return ""
    way = {1: "صاعد 🟢", -1: "هابط 🔴", 0: "عرضي ⚪"}
    L = ["📅 خطة الأسبوع يوم بيوم — SPX (المسار الأساسي، الخط الأزرق في رسمة الأسبوع)"]
    for x in d:
        L.append(f"{AR_DAYS[x['day']]} {x['date'][5:]}{' (إغلاق مبكر 1:00)' if x.get('early') else ''}: {way[x['side']]} | "
                 f"يفتح {x['open']:,.1f} ({x.get('gap', 0):+.0f} عن إغلاق أمس{'، من سعر الليل الحي' if x.get('open_src') == 'live' else ''}) | الأعلى {x['high']:,.1f} والأدنى {x['low']:,.1f} | الإغلاق {x['close']:,.1f}")
    closed = [AR_DAYS[i] for i in range(5) if not _trading(date.fromisoformat(plan["week"]) + timedelta(days=i))]
    if closed:
        L.append("🚫 السوق مقفل: " + "، ".join(closed) + " (عطلة)")
    L.append("المدى اليومي = وسيط مدى نفس اليوم من الأسبوع آخر سنة. الميل من متوسط 20/50 وحركة 5 أيام، وحجمه يتبع "
             "قوة الاتفاق بين المؤشرات الثلاثة (حتى 30% من مدى اليوم) لأن الاتجاه ما ثبتت دقته. تنقارن بالفعلي كل يوم.")
    brk = []
    if d[-1]["close"] > plan["up_trigger"]:
        brk.append(f"المسار الأساسي ينتهي فوق مستوى الكسر الأعلى {plan['up_trigger']:,.0f}")
    if d[-1]["close"] < plan["dn_trigger"]:
        brk.append(f"المسار الأساسي ينتهي تحت مستوى الكسر الأدنى {plan['dn_trigger']:,.0f}")
    if brk:
        L.append("ℹ️ " + " ، ".join(brk) + " يعني سيناريو الكسر هو الأقرب.")
    return "\n".join(L)


def draw_days(plan, bars):
    """رسم يوم بيوم: شمعة متوقعة لكل يوم تداول (الافتتاح والإغلاق والمدى)، فواصل الأيام، العطل، وخط الإغلاقات."""
    from matplotlib.patches import Rectangle

    seg = bars[-12:]
    n = len(seg)
    days = plan["days"]
    monday = date.fromisoformat(plan["week"])
    fig, ax = _fig(10.5, 6)
    _candles(ax, seg)
    top = max(max(x["high"] for x in days), max(c.h for c in seg))
    bot = min(min(x["low"] for x in days), min(c.l for c in seg))
    pad = (top - bot) * 0.12
    col_x = lambda wd: n + 1.5 + wd * 2.6
    for wd in range(5):
        dd = monday + timedelta(days=wd)
        ax.axvline(col_x(wd) - 1.3, color="#999", ls="--", lw=0.8)
        T(ax, col_x(wd), top + pad * 0.55, f"{AR_DAYS[wd]}\n{dd:%m-%d}", size=8.5, bold=True)
        if not _trading(dd):
            ax.add_patch(Rectangle((col_x(wd) - 1.2, bot - pad * 0.8), 2.4, top - bot + pad * 1.6, facecolor="#bbb",
                                   alpha=0.25, hatch="//", edgecolor="#999"))
            T(ax, col_x(wd), (top + bot) / 2, "السوق مقفل\n(عطلة)", size=9.5, color="#555")
    xs = []
    for k, x in enumerate(days):
        cx = col_x(x["day"])
        xs.append(cx)
        col = "#0a8f55" if x["close"] > x["open"] else "#c62828" if x["close"] < x["open"] else "#777"
        ax.add_patch(Rectangle((cx - 0.9, x["low"]), 1.8, x["high"] - x["low"], facecolor=col, alpha=0.08,
                               edgecolor=col, lw=0.8, ls=":"))
        ax.vlines(cx, x["low"], x["high"], color=col, lw=1.3)
        ax.add_patch(Rectangle((cx - 0.3, min(x["open"], x["close"])), 0.6,
                               max(abs(x["close"] - x["open"]), (top - bot) * 0.004),
                               facecolor="none", edgecolor=col, lw=2))
        T(ax, cx, x["high"] + pad * 0.12, f"أعلى {x['high']:,.0f}", size=8, color=col, va="bottom")
        T(ax, cx, x["low"] - pad * 0.3, f"أدنى {x['low']:,.0f}", size=8, color=col, va="top")
        T(ax, cx + 0.35, x["close"] - (top - bot) * 0.01, f"إغلاق {x['close']:,.0f}", size=8, color=col, bold=True,
          ha="left", va="top", bg="white")
        if k == 0:
            T(ax, cx - 0.45, x["open"], f"افتتاح {x['open']:,.0f}", size=7.5, color="#555", ha="right")
    ax.plot([n - 1] + xs, [plan["ref_price"]] + [x["close"] for x in days], color="#1565c0", lw=1.8, marker="o", ms=4,
            zorder=4)
    ax.axvline(n - 1, color="#999", ls="--", lw=0.8)
    ax.axhline(plan["ref_price"], color="#777", ls=":", lw=0.8)
    ax.set_xlim(-1, col_x(4) + 1.8)
    ax.set_ylim(bot - pad * 0.9, top + pad * 1.3)
    ax.set_xticks([])
    _xlabels(ax, [(i, seg[i].t.strftime("%m/%d")) for i in range(0, n, 2)])
    T(ax, 0.5, 1.02, f"خطة الأيام الأساسية — أسبوع {plan['week']} (المربع = المدى المتوقع، الجسم = من الافتتاح للإغلاق)",
      size=10, bold=True, tr=ax.transAxes, va="bottom")
    ax.grid(alpha=0.2)
    ax.yaxis.tick_right()
    return _png(fig)


def sim_5m(x):
    """شموع 5 دقايق متوقعة ليوم: تمشي على مسار الساعة (الخطة) بتذبذب ثابت (نفس اليوم دايماً نفس الشكل)،
    وتنسحب تدريجياً نحو القمة والقاع المتوقعين داخل ساعتيهما حتى يلمسهم المسار فعلاً. يرجع ([(o,h,l,c)], فهرس القمة، فهرس القاع)."""
    import random
    rnd = random.Random(x["date"])
    pts = [x["open"]] + x["path"]
    m = len(x["path"])
    nb = 12 if m == 7 else 6 if False else 12
    closes = []
    amp = 0.04 * x["rng"]
    for k in range(m):
        p0, p1 = pts[k], pts[k + 1]
        for j in range(nb):
            f = (j + 1) / nb
            closes.append(p1 if j == nb - 1 else p0 + (p1 - p0) * f + (rnd.random() - 0.5) * 2 * amp)
    total = len(closes)
    hi_i = x["hs"] * nb + nb // 2
    lo_i = x["ls"] * nb + nb // 2
    base = list(closes)
    for i in range(total - 1):
        wh = max(0.0, 1 - abs(i - hi_i) / 7)
        wl = max(0.0, 1 - abs(i - lo_i) / 7)
        closes[i] = base[i] + wh * (x["high"] - 0.04 * x["rng"] - base[i]) + wl * (x["low"] + 0.04 * x["rng"] - base[i])
    closes = [min(max(c, x["low"]), x["high"]) for c in closes]
    closes[-1] = x["close"]
    out, prev = [], x["open"]
    for i, c in enumerate(closes):
        hi = max(prev, c) + rnd.random() * 0.025 * x["rng"]
        lo = min(prev, c) - rnd.random() * 0.025 * x["rng"]
        out.append([prev, min(hi, x["high"]), max(lo, x["low"]), c])
        prev = c
    out[hi_i][1] = x["high"]
    out[lo_i][2] = x["low"]
    return out, hi_i, lo_i


def draw_intraday(plan, bars):
    """الأيام على شموع 5 دقايق متتالية (مثل رسم القنوات): القمة والقاع المتوقعين، الأوردر بلوك، المستويات، الإغلاق."""
    from matplotlib.patches import Rectangle

    days = plan["days"]
    fig, ax = _fig(17, 8.5)
    GAP = 12
    pos = 0
    ymin = min(min(d["low"] for d in days), min((o["lo"] for d in days for o in d["obs"]), default=1e9))
    ymax = max(d["high"] for d in days)
    rngmax = max(d["rng"] for d in days)
    ymin -= rngmax * 0.35
    top = ymax + rngmax * 0.55
    ax.set_ylim(ymin, top)
    spans = []
    monday = date.fromisoformat(plan["week"])
    byday = {d["day"]: d for d in days}
    seq = []
    for wd in range(5):
        if wd in byday:
            seq.append(byday[wd])
        elif not _trading(monday + timedelta(days=wd)):
            seq.append({"closed": wd})
    for k, x in enumerate(seq):
        if "closed" in x:
            wd = x["closed"]
            w_ = 36
            ax.add_patch(Rectangle((pos - GAP / 2, ymin), w_ + GAP, top - ymin, facecolor="#bbb", alpha=0.25, hatch="//",
                                   edgecolor="#999", lw=0))
            T(ax, pos + w_ / 2, (top + ymin) / 2, f"{AR_DAYS[wd]} {(monday + timedelta(days=wd)):%m-%d}\nالسوق مقفل (عطلة)",
              size=11, color="#555", bold=True)
            pos += w_ + GAP
            continue
        cs, hi_i, lo_i = sim_5m(x)
        nbar = len(cs)
        x_start, x_end = pos, pos + nbar
        spans.append((x_start, x_end))
        if k % 2 == 0:
            ax.add_patch(Rectangle((x_start - GAP / 2, ymin), nbar + GAP, top - ymin, facecolor="#000", alpha=0.035, lw=0))
        for i, (o, h, l, c) in enumerate(cs):
            col = "#0a8f55" if c >= o else "#c62828"
            ax.vlines(pos + i, l, h, color=col, lw=0.9)
            ax.add_patch(Rectangle((pos + i - 0.35, min(o, c)), 0.7, max(abs(c - o), x["rng"] * 0.002), facecolor=col, edgecolor=col, lw=0.3))
        for ob in x["obs"]:
            colr = "#0a8f55" if ob["kind"] == "demand" else "#c62828"
            ax.add_patch(Rectangle((x_start, ob["lo"]), nbar, ob["hi"] - ob["lo"], facecolor=colr, alpha=0.16, edgecolor=colr, lw=0.8))
            T(ax, x_start + 1, ob["hi"], f"{'منطقة طلب' if ob['kind'] == 'demand' else 'منطقة عرض'} (أوردر بلوك) "
              f"{ob['lo']:,.0f}–{ob['hi']:,.0f}", size=7.5, color=colr, ha="left", va="bottom")
        used = []
        for name, v in x["levels"]:
            if any(abs(v - u) < x["rng"] * 0.06 for u in used):
                continue
            used.append(v)
            ax.hlines(v, x_start, x_end, color="#e6a100", lw=0.9, ls=":")
            T(ax, x_end - 0.5, v, f"{name} {v:,.0f}", size=7.5, color="#b07800", ha="right", va="bottom")
        ax.hlines(x["open"], x_start, x_end, color="#777", lw=0.8, ls="--")
        src = "من سعر الليل الحي" if x.get("open_src") == "live" else "فجوة متوقعة"
        T(ax, x_start + 0.5, x["open"], f"افتتاح متوقع {x['open']:,.0f}\n({x.get('gap', 0):+.0f} عن إغلاق أمس {x['prev_close']:,.0f}، {src})",
          size=7.5, color="#555", ha="left", va="top")
        hx, lx = x_start + hi_i, x_start + lo_i
        ax.annotate("", xy=(hx, x["high"]), xytext=(hx, x["high"] + rngmax * 0.2),
                    arrowprops=dict(arrowstyle="->", color="#0a8f55", lw=1.6))
        T(ax, hx, x["high"] + rngmax * 0.21, f"أعلى {x['high']:,.0f}\n{_win(x['slots'][x['hs']])}", size=8, color="#0a7a48",
          bold=True, va="bottom", bg="white")
        ax.annotate("", xy=(lx, x["low"]), xytext=(lx, x["low"] - rngmax * 0.2),
                    arrowprops=dict(arrowstyle="->", color="#c62828", lw=1.6))
        T(ax, lx, x["low"] - rngmax * 0.21, f"أدنى {x['low']:,.0f}\n{_win(x['slots'][x['ls']])}", size=8, color="#c62828",
          bold=True, va="top", bg="white")
        T(ax, x_end + 0.3, x["close"], f"إغلاق\n{x['close']:,.0f}", size=8.5, bold=True, color="#1565c0", ha="left", bg="white",
          edge="#1565c0")
        T(ax, (x_start + x_end) / 2, top - rngmax * 0.08,
          f"{AR_DAYS[x['day']]} {x['date'][5:]}" + ("  (إغلاق مبكر)" if x.get("early") else "") +
          f"\nالمدى المتوقع {x['rng']:.0f} نقطة", size=10.5, bold=True, va="top")
        pos = x_end + GAP
    ax.set_xlim(-GAP / 2, pos - GAP / 2)
    ax.set_xticks([])
    labs = []
    for (xs_, xe_), x in zip(spans, days):
        nb = xe_ - xs_
        per = nb / len(x["slots"])
        for k in range(len(x["slots"])):
            st = x["slots"][k] - (0.5 if x["slots"][k] in (13.0, 16.0) else 1)
            labs.append((xs_ + k * per, _hm(st)))
    _xlabels(ax, labs, size=7)
    T(ax, 0.5, 1.02, f"أيام الأسبوع على شموع 5 دقايق (توقع بالشكل المعتاد لكل يوم) — SPX أسبوع {plan['week']} — توقيت نيويورك",
      size=11, bold=True, tr=ax.transAxes, va="bottom")
    ax.grid(alpha=0.15)
    ax.yaxis.tick_right()
    return _png(fig)


def intraday_text(plan):
    L = ["🔎 داخل كل يوم (توقيت نيويورك، وبتوقيتك أقل بساعة). الجلسة تبدأ 9:30 وكل ساعة تداول تنتهي عند :30"]
    for x in plan.get("days") or []:
        sl = x["slots"]
        t = f"{AR_DAYS[x['day']]}: الأعلى ~{x['high']:,.0f} غالباً بين {_win(sl[x['hs']])}، " \
            f"والأدنى ~{x['low']:,.0f} غالباً بين {_win(sl[x['ls']])}، والإغلاق {x['close']:,.0f}"
        for ob in x.get("obs") or []:
            t += f" | {'أوردر بلوك طلب' if ob['kind'] == 'demand' else 'أوردر بلوك عرض'} {ob['lo']:,.0f}–{ob['hi']:,.0f}"
        lv = [f"{n} {v:,.0f}" for n, v in (x.get("levels") or [])][:3]
        if lv:
            t += " | مستويات: " + "، ".join(lv)
        L.append(t)
    L.append("الشموع هنا تقدير بالشكل المعتاد لنفس اليوم من الأسبوع (وسيط آخر 6 أشهر على شموع الساعة) مضبوط على أرقام "
             "الخطة، والأوقات بدقة ساعة تداول، فهي تقدير مو مسار مضمون.")
    return "\n".join(L)


def send_plan(send, plan, item, photo, bars=None):
    if plan["kind"] == "R":
        sent = photo(draw_range(plan, bars), plan_text(plan))
        if not sent:
            send(plan_text(plan))
        photo(draw_days(plan, bars), days_text(plan))
        photo(draw_intraday(plan, bars), intraday_text(plan))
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
    if not cur or cur.get("status") != "ok" or (cur.get("kind") == "R" and cur.get("v") != 2):
        plan, item, bars = build_plan(api, now)
        st["plans"][wk] = plan
        changed = True
        if plan["status"] == "ok":
            send_plan(send, plan, item, photo, bars)
        elif not cur:
            send("🗓️ خطة الأسبوع: ما وصلت بيانات يومية كافية الحين. أعيد المحاولة.")
    if changed:
        _save(st)
