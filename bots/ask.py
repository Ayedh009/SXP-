"""سيناريو عند الطلب: ترسل "كول" أو "بوت" أو "تحليل" ويرد البوت بمستويات قريبة من السعر الحالي."""
from datetime import timedelta

CALL_WORDS = {"كول", "call", "/call"}
PUT_WORDS = {"بوت", "put", "/put"}
BOTH_WORDS = {"تحليل", "سيناريو", "/now"}


def parse(text):
    """يرجع CALL أو PUT أو BOTH، أو None. الكلمة لازم تكون لحالها حتى ما يرد على سوالف القروب."""
    word = (text or "").strip().strip(".!?؟،").lower().split("@")[0]
    if word in CALL_WORDS:
        return "CALL"
    if word in PUT_WORDS:
        return "PUT"
    if word in BOTH_WORDS:
        return "BOTH"
    return None


def levels(ns):
    """المقاومات فوق السعر والدعوم تحته، الأقرب أولاً، بدون المتلاصقة."""
    named = [("قمة اليوم", ns.day_high), ("قاع اليوم", ns.day_low), ("قمة أمس", ns.prev_high),
             ("قاع أمس", ns.prev_low), ("إغلاق أمس", ns.prev_close), ("Pivot", ns.pivot),
             ("R1", ns.r1), ("S1", ns.s1), ("VWAP", ns.vwap), ("خط الكنترول", ns.control),
             ("منتصف اليوم", ns.mid)]
    for z in ns.zones:
        named.append((z.name, z.lo if z.lo > ns.price else z.hi))
    gap = 0.4 * ns.atr5

    def side(up):
        rows = sorted((x for x in named if x[1] is not None and (x[1] - ns.price if up else ns.price - x[1]) > gap),
                      key=lambda x: abs(x[1] - ns.price))
        out = []
        for name, v in rows:
            if not out or abs(v - out[-1][1]) > max(1.2 * ns.atr5, 4.0):
                out.append((name, v))
        # إذا ما فيه مستويات كافية (قمة أو قاع جديد) نكمل بتقدير من حركة السوق
        base = out[-1][1] if out else ns.price
        step = max(ns.atr1h / 2, 2 * ns.atr5)
        while len(out) < 3:
            base += step if up else -step
            out.append(("تقديري", base))
        return out[:3]

    return side(True), side(False)


def votes(ns):
    """كل عامل: +1 مع الصعود، -1 مع الهبوط، 0 محايد."""
    def sign(x, dead=0.0):
        return 1 if x > dead else -1 if x < -dead else 0

    closes = [c.c for c in ns.closed if c.t.date() == ns.day][-6:]
    out = [("السعر مقابل VWAP", sign(ns.price - ns.vwap, 0.1 * ns.atr5)),
           ("خط الكنترول", sign(ns.price - ns.control, 0.1 * ns.atr5)),
           ("زخم آخر 30 دقيقة", sign(closes[-1] - closes[0], 0.5 * ns.atr5) if len(closes) > 1 else 0),
           ("فريم الساعة", sign(ns.bias1h))]
    ctx = getattr(ns, "ctx", None)
    if ctx:
        out.append(("QQQ و SPY", sign(ctx["dir"])))
    return out


def plan(ns, side, ups, downs):
    call = side == "CALL"
    ahead, behind = (ups, downs) if call else (downs, ups)
    (n1, l1), (_, l2), (_, l3) = ahead
    bn, bl = behind[0]
    buf = max(ns.atr5, 3.0)                              # مسافة الوقف بالنقاط
    stop_break = l1 - buf if call else l1 + buf          # بعد الاختراق: رجوع خلف المستوى
    stop_bounce = bl - buf if call else bl + buf         # بعد الارتداد: كسر المستوى
    above, green = ("فوق", "خضراء") if call else ("تحت", "حمراء")
    want = 1 if call else -1
    v = votes(ns)
    agree = sum(x == want for _, x in v)
    against = sum(x == -want for _, x in v)
    if agree >= 3 and against <= 1:
        verdict = "✅ الاتجاه اللحظي معك"
    elif against >= 3:
        verdict = "⛔ عكس الاتجاه اللحظي — الأفضل تنتظر"
    else:
        verdict = "⚠️ مختلط — لا تدخل إلا بعد تأكيد الشمعة"
    return [
        f"{'🟢 CALL' if call else '🔴 PUT'} — {verdict} ({agree} من {len(v)} معك)",
        f"① اختراق: إغلاق 5د {above} {l1:,.1f} ({n1}، يبعد {abs(l1 - ns.price):.1f})",
        f"    الأهداف {l2:,.1f} ثم {l3:,.1f} | الوقف {stop_break:,.1f}",
        f"② ارتداد: السعر يلمس {bl:,.1f} ({bn}) وتغلق شمعة {green}",
        f"    الهدف {l1:,.1f} | الوقف {stop_bounce:,.1f}",
        f"XSP تقريباً: اختراق {l1 / 10:,.2f} | ارتداد {bl / 10:,.2f}",
    ]


def answer(ns, want, asked):
    """asked: وقت رسالتك (نيويورك)."""
    ups, downs = levels(ns)
    end = ns.last_bar.t + timedelta(minutes=5)
    L = [f"🎯 سيناريو عند طلبك — {asked:%H:%M} نيويورك", "━━━━━━━━━━━━━━"]
    if ns.stale:
        L.append(f"⏸️ السوق مغلق. هذا على آخر جلسة {ns.day:%Y-%m-%d} للتجربة فقط.")
    L += [f"SPX: {ns.price:,.2f}  (XSP ≈ {ns.price / 10:,.2f})",
          f"مقاومة: {ups[0][1]:,.1f} ← {ups[1][1]:,.1f}",
          f"دعم: {downs[0][1]:,.1f} ← {downs[1][1]:,.1f}",
          " | ".join(f"{n} {'🟢' if x > 0 else '🔴' if x < 0 else '⚪'}" for n, x in votes(ns)), ""]
    for side in (("CALL", "PUT") if want == "BOTH" else (want,)):
        L += plan(ns, side, ups, downs) + [""]
    if not ns.stale:
        L.append(f"🕯 آخر شمعة {ns.last_bar.t:%H:%M} → {end:%H:%M} | عمر البيانات {ns.data_age:.1f} د")
    L.append("⚠️ مستويات للمساعدة على قرارك، مو توصية مضمونة.")
    return "\n".join(L)
