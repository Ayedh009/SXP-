"""سيناريو عند الطلب: ترسل "كول" أو "بوت" أو "تحليل" ويرد البوت بمستويات قريبة من السعر الحالي."""
from datetime import datetime

import channel

LOCKS = {}              # مستوى الدخول المثبّت لكل اتجاه، حتى ما يتحرك مع السعر
LOCK_MINUTES = 90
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
    now_name = "الليل" if getattr(ns, "night", None) else "اليوم"
    named = [(f"قمة {now_name}", ns.day_high), (f"قاع {now_name}", ns.day_low), ("قمة أمس", ns.prev_high),
             ("قاع أمس", ns.prev_low), ("إغلاق أمس", ns.prev_close), ("Pivot", ns.pivot),
             ("R1", ns.r1), ("S1", ns.s1), ("VWAP", ns.vwap), ("خط الكنترول", ns.control),
             (f"منتصف {now_name}", ns.mid)]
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

    closes = [c.c for c in (getattr(ns, "night", None) or [x for x in ns.closed if x.t.date() == ns.day])][-6:]
    out = [("السعر مقابل VWAP", sign(ns.price - ns.vwap, 0.1 * ns.atr5)),
           ("خط الكنترول", sign(ns.price - ns.control, 0.1 * ns.atr5)),
           ("زخم آخر 30 دقيقة", sign(closes[-1] - closes[0], 0.5 * ns.atr5) if len(closes) > 1 else 0),
           ("فريم الساعة", sign(ns.bias1h))]
    ctx = getattr(ns, "ctx", None)
    if ctx:
        out.append(("QQQ و SPY", sign(ctx["dir"])))
    return out


def trend(ns):
    """الاتجاه اللحظي: UP أو DOWN أو None إذا مختلط."""
    v = votes(ns)
    up, down = sum(x > 0 for _, x in v), sum(x < 0 for _, x in v)
    return "UP" if up >= 3 and down <= 1 else "DOWN" if down >= 3 and up <= 1 else None


def trend_change(memo, ns):
    """يرجع رسالة إذا تحول الاتجاه من صاعد لهابط أو العكس. يفحص مرة مع كل شمعة 5د تغلق."""
    bar = ns.closed[-1].t.isoformat()
    if memo.get("bar") == bar:
        return None
    memo["bar"] = bar
    now, old = trend(ns), memo.get("dir")
    if not now:            # المختلط ما يمسح آخر اتجاه واضح
        return None
    memo["dir"] = now
    if not old or old == now:
        return None
    names = {"UP": "صاعد 🟢", "DOWN": "هابط 🔴"}
    return "\n".join(["🔀 الاتجاه اللحظي تحول", f"من {names[old]} إلى {names[now]}", f"SPX الآن {ns.price:,.1f}",
                      " | ".join(f"{n} {'🟢' if x > 0 else '🔴' if x < 0 else '⚪'}" for n, x in votes(ns))])


def stop_distance(ns):
    return max(ns.atr5, 3.0)        # مسافة الوقف بالنقاط


def locked(ns, side, ups, downs):
    """خطة ثابتة: نفس مستوى الدخول يبقى حتى يتحقق ثم يضرب وقفه أو هدفه الثاني، أو تنتهي مدته."""
    call = side == "CALL"
    sgn = 1 if call else -1
    candles = getattr(ns, "night", None) or ns.closed
    last = candles[-1].t
    p = LOCKS.get(side)
    if p and p["day"] == str(ns.day):
        hit = datetime.fromisoformat(p["hit"]) if p["hit"] else None
        for c in candles:
            if c.t <= datetime.fromisoformat(p["made"]):
                continue
            if hit is None:
                if (c.c - p["level"]) * sgn > 0:
                    hit, p["hit"] = c.t, c.t.isoformat()
            elif c.t > hit:
                failed = (c.c - p["stop"]) * sgn < 0
                done = ((c.h if call else c.l) - p["t2"]) * sgn >= 0
                if failed or done:
                    p = None
                    break
        if p:
            since = datetime.fromisoformat(p["hit"] or p["made"])
            if (last - since).total_seconds() <= LOCK_MINUTES * 60:
                return p
    (name, l1), (_, l2), (_, l3) = ups if call else downs
    p = {"day": str(ns.day), "made": last.isoformat(), "hit": None, "name": name,
         "level": l1, "t1": l2, "t2": l3, "stop": l1 - sgn * stop_distance(ns)}
    LOCKS[side] = p
    return p


def plan(ns, side, ups, downs):
    call = side == "CALL"
    sgn = 1 if call else -1
    p = locked(ns, side, ups, downs)
    above, back = ("فوق", "تحت") if call else ("تحت", "فوق")
    v = votes(ns)
    agree = sum(x == sgn for _, x in v)
    against = sum(x == -sgn for _, x in v)
    mark = "✅ مع الاتجاه" if agree >= 3 and against <= 1 else "⛔ عكس الاتجاه" if against >= 3 else "⚠️ مختلط"
    level = f"{p['level']:,.1f}"
    if not p["hit"]:
        status = f"⏳ الشرط: إغلاق 5د {above} {level}"
    else:
        at = f"{datetime.fromisoformat(p['hit']):%H:%M}"
        if (ns.price - p["t1"]) * sgn >= 0:
            status = f"⛔ فات الدخول (تفعّل {at} من {level})، لا تلحق"
        elif (ns.price - p["level"]) * sgn < 0:
            status = f"⚠️ تفعّل {at} ثم رجع السعر {back} {level}، لا تدخل الحين"
        else:
            status = f"✔️ تحقق الشرط: شمعة {at} أغلقت {above} {level}"
    return [f"{'🟢 CALL' if call else '🔴 PUT'} — {mark}",
            status,
            f"الوقف {p['stop']:,.1f} | الأهداف {p['t1']:,.1f} ثم {p['t2']:,.1f}"]


def answer(ns, want, asked):
    """asked: وقت رسالتك (نيويورك)."""
    ups, downs = levels(ns)
    now = trend(ns)
    direction = {"UP": "صاعد 🟢", "DOWN": "هابط 🔴", None: "مختلط ⚪"}[now]
    L = [f"🎯 {asked:%H:%M} نيويورك | SPX {ns.price:,.1f} | {direction}"]
    if ns.stale:
        L.append(f"⏸️ السوق مغلق. هذا على آخر جلسة {ns.day:%Y-%m-%d}.")
    wave = channel.read(ns)
    L.append(channel.line(wave))
    L.append(channel.scenario(wave))
    for side in (("CALL", "PUT") if want == "BOTH" else (want,)):
        rows = plan(ns, side, ups, downs)
        rows.insert(1, channel.agree(wave, side))
        L += [""] + [x for x in rows if x]
    return "\n".join(x for i, x in enumerate(L) if x or (i and L[i - 1]))
