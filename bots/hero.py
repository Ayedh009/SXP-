"""أمر "هيرو": أعلى سعر يستاهل تدفعه لعقد SPX ينتهي اليوم، حسب الوقت الباقي.

الطريقة: أيام سابقة كان VIX فيها قريب من اليوم، نشوف كم تحرك SPX من نفس الوقت
للإغلاق، ونحسب متوسط قيمة كل سترايك عند الإغلاق (الأيام اللي انتهى فيها صفر محسوبة).
"""
from datetime import datetime, time as dtime
from math import sqrt

WORDS = {"هيرو", "زيرو", "هيرو زيرو", "/hero"}
OTM = [5, 10, 20, 30]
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


def answer(hist, price, vix_now, now, stale):
    minutes = 16 * 60 - (now.hour * 60 + now.minute)
    L = ["🎰 هيرو زيرو — SPX ينتهي اليوم", "━━━━━━━━━━━━━━"]
    if stale:
        minutes = 60
        L.append("⏸️ السوق مغلق. مثال للتجربة على ساعة قبل الإغلاق.")
    elif minutes > 120:
        return "🎰 هيرو يشتغل آخر ساعتين: من 2:00 الظهر إلى 3:55 بتوقيت نيويورك."
    elif minutes < 5:
        return "🎰 باقي أقل من 5 دقايق، متأخر على الدخول."
    L += [f"SPX: {price:,.0f} | باقي {minutes} دقيقة | VIX أمس: {vix_now:.1f}", ""]
    base = int(round(price / 5) * 5)
    days = 0
    for k in OTM:
        v, zero, days = fair(hist, price, vix_now, minutes, k)
        L.append(f"بعد {k}: CALL {base + k:,} / PUT {base - k:,}\n"
                 f"    لا تدفع أكثر من {v:.2f} | ينتهي صفر {zero:.0f}%")
    L += ["", f"محسوب من {days} يوم مشابه. XSP: اقسم السترايك والسعر على 10.",
          "سعر منصتك (Ask) أعلى من الحد = اترك العقد.",
          "⚠️ أقل من الحد ما يعني إنه بيربح. أغلب هالعقود تنتهي صفر."]
    return "\n".join(L)
