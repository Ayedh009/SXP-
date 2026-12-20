"""سطر التوقيت آخر كل رسالة: الشمعة اللي يقراها البوت ومقدار التأخير."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

NY, LOCAL = ZoneInfo("America/New_York"), ZoneInfo("America/Chicago")
PRIMARY = "^GSPC"      # الرمز اللي يعتمد عليه البوت الحالي
SOURCE = ""            # اسم مصدر السعر إذا يبي ينذكر
LAST = {}              # الرمز -> (وقت فتح آخر شمعة، وقت آخر سعر أو None)


def note(symbol, candle_t, price_t=None):
    """candle_t و price_t ثواني unix. price_t=None يعني نقرأ الشموع المغلقة فقط."""
    LAST[symbol.replace("%5E", "^")] = (int(candle_t) // 300 * 300, price_t)


def weekend_closed(ts):
    """إغلاق عقود S&P الأسبوعي: من الجمعة 5 م إلى الأحد 6 م بتوقيت نيويورك."""
    t = datetime.fromtimestamp(ts, NY)
    d, m = t.weekday(), t.hour * 60 + t.minute
    return d == 5 or (d == 4 and m >= 17 * 60) or (d == 6 and m < 18 * 60)


def footer(now=None):
    if PRIMARY not in LAST:
        return ""
    start, price_t = LAST[PRIMARY]
    now = now or time.time()
    end = start + 300
    at = lambda t, tz=NY, f="%H:%M": datetime.fromtimestamp(t, tz).strftime(f)
    delay = max(now - (price_t or end), 0)
    if delay > 1200:
        mark = "⏸️ السوق مقفل أو البيانات متوقفة"
    else:
        mark = "✅" if delay <= 60 else "🟡 تأخير بسيط" if delay <= 180 else "⚠️ متأخر"
    took = (f"{delay:.0f} ث" if delay < 90 else f"{delay / 60:.1f} د" if delay < 5400
            else f"{delay / 3600:.0f} ساعة")
    state = "مغلقة" if price_t is None or now >= end else "جارية"
    what = f"آخر سعر {at(price_t, f='%H:%M:%S')}" if price_t else f"أغلقت {at(end)}"
    source = f"\n📡 المصدر: {SOURCE}" if SOURCE else ""
    if weekend_closed(now):
        state = "(السوق مقفل، عطلة نهاية الأسبوع)"
        source += "\n🔒 العقود والأسهم مقفلة؛ أي سعر هنا من Hyperliquid (تقريبي) وليس تداول رسمي"
    return (f"\n┄┄┄┄┄┄\n🕯 الشمعة: {at(start)}–{at(end)} نيويورك (بتوقيتك {at(start, LOCAL)}) {state}\n"
            f"⏱ {what} | أُرسلت {at(now, f='%H:%M:%S')} | التأخير {took} {mark}{source}")


def stamped(text, limit=4000):
    """النص مع سطر التوقيت، بدون ما ينقص السطر لو الرسالة طويلة."""
    tail = footer()
    return text[:limit - len(tail)] + tail
