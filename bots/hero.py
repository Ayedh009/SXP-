"""أمر "هيرو": أعلى سعر يستاهل تدفعه لعقد SPX ينتهي اليوم، حسب الوقت الباقي.

الطريقة: أيام سابقة كان VIX فيها قريب من اليوم، نشوف كم تحرك SPX من نفس الوقت
للإغلاق، ونحسب متوسط قيمة كل سترايك عند الإغلاق (الأيام اللي انتهى فيها صفر محسوبة).
"""
from datetime import datetime, time as dtime
from math import sqrt
from types import SimpleNamespace

import ask

WORDS = {"هيرو", "زيرو", "هيرو زيرو", "/hero"}
STEPS = [0, 1, 2]                 # سترايكات XSP: الأقرب للسعر ثم أبعد بنقطة ونقطتين
ANCHORS = {30: dtime(15, 30), 90: dtime(14, 30)}   # دقائق باقية -> وقت الشمعة


def is_command(text):
    return (text or "").strip().strip(".!?؟").lower().split("@")[0] in WORDS


def history(api):
    """api = Yahoo من بوت SPX. يرجع لكل وقت قياس: قائمة (VIX أمس، نسبة الحركة للإغلاق)."""
    days, vix = {}, {c.t.date(): c.c for c in api._fetch("^VIX", "1d", "3y")}
    for c in api._fetch("^GSPC", "60m", "730d"):
        if dtime(9, 30) <= c.t.time() < dtime(16, 0):
            days.setdefault(c.t.date(), []).append(c)
    out, prev = {m: [] for m in ANCHORS}, None
    for d, bars in sorted(days.items()):
        for minutes, at in ANCHORS.items():
            start = next((b for b in bars if b.t.time() == at), None)
            if start and prev and bars[-1].t.time() >= dtime(15, 30):
                out[minutes].append((prev, bars[-1].c / start.o - 1))
        prev = vix.get(d, prev)
    return out


def similar(rows, vix_now):
    """الأيام القريبة من VIX اليوم؛ إذا قليلة نوسع النطاق."""
    for width in (2, 4, 7):
        near = [r for r in rows if vix_now and abs(r[0] - vix_now) <= width]
        if len(near) >= 100:
            return near
    return rows


def value(rows, price, k, stretch):
    pay = [max(side * r[1] * price * stretch - k, 0) for r in rows for side in (1, -1)]
    return sum(pay) / len(pay), 100 * sum(p == 0 for p in pay) / len(pay)


def fair(hist, price, vix_now, minutes, k):
    """(أعلى سعر عادل، نسبة انتهائه صفر، عدد الأيام)."""
    short, long = similar(hist[30], vix_now), similar(hist[90], vix_now)
    if minutes <= 30:
        v, z = value(short, price, k, sqrt(minutes / 30))
        return v, z, len(short)
    if minutes >= 90:
        v, z = value(long, price, k, sqrt(minutes / 90))
        return v, z, len(long)
    w = (sqrt(minutes) - sqrt(30)) / (sqrt(90) - sqrt(30))
    (v1, z1), (v2, z2) = value(short, price, k, 1), value(long, price, k, 1)
    return v1 + w * (v2 - v1), z1 + w * (z2 - z1), min(len(short), len(long))


def direction(ns):
    """القرار من نفس عوامل «تحليل» (بدون QQQ و SPY حتى يطابق الاختبار).
    يرجع (CALL أو PUT أو None، عدد العوامل الصاعدة، الهابطة)."""
    v = ask.votes(SimpleNamespace(price=ns.price, vwap=ns.vwap, control=ns.control, atr5=ns.atr5,
                                  closed=ns.closed, day=ns.day, bias1h=ns.bias1h, ctx=None))
    up, down = sum(x > 0 for _, x in v), sum(x < 0 for _, x in v)
    side = "CALL" if up >= 3 and down <= 1 else "PUT" if down >= 3 and up <= 1 else None
    return side, up, down


def decision(ns):
    side, up, down = direction(ns)
    ups, downs = ask.levels(ns)
    if not side:
        return None, [f"⛔ القرار: لا تدخل — السوق مختلط (صاعد {up} / هابط {down})",
                      f"راقب: فوق {ups[0][1] / 10:,.1f} أو تحت {downs[0][1] / 10:,.1f} (XSP)"]
    call = side == "CALL"
    (name, level), stop = (ups[0], downs[0][1]) if call else (downs[0], ups[0][1])
    out = [f"{'🟢' if call else '🔴'} القرار: {side} ({up if call else down} من 4 معه)"]
    if abs(level - ns.price) <= 1.5 * ns.atr5:       # مستوى قريب قدامك: انتظر كسره
        out.append(f"انتظر إغلاق 5د {'فوق' if call else 'تحت'} {level / 10:,.1f} ({name})")
    else:
        out.append(f"الطريق مفتوح إلى {level / 10:,.1f} ({name})")
    out.append(f"اطلع إذا أغلقت 5د {'تحت' if call else 'فوق'} {stop / 10:,.1f}")
    return side, out


def answer(hist, ns, vix_now, now):
    minutes = 16 * 60 - (now.hour * 60 + now.minute)
    L = ["🎰 هيرو زيرو — XSP ينتهي اليوم", "━━━━━━━━━━━━━━"]
    if ns.stale:
        minutes = 60
        L.append("⏸️ السوق مغلق. مثال للتجربة على ساعة قبل الإغلاق.")
    elif minutes > 120:
        return "🎰 هيرو يشتغل آخر ساعتين: من 2:00 الظهر إلى 3:55 بتوقيت نيويورك."
    elif minutes < 5:
        return "🎰 باقي أقل من 5 دقايق، متأخر على الدخول."
    L += [f"XSP: {ns.price / 10:,.2f} (SPX {ns.price:,.0f}) | باقي {minutes} دقيقة", ""]
    side, lines = decision(ns)
    L += lines
    if side:        # نتيجة backtests/hero_direction.py (59 يوم)
        L.append("📉 بالاختبار: آخر ساعة هالقرار غلط أكثر من صح (33% إلى 43%). لا تعتمد عليه."
                 if minutes <= 60 else "📊 بالاختبار: دقة القرار 44% إلى 47%، مثل رمي العملة أو أقل.")
        sg = 1 if side == "CALL" else -1
        near = int(ns.price / 10 + 0.5)
        L += ["", "السترايك | لا تدفع أكثر من | ينتهي صفر"]
        days = 0
        for step in STEPS:
            strike = near + sg * step
            v, zero, days = fair(hist, ns.price, vix_now, minutes, sg * (strike * 10 - ns.price))
            # نقاط SPX ÷ 10 = سعر XSP، × 100 = دولار للعقد
            L.append(f"{strike} {side} | {v * 10:,.0f}$ (سعر {v / 10:.2f}) | {zero:.0f}%")
        L += ["", f"محسوب من {days} يوم مشابه. Ask أعلى من الحد = اترك العقد."]
    L.append("⚠️ القرار قراءة للحظة وليس توقعاً مضموناً. ممكن تخسر المبلغ كله.")
    return "\n".join(L)
