# -*- coding: utf-8 -*-
"""قواعد موجات إليوت الدافعة (1-2-3-4-5) والتصحيح (A-B-C): تحقق صارم مع سبب الإلغاء، والتركيب الداخلي، والدرجات الموجية.

دوال نقية (بدون شبكة ولا ملفات) عشان تنختبر. القمم والقيعان عناصر فيها: i مكان الشمعة، p السعر، s (+1 قمة، -1 قاع)، at شمعة التأكيد.

القواعد (أي واحدة تنكسر يُلغى العد ويُذكر السبب):
  1  الموجة 1 اندفاع باتجاه الاتجاه (تركيبها الداخلي 5 موجات)
  2  الموجة 2 تصحيح 3 موجات، ممنوع تتجاوز بداية الموجة 1
  3  الموجة 3 اندفاع 5 موجات، ممنوع تكون الأقصر بين 1 و3 و5
  4  الموجة 4 تصحيح 3 موجات (أو مثلث)، ممنوع تدخل نطاق الموجة 1
  5  الموجة 5 اندفاع 5 موجات، قياس مبدئي بطول الموجة 1 (امتداد 1.618×، وانقطاع لو ما تجاوزت قمة 3)
الدرجات: اكتمال 1-2-3-4-5 يصير «موجة 1 كبرى»، ثم «2 كبرى» ما ترجع لبداية الدفعة، ثم «3 كبرى» عند تجاوز قمة الدفعة.
"""
from types import SimpleNamespace

WAVE_NAME = {1: "الموجة 1", 2: "الموجة 2", 3: "الموجة 3", 4: "الموجة 4", 5: "الموجة 5"}
DEGREE = {5: "درجة دقيقة", 15: "درجة صغرى", 60: "درجة ثانوية", 240: "درجة متوسطة", 1440: "درجة أولية"}


def norm(p):
    """يحوّل القمم والقيعان لاتجاه موحّد: يرجع (الاتجاه، الأسعار بحيث الصعود موجب)."""
    s = 1 if p[0].s < 0 else -1
    return s, [s * q.p for q in p]


# ───────────────────────── التحقق الصارم ─────────────────────────
def impulse_reason(x):
    """x: أسعار موحدة x0..xk (k من 2 إلى 5) لدفعة صاعدة. يرجع (رقم الموجة اللي انكسرت أو None، السبب)."""
    n = len(x)
    if n >= 2 and x[1] <= x[0]:
        return 1, "الموجة 1 ما تحركت باتجاه الاتجاه"
    if n >= 3 and x[2] <= x[0]:
        return 2, "الموجة 2 تجاوزت بداية الموجة 1"
    if n >= 4:
        w1, w3 = x[1] - x[0], x[3] - x[2]
        if x[3] <= x[1]:
            return 3, "الموجة 3 ما تجاوزت نهاية الموجة 1"
        if w3 < w1 and n < 6:           # قبل ما نعرف الموجة 5 نشترط 3 ≥ 1 (أشد من القاعدة)، وبعدها القاعدة الحقيقية تحت
            return 3, "الموجة 3 أقصر من الموجة 1 (لازم ما تكون الأقصر)"
    if n >= 5 and x[4] <= x[1]:
        return 4, "الموجة 4 دخلت نطاق الموجة 1 (تداخل)"
    if n >= 6:
        w1, w3, w5 = x[1] - x[0], x[3] - x[2], x[5] - x[4]
        if w5 <= 0:
            return 5, "الموجة 5 ما تحركت باتجاه الاتجاه"
        if w3 < min(w1, w5):
            return 3, "الموجة 3 هي الأقصر بين 1 و3 و5"
    return None, None


def _fmt(p, s):
    return f"{p:,.1f}"


def diagnose(p):
    """يفسر آخر القمم والقيعان كعد موجي. يرجع قائمة تفسيرات (الأطول أولاً):
    dict(kind, side, stage, wave_done، ok، checks=[(نص، ok)]، cancel=سبب الإلغاء أو None، cancel_wave، invalid=إبطال العد،
         stop_zone=نطاق الإبطال الصارم، target_note). الأنواع: W3 (بعد الموجة 2)، W5 (بعد الموجة 4)، C (بعد A وB)."""
    out = []
    if len(p) >= 3:
        q = p[-3:]
        s, x = norm(q)
        wn, why = impulse_reason(x)
        out.append(dict(kind="W3", side=s, stage="دخول الموجة 3", wave_done=2, ok=wn is None, cancel=why, cancel_wave=wn,
                        invalid=q[0].p, stop_zone=q[0].p,
                        checks=[("الموجة 1 اندفاع باتجاه الاتجاه", x[1] > x[0]),
                                ("الموجة 2 ما تجاوزت بداية الموجة 1", x[2] > x[0])]))
    if len(p) >= 5:
        q = p[-5:]
        s, x = norm(q)
        wn, why = impulse_reason(x)
        w1 = x[1] - x[0]
        out.append(dict(kind="W5", side=s, stage="دخول الموجة 5", wave_done=4, ok=wn is None, cancel=why, cancel_wave=wn,
                        invalid=q[0].p, stop_zone=q[1].p, p4=q[4].p, target=s * (x[4] + w1), ext_target=s * (x[4] + 1.618 * w1),
                        checks=[("الموجة 2 ما تجاوزت بداية الموجة 1", x[2] > x[0]),
                                ("الموجة 3 أطول من الموجة 1 وتجاوزت نهايتها", x[3] > x[1] and x[3] - x[2] >= x[1] - x[0]),
                                ("الموجة 4 ما دخلت نطاق الموجة 1", x[4] > x[1])]))
    if len(p) >= 8:
        q = p[-8:]
        s, x = norm(q)
        wn, why = impulse_reason(x[:6])
        note = None
        if wn is None and x[5] <= x[3]:
            note = "الموجة 5 منقطعة (ما تجاوزت قمة 3): عد نظري مقبول لكن البوت لا يتداوله"
            wn, why = 5, note
        if wn is None:
            a = x[5] - x[6]
            if a <= 0:
                wn, why = 6, "A ما تحركت عكس الدفعة"
            elif x[7] >= x[5]:
                wn, why = 7, "B تجاوزت نهاية الدفعة"
            elif not 0.382 <= (x[7] - x[6]) / a <= 0.886:
                wn, why = 7, "B خارج ارتداد 38%–89% من A"
        out.append(dict(kind="C", side=-s, stage="دخول الموجة C", wave_done=7, ok=wn is None, cancel=why, cancel_wave=wn,
                        invalid=q[5].p, stop_zone=q[7].p,
                        checks=[("الدفعة 1-5 مكتملة وفق القواعد", wn is None or wn >= 6),
                                ("B ما تجاوزت نهاية الدفعة", x[7] < x[5])]))
    out.sort(key=lambda d: -d["wave_done"])
    return out


def best_count(p):
    """أفضل تفسير حالي: أطول عد صحيح، وإلا آخر عد انكسر (مع سببه). None لو ما فيه قمم كفاية."""
    d = diagnose(p)
    if not d:
        return None
    good = [x for x in d if x["ok"]]
    return good[0] if good else d[0]


def broke_live(kind, side, base, price_low, price_high, start=None):
    """كسر مباشر بعد اكتمال العد: يرجع السبب أو None. base = قاع الموجة 2/4 (أو قمة B)، start = بداية الموجة 1."""
    low_hit = price_low <= base if side > 0 else price_high >= base
    if low_hit:
        w = {"W3": "الموجة 2", "W5": "الموجة 4", "C": "B"}[kind]
        return f"السعر كسر نقطة إبطال {w} ({base:,.1f})"
    if start is not None and (price_low <= start if side > 0 else price_high >= start):
        return f"السعر رجع لبداية الموجة 1 ({start:,.1f}): العد ملغي"
    return None


# ───────────────────────── التركيب الداخلي ─────────────────────────
def internal(bars, atr, a, b, motive, zz, mult=1.0):
    """تركيب الساق من القمة/القاع a إلى b على شموع نفس الفريم، بدرجة أصغر (زجزاج بنصف حساسية).
    motive: True لساق دافعة (1 أو 3 أو 5) تتوقع 5 موجات، False لساق تصحيحية (2 أو 4) تتوقع 3.
    يرجع dict(status: ok|fail|unclear، legs، text)."""
    seg = bars[a.i:b.i + 1]
    if len(seg) < 8:
        return dict(status="unclear", legs=None, text="شموع قليلة لتحليل التركيب الداخلي")
    pv = zz(seg, atr[a.i:b.i + 1], mult)
    inner = [q for q in pv if 0 < q.i < len(seg) - 1]
    legs = len(inner) + 1
    up = b.p > a.p
    if motive:
        if legs < 5:
            return dict(status="fail", legs=legs, text=f"{legs} موجات داخلية بدل 5")
        if legs == 5:
            xs = [seg[0].l if up else -seg[0].h] + [(q.p if up else -q.p) for q in inner] + [seg[-1].h if up else -seg[-1].l]
            x0, x1, x2, x3, x4, x5 = xs
            if x2 <= x0:
                return dict(status="fail", legs=5, text="الموجة 2 الداخلية تجاوزت بدايتها")
            if x4 <= x1:
                return dict(status="fail", legs=5, text="الموجة 4 الداخلية تداخلت مع 1")
            if x3 - x2 < min(x1 - x0, x5 - x4):
                return dict(status="fail", legs=5, text="الموجة 3 الداخلية هي الأقصر")
            return dict(status="ok", legs=5, text="5 موجات داخلية صحيحة")
        return dict(status="ok" if legs % 2 == 1 else "fail", legs=legs,
                    text=f"{legs} موجات داخلية (ممتدة)" if legs % 2 == 1 else f"{legs} موجات داخلية (عدد زوجي)")
    if legs in (3, 5, 7) and legs % 2 == 1:
        return dict(status="ok", legs=legs, text="تصحيح A-B-C" if legs == 3 else f"تصحيح مركب/مثلث ({legs} ساقان)")
    return dict(status="fail", legs=legs, text=f"{legs} موجات داخلية، التصحيح لازم يكون 3 (أو مثلث 5)")


def cand_internal(cand, bars, atr, zz, mult=1.0):
    """يفحص التركيب الداخلي لكل موجة في النموذج: [(رقم الموجة، نتيجة)] وحالة مجمّعة ok|fail|unclear."""
    piv = cand["piv"]
    kind = cand["kind"]
    legs = []
    if kind == "W3":                      # 0-1-2 : p0 بداية 1، p1 نهاية 1، p2 نهاية 2
        legs = [(1, piv[0], piv[1], True), (2, piv[1], piv[2], False)]
    elif kind == "W5":
        legs = [(1, piv[0], piv[1], True), (2, piv[1], piv[2], False), (3, piv[2], piv[3], True), (4, piv[3], piv[4], False)]
    else:
        legs = [(n, piv[n - 1], piv[n], n % 2 == 1) for n in range(1, 6)]
    res = [(n, internal(bars, atr, a, b, m, zz, mult)) for n, a, b, m in legs]
    st = "fail" if any(r["status"] == "fail" for _, r in res) else "ok" if all(r["status"] == "ok" for _, r in res) else "unclear"
    return dict(status=st, waves=res)


# ───────────────────────── الدرجات الموجية ─────────────────────────
def degree_state(p):
    """آخر دفعة مكتملة 5 موجات تصير «موجة 1 كبرى»، وبعدها 2 كبرى ثم 3 كبرى. يرجع dict(stage، text، invalid) أو None."""
    n = len(p)
    for e in range(n - 1, 4, -1):                 # e = فهرس نهاية الموجة 5
        q = p[e - 5:e + 1]
        s, x = norm(q)
        if impulse_reason(x)[0] is None and x[5] > x[3]:
            rest = p[e + 1:]
            start, end = q[0].p, q[5].p
            if not rest:
                return dict(stage="1", text="اكتملت دفعة 1-2-3-4-5: تُعد «موجة 1 كبرى»؛ المتوقع تصحيح «2 كبرى»",
                            invalid=start, wave1_end=end, side=s)
            xr = [s * r.p for r in rest]
            if min(xr) <= s * start:
                return dict(stage="ABC", text=f"التصحيح رجع لبداية الدفعة ({start:,.1f}): ما هي «2 كبرى» بل تصحيح A-B-C أعمق",
                            invalid=start, wave1_end=end, side=s)
            if max(xr) > s * end:
                return dict(stage="3", text=f"السعر تجاوز نهاية الدفعة ({end:,.1f}): بدأت «3 كبرى»",
                            invalid=start, wave1_end=end, side=s)
            return dict(stage="2", text=f"«2 كبرى» جارية، إبطالها بداية الدفعة {start:,.1f}، وتنتهي لما يتجاوز السعر {end:,.1f}",
                        invalid=start, wave1_end=end, side=s)
    return None


def describe(count, frame, deg=None):
    """سطر الوصف: رقم الموجة ودرجتها وحالة الشروط الصارمة وسبب الإلغاء أو نقطة الإبطال."""
    if not count:
        return "ما فيه عد موجي صالح حالياً"
    lines = []
    dname = DEGREE.get(frame, "")
    if count["ok"]:
        lines.append(f"🔢 {WAVE_NAME.get(count['wave_done'], 'A-B') if count['kind'] != 'C' else 'A-B'} مكتملة → {count['stage']} ({dname})")
        lines.append("✅ الشروط الصارمة: " + "، ".join(t for t, ok in count["checks"] if ok))
        lines.append(f"⛔ إبطال العد: {count['invalid']:,.1f} | نطاق الإبطال الصارم: {count['stop_zone']:,.1f}")
    else:
        lines.append(f"❌ العد ملغي: {count['cancel']}")
    if deg:
        lines.append("🧭 الدرجة الكبرى: " + deg["text"])
    return "\n".join(lines)
