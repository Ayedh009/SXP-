"""محرك المستويات: يحسب الهيكل والسيولة و OB و FVG بمعادلات ثابتة ثم يشغل المحلل."""
from statistics import median

import ai_bot

SWING = 5  # عدد الشموع على كل جانب لتأكيد القمة أو القاع
FRAMES = ("4H", "1H", "15M", "5M")
original_candles = ai_bot.candles
original_data = ai_bot.market_data
original_ask = ai_bot.ask_gemini
original_render = ai_bot.render
cache = {}
ctx = {}


def candles(symbol, interval, span):
    rows = [r for r in original_candles(symbol, interval, span) if r["t"].hour < 16]
    cache[(symbol, interval)] = rows
    return rows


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
    days = [r for r in cache[(index, "1d")] if r["t"].date() < five[-1]["t"].date()]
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


def ask_gemini(parts):
    a = original_ask(parts)
    if not ctx:
        return a
    a["call_if"] = snap(a.get("call_if"), "above")
    a["put_if"] = snap(a.get("put_if"), "below")
    d = str(a.get("decision", "")).upper()
    if d in ("CALL", "PUT"):
        ahead, behind, sign = ("above", "below", -1) if d == "CALL" else ("below", "above", 1)
        a["target1"] = snap(a.get("target1"), ahead)
        a["target2"] = snap(a.get("target2"), ahead)
        stop = snap(a.get("stop"), behind)
        a["stop"] = stop + sign * ctx["buffer"] if stop else 0
    return a


def render(a, price, stamp, title):
    a["supports"], a["resistances"] = [], []
    text = original_render(a, price, stamp, title)
    keep = [line for line in text.split("\n") if not line.startswith(("🟩", "🟥"))]
    keep += ["", f"📐 الهيكل المحسوب: {ctx.get('summary', '-')}",
             f"🎯 توقع الموجة: {ctx.get('waves', '-')}", "", "🟥 مقاومات:"]
    keep += [f"{v:,.1f}  ({label})" for v, label in reversed(ctx.get("above", [])[:4])]
    keep += ["──── السعر ────", "🟩 دعوم:"]
    keep += [f"{v:,.1f}  ({label})" for v, label in ctx.get("below", [])[:4]]
    return "\n".join(keep)


ai_bot.candles = candles
ai_bot.market_data = market_data
ai_bot.ask_gemini = ask_gemini
ai_bot.render = render
ai_bot.handle_messages = lambda state: None

if __name__ == "__main__":
    ai_bot.main()
