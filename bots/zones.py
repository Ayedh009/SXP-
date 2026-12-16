"""مناطق Call / Put: ترسل كلمة "زون" فيرد البوت بالمناطق الحالية.

تقدير من البوت لمناطق مؤشر REV (الكود الأصلي غير متوفر)، بُني من مقارنة ثلاث لقطات للمؤشر:
  في المسار الهابط:  Put zone = آخر قمة مؤكدة (آخر تصحيح انتهى عندها)،
                     Call zone = أدنى قاع منذ تلك القمة (يتحدث مع كل قاع جديد).
  في المسار الصاعد:  العكس. وفي التذبذب: آخر قمة فوق السعر وآخر قاع تحته.
  CISD = افتتاح آخر شموع عكس الاتجاه عند القاع (كسره يعني بداية التصحيح).
  خط الاتجاه = خط يمر بأعلى قمة في الموجة وآخر قمة مؤكدة (للهابط)، أو بقاعين (للصاعد).
"""
from datetime import timedelta
from types import SimpleNamespace

WORDS = {"زون", "زونات", "زونز", "المناطق", "مناطق", "zone", "zones", "/zones", "/zone"}
WAVE_HOURS = 10         # نافذة الموجة الحالية بالساعات (لا تعتمد على عدد الشموع)
PIVOT = 5               # قوة القمة/القاع (شموع على كل جانب)
TOL_ATR = 0.25          # عرض "عند المنطقة" بوحدة ATR الساعة
RUN_MAX = 3


def is_command(text):
    return (text or "").strip().lower() in WORDS


def _pivots(h, l, k=PIVOT):
    n = len(h)
    hi, lo = [], []
    for i in range(k, n - k):
        if all(h[i] > h[j] for j in range(i - k, i)) and all(h[i] >= h[j] for j in range(i + 1, i + k + 1)):
            hi.append(i)
        if all(l[i] < l[j] for j in range(i - k, i)) and all(l[i] <= l[j] for j in range(i + 1, i + k + 1)):
            lo.append(i)
    return hi, lo


def _down(o, h, l, c, atr1h):
    """إطار هابط: Put = آخر قمة مؤكدة، Call = أدنى قاع منذ تلك القمة."""
    n = len(c)
    hi, _ = _pivots(h, l)
    if not hi:
        return None
    ph = hi[-1]
    il = min(range(ph, n), key=lambda k: l[k])
    # CISD: افتتاح أول شمعة من آخر شموع هابطة (حتى 3) عند القاع
    k = il if c[il] < o[il] else il - 1
    first, cnt = None, 0
    while k >= 0 and cnt < RUN_MAX and c[k] < o[k]:
        first, k, cnt = k, k - 1, cnt + 1
    # خط الاتجاه: أعلى قمة في النافذة قبل ph، ثم ph، بشرط أن تكون كل القمم بينهما تحت الخط
    line = None
    if ph > 10:
        p0 = max(range(0, ph), key=lambda k: h[k])
        if h[p0] > h[ph] and ph - p0 >= 6:
            slope = (h[ph] - h[p0]) / (ph - p0)
            tol = 0.25 * atr1h
            if all(h[k] <= h[p0] + slope * (k - p0) + tol for k in range(p0 + 3, ph + 1)):
                line = h[p0] + slope * (n - p0)
    return {"put": h[ph], "call": l[il], "cisd": o[first] if first is not None else None,
            "line": line, "ph": ph, "il": il}


def read(bars, atr1h, price, side):
    """bars: شموع 5 دقائق مغلقة. side: 'down' / 'up' / 'range'. يرجع SimpleNamespace أو None."""
    if not bars or not atr1h:
        return None
    start = bars[-1].t - timedelta(hours=WAVE_HOURS)
    bars = [b for b in bars if b.t >= start]
    if len(bars) < 40:
        return None
    o, h, l, c = ([b.o for b in bars], [b.h for b in bars], [b.l for b in bars], [b.c for b in bars])
    r = SimpleNamespace(side=side, price=price, atr1h=atr1h, put=None, call=None, cisd=None, line=None)
    if side == "down":
        d = _down(o, h, l, c, atr1h)
        if not d:
            return None
        r.put, r.call, r.cisd, r.line = d["put"], d["call"], d["cisd"], d["line"]
    elif side == "up":
        u = _down([-x for x in o], [-x for x in l], [-x for x in h], [-x for x in c], atr1h)
        if not u:
            return None
        r.call, r.put = -u["put"], -u["call"]
        r.cisd = -u["cisd"] if u["cisd"] is not None else None
        r.line = -u["line"] if u["line"] is not None else None
    else:
        hi, lo = _pivots(h, l)
        above = [h[i] for i in hi if h[i] > price]
        below = [l[i] for i in lo if l[i] < price]
        r.put = above[-1] if above else None
        r.call = below[-1] if below else None
        if r.put is None and r.call is None:
            return None
    return r


def _state(p, call, put, a, side):
    near_c = call is not None and abs(p - call) <= TOL_ATR * a
    near_p = put is not None and abs(p - put) <= TOL_ATR * a
    if near_c:
        return "السعر عند Call zone: راقب الارتداد منها" + ("، والهدف الأول خط الاتجاه العلوي" if side == "down" else "")
    if near_p:
        return "السعر عند Put zone: راقب الارتداد الهابط منها"
    if call is not None and p < call:
        return "السعر تحت Call zone: المنطقة انكسرت، لا ارتداد حتى يعود فوقها"
    if put is not None and p > put:
        return "السعر فوق Put zone: المنطقة انكسرت، لا ارتداد هابط حتى يعود تحتها"
    return "السعر بين المنطقتين: لا تطارد، انتظر وصول إحداهما"


def message(r):
    p, a = r.price, r.atr1h
    names = {"down": "هابط 🔴 (الصعود تصحيح)", "up": "صاعد 🟢 (الهبوط تصحيح)", "range": "متذبذب ⚪"}
    out = [f"🎯 مناطق SPX500 — السعر الآن {p:.1f}", f"الاتجاه: {names[r.side]}"]
    if r.call is not None:
        what = {"down": "أدنى قاع في الموجة", "up": "آخر قاع مؤكد", "range": "آخر قاع تحت السعر"}[r.side]
        out.append(f"🟢 Call zone: {r.call:.1f} ({r.call - p:+.0f}) — {what}")
    if r.put is not None:
        what = {"down": "آخر قمة مؤكدة", "up": "أعلى قمة في الموجة", "range": "آخر قمة فوق السعر"}[r.side]
        out.append(f"🔴 Put zone: {r.put:.1f} ({r.put - p:+.0f}) — {what}")
    if r.cisd is not None:
        if r.side == "down":
            out.append(f"🔵 CISD: {r.cisd:.1f} — " + ("السعر فوقه ✅ (بداية تصحيح)" if p > r.cisd else "السعر تحته"))
        elif r.side == "up":
            out.append(f"🔵 CISD: {r.cisd:.1f} — " + ("السعر تحته ✅ (بداية تصحيح)" if p < r.cisd else "السعر فوقه"))
    if r.line is not None:
        nm = "العلوي (هدف الارتداد)" if r.side == "down" else "السفلي (هدف التراجع)"
        out.append(f"📐 خط الاتجاه {nm}: {r.line:.1f} ({r.line - p:+.0f}) — تقريبي")
    out += ["", "الحالة: " + _state(p, r.call, r.put, a, r.side)]
    if r.side == "down" and r.call is not None:
        out.append(f"إبطال الارتداد: إغلاق شمعة تحت {r.call:.1f}")
    if r.side == "up" and r.put is not None:
        out.append(f"إبطال الارتداد: إغلاق شمعة فوق {r.put:.1f}")
    out += ["", "⚠️ تقدير من البوت يشبه مناطق مؤشر REV وقد يختلف عنه، وليس توقعاً مضموناً."]
    return "\n".join(out)


def side_of(ns):
    """نفس قاعدة التقرير الساعي: السعر مع نقطة التحكم واتجاه الساعة."""
    ctrl, bias = getattr(ns, "control", None), getattr(ns, "bias1h", 0)
    if ctrl is not None:
        if ns.price > ctrl and bias >= 0:
            return "up"
        if ns.price < ctrl and bias <= 0:
            return "down"
    return "range"


def answer(ns):
    """رد أمر زون من لقطة السوق (بوت النهار أو الليل)."""
    atr1h = getattr(ns, "atr1h", None) or ns.atr5 * 3
    r = read(ns.closed, atr1h, ns.price, side_of(ns))
    if not r:
        return "⏸️ البيانات ما تكفي لحساب المناطق الحين."
    text = message(r)
    return ("🌙 أسعار الليل محولة إلى SPX (تقريبية)\n" + text) if getattr(ns, "night", None) else text
