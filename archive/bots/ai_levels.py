"""محرك المستويات: SPX وقت السوق و ES لساعات الليل، ثم يشغل المحلل."""
import time
from datetime import timedelta
from statistics import median

import ai_bot

SWING = 5  # عدد الشموع على كل جانب لتأكيد القمة أو القاع
FRAMES = ("4H", "1H", "15M", "5M")
RETRY_WAITS = (10, 30, 60)  # ثوان الانتظار عند ازدحام Gemini
CLUSTER_GAP = 8  # أقصى مسافة بين مستويين في نفس التجمع
CLUSTER_WIDTH = 15  # أقصى عرض للتجمع كله
original_candles = ai_bot.candles
original_data = ai_bot.market_data
original_ask = ai_bot.ask_gemini
original_render = ai_bot.render
cache = {}
ctx = {}


def in_session(t):
    return 9 * 60 + 30 <= t.hour * 60 + t.minute < 16 * 60


def night_rows(cash, interval):
    """شموع ES خارج وقت السوق، بعد طرح فرق السعر بينه وبين SPX لكل يوم."""
    minutes = {"5m": 5, "15m": 15, "60m": 60}[interval]
    spx = {r["t"]: r["c"] for r in original_candles("%5EGSPC", "5m", "5d") if in_session(r["t"])}
    differences = {}
    for r in original_candles("ES%3DF", "5m", "5d"):
        if r["t"] in spx:
            differences.setdefault(r["t"].date(), []).append(r["c"] - spx[r["t"]])
    basis = {day: median(values[-12:]) for day, values in differences.items()}
    have = {r["t"] for r in cash}
    out = []
    for r in original_candles("ES%3DF", interval, "5d"):
        start = r["t"]
        end = start + timedelta(minutes=minutes)
        opening = start.replace(hour=9, minute=30, second=0)
        closing = start.replace(hour=16, minute=0, second=0)
        overlaps = start.weekday() < 5 and start < closing and end > opening
        # الفرق المعتمد هو فرق آخر جلسة انتهت قبل هذه الشمعة
        past = [d for d in basis if d < start.date() or (d == start.date() and start >= closing)]
        if overlaps or start in have or not past:
            continue
        gap = basis[max(past)]
        out.append(dict(r, o=r["o"] - gap, h=r["h"] - gap, l=r["l"] - gap, c=r["c"] - gap, v=0))
    return out


def candles(symbol, interval, span):
    rows = original_candles(symbol, interval, span)
    rows = [r for r in rows if interval == "1d" or r["t"].hour < 16]
    # طلبات اليوم الواحد تخص متابعة الجلسة، فتبقى على SPX فقط
    if symbol == "%5EGSPC" and interval != "1d" and span != "1d":
        try:
            rows = sorted(rows + night_rows(rows, interval), key=lambda r: r["t"])
            ctx["es_error"] = False
        except Exception as e:
            print("ES error:", type(e).__name__)
            ctx["es_error"] = True
    cache[(symbol, interval)] = rows
    return rows


def closed_only(rows, minutes):
    now = ai_bot.now_ny()
    out = []
    for r in rows:
        end = r["t"] + timedelta(minutes=minutes)
        if in_session(r["t"]):
            end = min(end, r["t"].replace(hour=16, minute=0, second=0))
        if end <= now:
            out.append(r)
    return out


def to_4h(rows):
    groups = {}
    for r in rows:
        clock = r["t"].hour * 60 + r["t"].minute
        part = 0 if clock < 9 * 60 + 30 else 1 if clock < 13 * 60 + 30 else 2 if clock < 16 * 60 else 3
        g = groups.get((r["t"].date(), part))
        if g is None:
            groups[(r["t"].date(), part)] = dict(r)
        else:
            g.update(h=max(g["h"], r["h"]), l=min(g["l"], r["l"]), c=r["c"], v=g["v"] + r["v"])
    return list(groups.values())


def atr(rows, n=14):
    ranges = [max(r["h"] - r["l"], abs(r["h"] - p["c"]), abs(r["l"] - p["c"]))
              for p, r in zip(rows, rows[1:])]
    return sum(ranges[-n:]) / max(len(ranges[-n:]), 1)


def is_pivot(rows, i, key):
    window = [r[key] for r in rows[i - SWING:i + SWING + 1]]
    best = max(window) if key == "h" else min(window)
    return rows[i][key] == best and window.index(best) == SWING


def structure(rows):
    """يرجع القمم والقيعان وآخر كسر هيكل ومناطق OB غير المكسورة."""
    pivots, blocks = [], []
    high = low = None
    trend, event = 0, "لا يوجد"
    for j, bar in enumerate(rows):
        i = j - SWING
        if i >= SWING:
            if is_pivot(rows, i, "h"):
                pivots.append(("H", i, rows[i]["h"]))
                high = (i, rows[i]["h"])
            if is_pivot(rows, i, "l"):
                pivots.append(("L", i, rows[i]["l"]))
                low = (i, rows[i]["l"])
        blocks = [b for b in blocks
                  if not (bar["c"] < b[1] if b[0] == "bull" else bar["c"] > b[2])]
        if high and bar["c"] > high[1]:
            event = f"{'CHoCH' if trend < 0 else 'BOS'} صاعد عند {high[1]:,.1f}"
            ob = min(rows[high[0]:j + 1], key=lambda r: r["l"])
            blocks.append(("bull", ob["l"], ob["h"]))
            trend, high = 1, None
        if low and bar["c"] < low[1]:
            event = f"{'CHoCH' if trend > 0 else 'BOS'} هابط عند {low[1]:,.1f}"
            ob = max(rows[low[0]:j + 1], key=lambda r: r["h"])
            blocks.append(("bear", ob["l"], ob["h"]))
            trend, low = -1, None
    return pivots, trend, event, blocks


def gaps(rows, size):
    """فجوات FVG التي لم تمتلئ بالكامل."""
    found = []
    for i in range(2, len(rows)):
        a, c = rows[i - 2], rows[i]
        if c["l"] - a["h"] >= size:
            bottom, top = a["h"], c["l"]
            for r in rows[i + 1:]:
                top = min(top, r["l"])
            if top > bottom:
                found.append(("bull", bottom, top))
        if a["l"] - c["h"] >= size:
            bottom, top = c["h"], a["l"]
            for r in rows[i + 1:]:
                bottom = max(bottom, r["h"])
            if top > bottom:
                found.append(("bear", bottom, top))
    return found


def liquidity(rows, pivots, tolerance):
    """قمم وقيعان لم تسحب سيولتها بعد، مع تمييز المتساوية EQH و EQL."""
    out = []
    for kind, i, price in pivots:
        later = rows[i + 1:]
        if kind == "H" and any(r["h"] > price for r in later):
            continue
        if kind == "L" and any(r["l"] < price for r in later):
            continue
        equal = any(k == kind and n != i and abs(p - price) <= tolerance for k, n, p in pivots)
        name = ("EQH" if equal else "قمة") if kind == "H" else ("EQL" if equal else "قاع")
        out.append((name, price))
    return out


def forecast(pivots):
    """هدف الموجة الحالية = وسيط أطوال آخر الموجات المشابهة مقاسا من آخر قمة أو قاع."""
    swings = []
    for kind, _, price in sorted(pivots, key=lambda p: p[1]):
        if swings and swings[-1][0] == kind:
            if (price > swings[-1][1]) == (kind == "H"):
                swings[-1] = (kind, price)
        else:
            swings.append((kind, price))
    if len(swings) < 5:
        return None
    kind, price = swings[-1]
    up = kind == "L"
    legs = [abs(b[1] - a[1]) for a, b in zip(swings, swings[1:]) if (b[0] == "H") == up]
    size = median(legs[-8:])
    return ("صاعدة" if up else "هابطة"), price + size if up else price - size


def build():
    index = "%5EGSPC"
    five = ai_bot.closed_only(cache[(index, "5m")], 5)
    frames = {
        "4H": ai_bot.to_4h(ai_bot.closed_only(cache[(index, "60m")], 60)),
        "1H": ai_bot.closed_only(cache[(index, "60m")], 60),
        "15M": ai_bot.closed_only(cache[(index, "15m")], 15),
        "5M": five,
    }
    price = five[-1]["c"]
    levels, report, summary, waves = [], [], [], []
    for name in FRAMES:
        rows = frames[name]
        if len(rows) < 3 * SWING:
            continue
        size = atr(rows)
        pivots, trend, event, blocks = structure(rows)
        zones = [("OB", *b) for b in blocks[-6:]]
        zones += [("FVG", *g) for g in gaps(rows, size * 0.25)[-6:]]
        points = liquidity(rows, pivots, size * 0.1)
        word = {1: "صاعد", -1: "هابط", 0: "غير واضح"}[trend]
        summary.append(f"{name} {word}")
        lines = [f"[{name}] الاتجاه: {word} | آخر كسر: {event}"]
        for label, side, bottom, top in zones:
            mark = "طلب" if side == "bull" else "عرض"
            lines.append(f"{label} {mark}: {bottom:.1f} - {top:.1f}")
            levels.append((bottom, f"{label} {name}"))
            levels.append((top, f"{label} {name}"))
        for label, value in points:
            lines.append(f"سيولة {label}: {value:.1f}")
            levels.append((value, f"{label} {name}"))
        target = forecast(pivots)
        if target:
            lines.append(f"توقع الموجة {target[0]} حتى: {target[1]:.1f}")
            ahead = target[1] > price if target[0] == "صاعدة" else target[1] < price
            if ahead:
                waves.append(f"{name} {target[0]} إلى {target[1]:,.1f}")
        report.append("\n".join(lines))
    last = five[-1]["t"]
    days = [r for r in cache[(index, "1d")]
            if r["t"].date() < last.date() or (r["t"].date() == last.date() and last.hour >= 16)]
    if days:
        levels.append((days[-1]["h"], "قمة أمس"))
        levels.append((days[-1]["l"], "قاع أمس"))
        report.append(f"قمة أمس: {days[-1]['h']:.1f} | قاع أمس: {days[-1]['l']:.1f}")

    def nearest(side):
        picked = []
        for value, label in sorted(side, key=lambda x: abs(x[0] - price)):
            if all(abs(value - v) > 3 for v, _ in picked):
                picked.append((value, label))
        return picked

    ctx.update(
        price=price,
        last=last,
        fetched=ai_bot.now_ny(),
        night=not in_session(last),
        buffer=atr(five) * 0.2,
        above=nearest([x for x in levels if x[0] > price + 1]),
        below=nearest([x for x in levels if x[0] < price - 1]),
        summary=" | ".join(summary),
        waves=" | ".join(waves) or "-",
    )
    return "\n\n".join(report)


def market_data():
    text, five = original_data()
    if five:
        text += "\n\nملاحظة: الشموع خارج 09:30-16:00 من عقود ES بعد تعديل فرق السعر، وحجمها غير متوفر."
        text += (
            "\n\n=== مستويات محسوبة بالكود (هي المعتمدة) ===\n" + build()
            + "\n\nاستخدم هذه المستويات فقط في الوقف والأهداف و call_if و put_if، ولا تخترع غيرها."
        )
    return text, five


def snap(value, side):
    """يقرب رقم الذكاء الاصطناعي إلى أقرب مستوى محسوب."""
    options = [v for v, _ in ctx.get(side, [])]
    value = ai_bot.number(value)
    if not options or value <= 0:
        return value
    return round(min(options, key=lambda v: abs(v - value)), 1)


def trigger(side):
    """مستوى الدخول = طرف أقرب تجمع مستويات متقاربة."""
    values = [v for v, _ in ctx.get(side, [])]
    if not values:
        return 0
    edge = values[0]
    for v in values[1:]:
        if abs(v - edge) > CLUSTER_GAP or abs(v - values[0]) > CLUSTER_WIDTH:
            break
        edge = v
    return round(edge, 1)


def ask_with_retry(parts):
    """يعيد المحاولة إذا رجع Gemini خطأ 503."""
    for wait in RETRY_WAITS:
        try:
            return original_ask(parts)
        except Exception as e:
            if "503" not in str(e):
                raise
            print(f"Gemini 503, retry in {wait}s")
            time.sleep(wait)
    return original_ask(parts)


def ask_gemini(parts):
    a = ask_with_retry(parts)
    if not ctx:
        return a
    a["call_if"] = trigger("above") or ai_bot.number(a.get("call_if"))
    a["put_if"] = trigger("below") or ai_bot.number(a.get("put_if"))
    d = str(a.get("decision", "")).upper()
    if d in ("CALL", "PUT"):
        ahead, behind, sign = ("above", "below", -1) if d == "CALL" else ("below", "above", 1)
        a["target1"] = snap(a.get("target1"), ahead)
        a["target2"] = snap(a.get("target2"), ahead)
        stop = snap(a.get("stop"), behind)
        a["stop"] = stop + sign * ctx.get("buffer", 0) if stop else 0
    return a


def time_lines():
    """وقت الشمعة المعتمدة ووقت الإرسال والفرق بينهما."""
    start = ctx["last"]
    end = start + timedelta(minutes=5)
    if in_session(start):
        end = min(end, start.replace(hour=16, minute=0, second=0))
    now = ai_bot.now_ny()
    seconds = max(int((now - end).total_seconds()), 0)
    analysis = max(int((now - ctx["fetched"]).total_seconds()), 0)
    hour = timedelta(hours=1)  # شيكاغو متأخرة ساعة عن نيويورك
    lines = [
        f"🕯 الشمعة: {start - hour:%m-%d %H:%M} إلى {end - hour:%H:%M} شيكاغو (مغلقة)",
        f"📤 الإرسال: {now - hour:%H:%M:%S} شيكاغو",
        f"⏱ الفرق بعد إغلاق الشمعة: {seconds // 60} د {seconds % 60} ث",
        f"⏳ منها مدة التحليل: {analysis // 60} د {analysis % 60} ث",
    ]
    if seconds >= 360:
        lines.append("⚠️ البيانات متأخرة أو السوق مغلق، قارن مع الشارت")
    return lines


def render(a, price, stamp, title):
    a["supports"], a["resistances"] = [], []
    lines = original_render(a, price, stamp, title).split("\n")
    if ctx.get("last"):
        for i, line in enumerate(lines):
            if "شمعة" in line and "أرسل" in line:
                lines[i:i + 1] = time_lines()
                break
        else:
            lines += [""] + time_lines()
    keep = [line for line in lines if not line.startswith(("🟩", "🟥"))]
    if ctx.get("es_error"):
        keep += ["", "⚠️ تعذر جلب ES، المستويات بدون حركة الليل"]
    elif ctx.get("night"):
        keep += ["", "🌙 السعر من ES (معدل ليقارب SPX)، وقد يتأخر"]
    keep += ["", f"📐 الهيكل المحسوب: {ctx.get('summary', '-')}",
             f"🎯 توقع الموجة: {ctx.get('waves', '-')}", "", "🟥 مقاومات:"]
    keep += [f"{v:,.1f}  ({label})" for v, label in reversed(ctx.get("above", [])[:4])]
    keep += ["──── السعر ────", "🟩 دعوم:"]
    keep += [f"{v:,.1f}  ({label})" for v, label in ctx.get("below", [])[:4]]
    return "\n".join(keep)


ai_bot.candles = candles
ai_bot.closed_only = closed_only
ai_bot.to_4h = to_4h
ai_bot.market_data = market_data
ai_bot.ask_gemini = ask_gemini
ai_bot.render = render
ai_bot.handle_messages = lambda state: None

if __name__ == "__main__":
    ai_bot.main()
