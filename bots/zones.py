"""مناطق Call / Put: ترسل كلمة "زون" فيرد البوت بالمناطق الحالية.

إعادة بناء تقريبية لمناطق مؤشر REV (الكود الأصلي غير متوفر)، فالأرقام قريبة وليست مطابقة له:
  في المسار الهابط:  Call zone = قاع الموجة (دعم)، Put zone = تصحيح 50%-61.8% من الموجة.
  في المسار الصاعد:  العكس. وفي التذبذب: دعم ومقاومة.
  CISD = افتتاح آخر شموع عكس الاتجاه قبل القاع (كسره يعني بداية التصحيح).
  القناة = خط عبر قمتين متتاليتين (أو قاعين) وخط موازٍ له عبر الطرف الآخر.
"""
from datetime import timedelta
from types import SimpleNamespace

WORDS = {"زون", "زونات", "زونز", "المناطق", "مناطق", "zone", "zones", "/zones", "/zone"}
WAVE_HOURS = 8          # نافذة الموجة الحالية بالساعات (لا تعتمد على عدد الشموع)
PIVOT = 4               # قوة القمة/القاع لخط القناة
FIB_LO, FIB_HI = 0.50, 0.618
TOL_ATR = 0.25          # عرض منطقة القاع بوحدة ATR الساعة
RUN_MAX = 3


def is_command(text):
    return (text or "").strip().lower() in WORDS


def _down_frame(o, h, l, c, atr1h):
    """يقرأ المناطق على سلسلة بإطار هابط (للصاعد نمرر السلسلة معكوسة). يرجع dict أو None."""
    n = len(c)
    if n < 30:
        return None
    il = min(range(n), key=lambda k: l[k])                     # أدنى قاع في نافذة الموجة
    if il < 5:
        return None
    ih = max(range(0, il), key=lambda k: h[k])                 # قمة الموجة قبل القاع
    low, high = l[il], h[ih]
    leg = high - low
    if leg <= 0:
        return None
    # CISD: افتتاح أول شمعة من آخر شموع هابطة (حتى 3) عند القاع
    k = il if c[il] < o[il] else il - 1
    first, cnt = None, 0
    while k >= 0 and cnt < RUN_MAX and c[k] < o[k]:
        first, k, cnt = k, k - 1, cnt + 1
    cisd = o[first] if first is not None else None
    # القناة: أعلى قمة ثم أقرب قمة لاحقة تُبقي كل القمم بينهما تحت الخط
    pivots = [k for k in range(ih + 1, n - PIVOT)
              if all(h[k] > h[j] for j in range(k - PIVOT, k)) and all(h[k] >= h[j] for j in range(k + 1, k + PIVOT + 1))]
    chan = None
    tol = 0.1 * atr1h
    for p2 in reversed(pivots):
        if p2 - ih < 10 or h[p2] >= high:
            continue
        slope = (h[p2] - high) / (p2 - ih)
        if all(h[k] <= high + slope * (k - ih) + tol for k in range(ih, p2 + 1)):
            up_now = high + slope * (n - ih)               # الخط العلوي عند الشمعة القادمة
            off = min(l[k] - (high + slope * (k - ih)) for k in range(ih, n))
            if 0.5 * atr1h <= -off <= 4 * atr1h:             # عرض معقول فقط، وإلا نتجاهل القناة
                chan = {"upper": up_now, "lower": up_now + off, "slope_per_bar": slope}
            break
    return {"low": low, "high": high, "leg": leg, "il": il, "ih": ih, "cisd": cisd,
            "call": (low, low + TOL_ATR * atr1h),
            "put": (low + FIB_LO * leg, low + FIB_HI * leg), "chan": chan,
            "n_since_low": n - 1 - il}


def read(bars, atr1h, price, side):
    """bars: شموع 5 دقائق مغلقة. side: 'down' / 'up' / 'range'. يرجع SimpleNamespace أو None."""
    if not bars or not atr1h:
        return None
    start = bars[-1].t - timedelta(hours=WAVE_HOURS)
    bars = [b for b in bars if b.t >= start]
    if len(bars) < 40:
        return None
    o, h, l, c = ([b.o for b in bars], [b.h for b in bars], [b.l for b in bars], [b.c for b in bars])
    down = _down_frame(o, h, l, c, atr1h)
    upf = _down_frame([-x for x in o], [-x for x in l], [-x for x in h], [-x for x in c], atr1h)
    r = SimpleNamespace(side=side, price=price, atr1h=atr1h, down=down, up=None)
    if upf:        # نعيد الأرقام إلى اتجاهها الأصلي
        r.up = {"high": -upf["low"], "low": -upf["high"], "leg": upf["leg"], "cisd": -upf["cisd"] if upf["cisd"] is not None else None,
                "put": (-upf["call"][0], -upf["call"][1]),          # قمة الموجة الصاعدة (منطقة بوت)
                "call": (-upf["put"][0], -upf["put"][1]),           # تراجع 50%-61.8% (منطقة كول)
                "chan": ({"upper": -upf["chan"]["lower"], "lower": -upf["chan"]["upper"]} if upf["chan"] else None),
                "n_since_high": upf["n_since_low"]}
    return r if (down or r.up) else None


def _near(price, zone, atr1h):
    lo, hi = min(zone), max(zone)
    if lo - TOL_ATR * atr1h <= price <= hi + TOL_ATR * atr1h:
        return True
    return False


def message(r):
    p = r.price
    a = r.atr1h
    out = [f"🎯 مناطق SPX500 — السعر الآن {p:.1f}"]
    if r.side == "down" and r.down:
        d = r.down
        out.append("الاتجاه: هابط 🔴 (الصعود تصحيح)")
        out.append(f"🟢 Call zone: {d['call'][0]:.1f} ({d['call'][0] - p:+.0f}) — قاع الموجة، منطقة ارتداد محتمل")
        out.append(f"🔴 Put zone: {d['put'][0]:.1f} – {d['put'][1]:.1f} ({(d['put'][0] + d['put'][1]) / 2 - p:+.0f}) — تصحيح 50–61.8% من موجة {d['high']:.1f} ← {d['low']:.1f}")
        if d["cisd"] is not None:
            st = "السعر فوقه ✅ (بداية تصحيح)" if p > d["cisd"] else "السعر تحته"
            out.append(f"🔵 CISD: {d['cisd']:.1f} — {st}")
        if d["chan"]:
            out.append(f"📐 القناة الهابطة (تقريبية): الحد العلوي {d['chan']['upper']:.1f} | الحد السفلي {d['chan']['lower']:.1f}")
        if _near(p, d["call"], a):
            state = "السعر عند Call zone: راقب الارتداد، والهدف الأول الحد العلوي للقناة"
        elif _near(p, d["put"], a):
            state = "السعر عند Put zone: التصحيح وصل منطقته، واستئناف الهبوط وارد"
        elif d["call"][1] < p < d["put"][0]:
            state = "السعر بين المنطقتين: لا تطارد، انتظر وصول إحداهما"
        elif p < d["call"][0]:
            state = "السعر كسر Call zone للأسفل: لا ارتداد حتى يعود فوقها"
        else:
            state = "السعر فوق Put zone: التصحيح تجاوز منطقته وقد ينقلب الاتجاه"
        out += ["", "الحالة: " + state, f"إبطال الارتداد: إغلاق شمعة تحت {d['low']:.1f}"]
    elif r.side == "up" and r.up:
        u = r.up
        out.append("الاتجاه: صاعد 🟢 (الهبوط تصحيح)")
        out.append(f"🔴 Put zone: {u['put'][0]:.1f} ({u['put'][0] - p:+.0f}) — قمة الموجة، منطقة ارتداد هابط محتمل")
        out.append(f"🟢 Call zone: {u['call'][1]:.1f} – {u['call'][0]:.1f} ({(u['call'][0] + u['call'][1]) / 2 - p:+.0f}) — تراجع 50–61.8% من موجة {u['low']:.1f} ← {u['high']:.1f}")
        if u["cisd"] is not None:
            st = "السعر تحته ✅ (بداية تصحيح)" if p < u["cisd"] else "السعر فوقه"
            out.append(f"🔵 CISD: {u['cisd']:.1f} — {st}")
        if u["chan"]:
            out.append(f"📐 القناة الصاعدة (تقريبية): الحد العلوي {u['chan']['upper']:.1f} | الحد السفلي {u['chan']['lower']:.1f}")
        if _near(p, u["put"], a):
            state = "السعر عند Put zone: راقب الارتداد الهابط"
        elif _near(p, u["call"], a):
            state = "السعر عند Call zone: التراجع وصل منطقته، واستئناف الصعود وارد"
        elif u["call"][0] < p < u["put"][0] - TOL_ATR * a:
            state = "السعر بين المنطقتين: لا تطارد، انتظر وصول إحداهما"
        elif p > u["put"][0]:
            state = "السعر كسر Put zone للأعلى: لا ارتداد هابط حتى يعود تحتها"
        else:
            state = "السعر تحت Call zone: التراجع تجاوز منطقته وقد ينقلب الاتجاه"
        out += ["", "الحالة: " + state, f"إبطال الارتداد: إغلاق شمعة فوق {u['high']:.1f}"]
    else:
        d, u = r.down, r.up
        out.append("الاتجاه: متذبذب ⚪ (دعم ومقاومة فقط)")
        if d:
            out.append(f"🟢 Call zone (دعم): {d['call'][0]:.1f} ({d['call'][0] - p:+.0f})")
        if u:
            out.append(f"🔴 Put zone (مقاومة): {u['put'][0]:.1f} ({u['put'][0] - p:+.0f})")
        out += ["", "الحالة: بدون مسار واضح، المناطق هنا حدود نطاق وليست تصحيحاً."]
    out += ["", "⚠️ تقدير من البوت يشبه مناطق مؤشر REV وليس مطابقاً له، وليس توقعاً مضموناً."]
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
