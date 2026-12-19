"""أوامر القراءة عند الطلب: تحليل أي فريم، ملخص السوق، ونصيحتك.

الأوامر:
  5 / 15 / نص ساعه / ساعه / ساعتين / اربع ساعات / يوم / اسبوع / شهر   (أو: تحليل 4 ساعات)
  ملخص
  نصيحتك
"""
import math
import re
from datetime import datetime, timedelta, time as dtime

import ask

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

# المفتاح: (الاسم، الكلمات بعد التوحيد)
FRAMES = {
    "5m": ("5 دقايق", ["5", "5د", "5 د", "5 دقايق", "5 دقائق", "خمس دقايق", "خمس دقائق", "5m"]),
    "15m": ("15 دقيقة", ["15", "15د", "15 د", "15 دقيقه", "ربع ساعه", "15m"]),
    "30m": ("نص ساعة", ["30", "30د", "30 د", "30 دقيقه", "نص ساعه", "نصف ساعه", "30m"]),
    "1h": ("ساعة", ["ساعه", "1 ساعه", "60", "1h"]),
    "2h": ("ساعتين", ["ساعتين", "ساعتان", "2 ساعه", "2 ساعات", "2h"]),
    "4h": ("4 ساعات", ["اربع ساعات", "اربعه ساعات", "4 ساعات", "4 ساعه", "4h"]),
    "1d": ("يومي", ["يوم", "يومي", "1d"]),
    "1wk": ("أسبوعي", ["اسبوع", "اسبوعي", "1w"]),
    "1mo": ("شهري", ["شهر", "شهري"]),
}
WORD_TO_FRAME = {w: k for k, (_, words) in FRAMES.items() for w in words}
SUMMARY_WORDS = {"ملخص", "الملخص", "ملخص السوق", "/summary"}
ADVICE_WORDS = {"نصيحتك", "نصيحه", "النصيحه", "نصحيتك", "عطني نصيحتك", "وش نصيحتك", "ايش نصيحتك", "/advice"}

# المصدر لكل فريم: (فترة Yahoo، المدى، دقايق التجميع)
SOURCES = {
    "5m": ("5m", "5d", 0), "15m": ("15m", "1mo", 0), "30m": ("30m", "1mo", 0),
    "1h": ("60m", "6mo", 0), "2h": ("60m", "6mo", 120), "4h": ("60m", "6mo", 240),
    "1d": ("1d", "1y", 0), "1wk": ("1wk", "5y", 0), "1mo": ("1mo", "10y", 0),
}
NIGHT_FROM_5M = {"15m": 15, "30m": 30, "1h": 60}
INTRADAY = ("5m", "15m", "30m", "1h", "2h", "4h")


def _norm(text):
    t = (text or "").translate(DIGITS).lower().strip(" .!؟?،")
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ـ", "")
    return " ".join(t.split("@")[0].split())


REPORT_WORDS = {"/report", "report", "ريبورت", "الريبورت", "تقرير", "التقرير"}


def is_report(text):
    """التقرير الكامل: يقبل الكلمة بالعربي أو الإنجليزي."""
    return _norm(text) in REPORT_WORDS


def parse(text):
    """يرجع ("frame", المفتاح) أو ("summary", None) أو ("advice", None) أو None."""
    t = _norm(text)
    if t in SUMMARY_WORDS:
        return "summary", None
    if t in ADVICE_WORDS:
        return "advice", None
    asked = re.match(r"^(تحليل|حلل|فريم|شارت) ", t)
    t = re.sub(r"^((تحليل|حلل|فريم|شارت) )+", "", t)
    t = re.sub(r"^(على |لل|ال)", "", t).replace(" الـ", " ")
    if asked and t == "4":
        return "frame", "4h"
    return ("frame", WORD_TO_FRAME[t]) if t in WORD_TO_FRAME else None


# ───────────────────────── البيانات ─────────────────────────
def _resample(cs, minutes):
    """تجميع داخل كل يوم، ابتداءً من أول شمعة في الجلسة."""
    out, start, key = [], None, None
    for c in cs:
        if start is None or c.t.date() != start.date():
            start = c.t
        k = (c.t.date(), int((c.t - start).total_seconds() // (minutes * 60)))
        if k != key:
            key = k
            out.append(type(c)(c.t, c.o, c.h, c.l, c.c, c.v))
        else:
            b = out[-1]
            b.h, b.l, b.c, b.v = max(b.h, c.h), min(b.l, c.l), c.c, b.v + c.v
    return out


def _merge_period(cs, frame):
    """Yahoo أحياناً يضيف صف ثاني لنفس الأسبوع أو الشهر الحالي، ندمجه."""
    key = (lambda c: c.t.isocalendar()[:2]) if frame == "1wk" else (lambda c: (c.t.year, c.t.month))
    out = []
    for c in cs:
        if out and key(out[-1]) == key(c):
            b = out[-1]
            b.h, b.l, b.c = max(b.h, c.h), min(b.l, c.l), c.c
        else:
            out.append(c)
    return out


def to_spx(es, cash):
    """شموع ES الساعة بمقياس SPX. الفرق يتحسب لكل يوم من إغلاق الساعة 4 العصر،
    لأنه يتغير مع تبديل العقد، ووقت شمعة SPX (:30) غير وقت شمعة ES (:00)."""
    close = {c.t.date(): c.c for c in cash}                     # آخر شمعة في اليوم = إغلاق SPX
    gaps = {c.t.date(): c.c - close[c.t.date()] for c in es if c.t.hour == 15 and c.t.date() in close}
    basis = next(iter(gaps.values()), 0)
    out = []
    for c in es:
        basis = gaps.get(c.t.date(), basis)
        out.append(type(c)(c.t, c.o - basis, c.h - basis, c.l - basis, c.c - basis, c.v))
    return out


def candles(api, ns, frame):
    interval, rng, group = SOURCES[frame]
    night = getattr(ns, "night", None) is not None
    if night and frame == "5m":
        cs = list(ns.closed)
    elif night and frame in NIGHT_FROM_5M:
        cs = _resample(ns.closed, NIGHT_FROM_5M[frame])
    elif night and frame in ("2h", "4h"):
        es = api._fetch("ES=F", "60m", "3mo")
        cs = _resample(to_spx(es, api._fetch("%5EGSPC", "60m", "3mo")), group)
    else:
        cs = api._fetch("%5EGSPC", interval, rng)
        if group:
            cs = _resample(cs, group)
    if not cs:
        return []
    cs = [type(c)(c.t, c.o, c.h, c.l, c.c, c.v) for c in cs]
    if frame in ("1wk", "1mo"):
        cs = _merge_period(cs, frame)
    if not ns.stale:                      # آخر شمعة تاخذ السعر الحالي
        last = cs[-1]
        last.c, last.h, last.l = ns.price, max(last.h, ns.price), min(last.l, ns.price)
    return cs


# ───────────────────────── التحليل ─────────────────────────
def _ema(vals, n):
    k, e = 2 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def _rsi(closes, n=14):
    d = [b - a for a, b in zip(closes, closes[1:])]
    if len(d) < n:
        return 50.0
    up = sum(max(x, 0) for x in d[:n]) / n
    down = sum(max(-x, 0) for x in d[:n]) / n
    for x in d[n:]:
        up, down = (up * (n - 1) + max(x, 0)) / n, (down * (n - 1) + max(-x, 0)) / n
    if not down:
        return 100.0 if up else 50.0
    return 100 - 100 / (1 + up / down)


def _pivots(cs, k=2):
    highs, lows = [], []
    for i in range(k, len(cs) - k):
        part = cs[i - k:i + k + 1]
        if cs[i].h == max(c.h for c in part):
            highs.append(cs[i].h)
        if cs[i].l == min(c.l for c in part):
            lows.append(cs[i].l)
    return highs, lows


def _candle(prev, c):
    """تعريف الشموع الخمس: مطرقة، شهاب، دوجي طويل الأرجل، ابتلاع شرائي/بيعي."""
    rng = c.h - c.l
    if rng <= 0:
        return "بدون حركة"
    body = abs(c.c - c.o)
    up, low = c.h - max(c.o, c.c), min(c.o, c.c) - c.l
    if body <= 0.1 * rng:
        if up >= 0.3 * rng and low >= 0.3 * rng:
            return "دوجي طويل الأرجل (تردد وصراع، يحتاج شمعة تأكيد)"
        return "دوجي (تردد)"
    if c.c > c.o and prev.c < prev.o and c.c >= prev.o and c.o <= prev.c:
        return "ابتلاع شرائي (تحول زخم صاعد)"
    if c.c < c.o and prev.c > prev.o and c.c <= prev.o and c.o >= prev.c:
        return "ابتلاع بيعي (سيطرة بائعين)"
    if low >= 2 * body and low >= 0.55 * rng and up <= 0.25 * rng:
        return "مطرقة / ذيل سفلي طويل (رفض الأسعار الدنيا)"
    if up >= 2 * body and up >= 0.55 * rng and low <= 0.25 * rng:
        return "شهاب ساقط / ذيل علوي طويل (رفض القمم)"
    if low >= 0.55 * rng:
        return "ذيل سفلي طويل (رفض الهبوط)"
    if up >= 0.55 * rng:
        return "ذيل علوي طويل (رفض الصعود)"
    color = "خضراء" if c.c > c.o else "حمراء"
    return f"{color} قوية" if body >= 0.6 * rng else f"{color} عادية"


def _context(cs, highs, lows, a, tf_note=""):
    """فلترة سياقية: الشمعة ما تعتبر إشارة إلا عند مستوى (قمة/قاع سابق ضمن نصف متوسط الحركة).
    وتسلسل المصيدة: حمراء ← خضراء صغيرة بذيل سفلي طويل داخل المستوى ← حمراء صغيرة."""
    if len(cs) < 4:
        return "", ""
    c = cs[-1]
    near_low = any(abs(c.l - v) <= 0.5 * a or abs(c.c - v) <= 0.5 * a for v in lows[-4:])
    near_high = any(abs(c.h - v) <= 0.5 * a or abs(c.c - v) <= 0.5 * a for v in highs[-4:])
    ctx = ("عند قاع سابق" if near_low else "") + (" و" if near_low and near_high else "") + \
          ("عند قمة سابقة" if near_high else "")
    trap = ""
    c1, c2, c3 = cs[-3], cs[-2], cs[-1]
    r1, r2, r3 = (x.h - x.l for x in (c1, c2, c3))
    if r1 > 0 and r2 > 0 and r3 > 0 and c1.c < c1.o and c2.c > c2.o and c3.c < c3.o:
        lw2 = min(c2.o, c2.c) - c2.l
        small2 = abs(c2.c - c2.o) <= 0.4 * r2
        small3 = abs(c3.c - c3.o) <= 0.5 * abs(c1.c - c1.o)
        lvl = any(abs(c2.l - v) <= 0.5 * a for v in lows[-4:])
        if small2 and lw2 >= 0.5 * r2 and small3 and lvl:
            trap = ("⚠️ تسلسل مصيدة/كسر وهمي: حمراء ثم خضراء صغيرة بذيل سفلي طويل داخل المستوى ثم حمراء صغيرة. "
                    "المستوى تحت اختبار حرج، مو انطلاق مضمون، لا تطارد الارتداد.")
    return ctx, trap


def _levels(cs, price, a):
    highs, lows = _pivots(cs[-150:])
    gap = 0.3 * a

    def side(up):
        pool = sorted((v for v in highs + lows if (v - price if up else price - v) > gap), reverse=not up)
        out = []
        for v in pool:
            if not out or abs(v - out[-1]) > a:
                out.append(v)
        base = out[-1] if out else price
        while len(out) < 2:                # قمة أو قاع جديد: نقدر من متوسط الحركة
            base += 1.5 * a if up else -1.5 * a
            out.append(base)
        return out[:2]

    return side(True), side(False)


def analyze(cs, price):
    """يرجع قاموس القراءة أو None إذا الشموع قليلة."""
    if len(cs) < 25:
        return None
    closes = [c.c for c in cs]
    a = sum(max(c.h - c.l, abs(c.h - p.c), abs(c.l - p.c)) for p, c in zip(cs[-15:], cs[-14:])) / 14 or 0.5
    fast, slow = _ema(closes, 20), _ema(closes, 50)
    rsi = _rsi(closes)
    highs, lows = _pivots(cs[-80:])
    structure, struct_text = 0, "بدون ترتيب واضح"
    if len(highs) >= 2 and len(lows) >= 2:
        if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
            structure, struct_text = 1, "قمم وقيعان أعلى"
        elif highs[-1] < highs[-2] and lows[-1] < lows[-2]:
            structure, struct_text = -1, "قمم وقيعان أدنى"
    brk = ""
    if highs and price > highs[-1]:
        brk = f"اختراق آخر قمة {highs[-1]:,.1f}"
    elif lows and price < lows[-1]:
        brk = f"كسر آخر قاع {lows[-1]:,.1f}"
    score = ((1 if price > fast else -1) + (1 if fast > slow else -1) + structure
             + (1 if rsi > 55 else -1 if rsi < 45 else 0))
    direction = 1 if score >= 2 else -1 if score <= -2 else 0
    ups, downs = _levels(cs, price, a)
    ctx, trap = _context(cs, highs, lows, a)
    return {"dir": direction, "score": score, "atr": a, "fast": fast, "slow": slow, "rsi": rsi,
            "structure": struct_text, "break": brk, "candle": _candle(cs[-2], cs[-1]),
            "ctx": ctx, "trap": trap, "ups": ups, "downs": downs}


def read(api, ns, frame):
    try:
        return analyze(candles(api, ns, frame), ns.price)
    except Exception as e:
        print("reports:", frame, type(e).__name__)
        return None


NAMES = {1: "صاعد 🟢", -1: "هابط 🔴", 0: "عرضي ⚪"}


def _head(title, ns):
    out = [title, "━━━━━━━━━━━━━━"]
    if ns.stale:
        out.append("⏸️ السوق مغلق أو البيانات متأخرة. هذا على آخر سعر معروف.")
    out.append(f"SPX: {ns.price:,.1f}")
    return out


def frame_text(api, ns, frame):
    name = FRAMES[frame][0]
    r = read(api, ns, frame)
    if not r:
        return f"⏸️ ما وصلت شموع كافية لفريم {name}، أعد المحاولة بعد دقيقة."
    (u1, u2), (d1, d2) = r["ups"], r["downs"]
    out = _head(f"📈 تحليل فريم {name}", ns)
    out += [f"الاتجاه: {NAMES[r['dir']]}",
            f"الهيكل: {r['structure']}" + (f" | {r['break']}" if r["break"] else ""),
            f"متوسط 20: السعر {'فوقه' if ns.price > r['fast'] else 'تحته'} ({r['fast']:,.1f}) | "
            f"متوسط 50: {r['slow']:,.1f}",
            f"RSI: {r['rsi']:.0f}" + (" (متشبع شراء)" if r["rsi"] >= 70 else " (متشبع بيع)" if r["rsi"] <= 30 else ""),
            f"آخر شمعة (قد تكون ما أغلقت): {r['candle']}" + (f" — {r['ctx']}" if r.get("ctx") else
                                                           " — بدون مستوى قريب، لا تعتمدها وحدها"),
            *([r["trap"]] if r.get("trap") else []),
            f"متوسط حركة الشمعة: {r['atr']:,.1f} نقطة", "",
            f"مقاومة: {u1:,.1f} ثم {u2:,.1f}",
            f"دعم: {d1:,.1f} ثم {d2:,.1f}", ""]
    call = f"🟢 CALL: إغلاق فوق {u1:,.1f} ← هدف {u2:,.1f} | يلغى تحت {u1 - 0.6 * r['atr']:,.1f}"
    put = f"🔴 PUT: إغلاق تحت {d1:,.1f} ← هدف {d2:,.1f} | يلغى فوق {d1 + 0.6 * r['atr']:,.1f}"
    if r["dir"] > 0:
        out += ["التوقع: الأرجح صعود", call, put + " (عكس الاتجاه)"]
    elif r["dir"] < 0:
        out += ["التوقع: الأرجح هبوط", put, call + " (عكس الاتجاه)"]
    else:
        out += ["التوقع: تذبذب، انتظر الخروج من النطاق", call, put]
    out.append("⚠️ قراءة من الشموع للمساعدة، مو توصية مضمونة.")
    return "\n".join(out)


GROUPS = [("قصير (سكالب)", ("5m", "15m", "30m"), 1), ("اليوم", ("1h", "2h", "4h"), 2),
          ("أبعد (سوينق)", ("1d", "1wk", "1mo"), 1)]


def _lean(total, count):
    return 0 if not count else 1 if total >= 0.34 * count else -1 if total <= -0.34 * count else 0


def summary_text(api, ns):
    reads = {f: read(api, ns, f) for f in FRAMES}
    if sum(1 for r in reads.values() if r) < 5:
        return "⏸️ البيانات ما وصلت كاملة، أعد المحاولة بعد دقيقة."
    out = _head("🧭 ملخص السوق", ns)
    total = weight = 0
    for title, frames, w in GROUPS:
        got = [f for f in frames if reads[f]]
        lean = _lean(sum(reads[f]["dir"] for f in got), len(got))
        out.append(f"\n{title}: {NAMES[lean]}")
        out += [f"  {FRAMES[f][0]}: {NAMES[reads[f]['dir']]}" for f in got]
        total += w * sum(reads[f]["dir"] for f in got)
        weight += w * len(got)
    lean = _lean(total, weight)
    near = reads.get("15m") or reads.get("30m") or reads.get("5m")
    mid = reads.get("1h") or reads.get("2h") or near
    far = reads.get("1d") or mid
    (u1, u2), (d1, d2) = mid["ups"], mid["downs"]
    far_up, far_dn = max(far["ups"]), min(far["downs"])
    out += ["", f"📌 الاتجاه العام: {NAMES[lean]}"]
    if lean > 0:
        out += [f"التوقع: صعود طالما السعر فوق {d1:,.1f}",
                f"الأهداف: {u1:,.1f} ثم {u2:,.1f}" + (f" | الأبعد (يومي): {far_up:,.1f}" if far_up > u2 else ""),
                f"ينعكس إذا أغلقت ساعة تحت {d1:,.1f} ← {d2:,.1f}"]
    elif lean < 0:
        out += [f"التوقع: هبوط طالما السعر تحت {u1:,.1f}",
                f"الأهداف: {d1:,.1f} ثم {d2:,.1f}" + (f" | الأبعد (يومي): {far_dn:,.1f}" if far_dn < d2 else ""),
                f"ينعكس إذا أغلقت ساعة فوق {u1:,.1f} ← {u2:,.1f}"]
    else:
        out += [f"التوقع: تذبذب بين {d1:,.1f} و {u1:,.1f}",
                f"فوق {u1:,.1f}: الأهداف {u2:,.1f}",
                f"تحت {d1:,.1f}: الأهداف {d2:,.1f}"]
    vix = getattr(ns, "vix", None)
    if vix:
        move = ns.price * vix / 100 / math.sqrt(252)
        out += ["", f"VIX {vix:.1f}: المدى المتوقع لليوم تقريباً ±{move:,.0f} نقطة"]
    ctx = getattr(ns, "ctx", None)
    if ctx:
        out.append(f"QQQ و SPY: {NAMES[ctx['dir']]}")
    out.append("⚠️ قراءة من الشموع للمساعدة، مو توصية مضمونة.")
    return "\n".join(out)


def advice_text(api, ns, held=(), now=None):
    """held: سطور حالة عقودك المتابعة."""
    reads = {f: read(api, ns, f) for f in ("5m", "15m", "1h")}
    got = [r for r in reads.values() if r]
    near = reads.get("15m") or reads.get("5m")
    if len(got) < 2 or not near:
        return "⏸️ البيانات ما وصلت كاملة، أعد المحاولة بعد دقيقة."
    lean = _lean(sum(r["dir"] for r in got), len(got))
    (u1, u2), (d1, d2) = near["ups"], near["downs"]
    out = _head("💡 نصيحتي الحين", ns)
    out.append(" | ".join(f"{FRAMES[f][0]} {NAMES[r['dir']]}" for f, r in reads.items() if r))
    out += ["", "🟢 إذا معك CALL:"]
    if lean > 0:
        out += [f"خلك فيه، طالما ما أغلقت 15د تحت {d1:,.1f}",
                f"خذ جزء من ربحك عند {u1:,.1f}، والباقي هدفه {u2:,.1f}"]
    elif lean < 0:
        out += [f"خفف أو اطلع، الاتجاه ضدك",
                f"لا ترجع تتفاءل إلا بإغلاق 15د فوق {u1:,.1f}",
                f"إذا انكسر {d1:,.1f} اطلع بدون انتظار"]
    else:
        out += [f"لا تزود. اطلع إذا أغلقت 15د تحت {d1:,.1f}",
                f"عند {u1:,.1f} خذ ربحك، إلا إذا اخترقه بإغلاق"]
    out += ["", "🔴 إذا معك PUT:"]
    if lean < 0:
        out += [f"خلك فيه، طالما ما أغلقت 15د فوق {u1:,.1f}",
                f"خذ جزء من ربحك عند {d1:,.1f}، والباقي هدفه {d2:,.1f}"]
    elif lean > 0:
        out += [f"خفف أو اطلع، الاتجاه ضدك",
                f"لا ترجع تتفاءل إلا بإغلاق 15د تحت {d1:,.1f}",
                f"إذا انكسر {u1:,.1f} اطلع بدون انتظار"]
    else:
        out += [f"لا تزود. اطلع إذا أغلقت 15د فوق {u1:,.1f}",
                f"عند {d1:,.1f} خذ ربحك، إلا إذا كسره بإغلاق"]
    out += ["", "👀 ما معك شي: " + ("انتظر، السوق متذبذب" if not lean else
                                   f"لا تلحق السعر، انتظر رجوعه قرب {d1 if lean > 0 else u1:,.1f}")]
    if not lean:
        out.append("🌀 التذبذب يأكل قيمة العقد، خصوصاً عقد اليوم.")
    if now and not ns.stale and dtime(15, 0) <= now.time() < dtime(16, 0):
        out.append("⏰ آخر ساعة: ذوبان عقود اليوم سريع جداً.")
    if held:
        out += ["", "📂 عقودك المتابعة:"] + list(held)
    out.append("⚠️ رأي من قراءة الشموع، والقرار لك.")
    return "\n".join(out)


def answer(api, ns, cmd, held=(), now=None):
    kind, frame = cmd
    if kind == "frame":
        return frame_text(api, ns, frame)
    if kind == "summary":
        return summary_text(api, ns)
    return advice_text(api, ns, held, now)
