# -*- coding: utf-8 -*-
"""أمر «مدى»: مدى شمعة الربع ساعة والساعة بالنقاط، وكم راح وكم بقي، وتقدير الإغلاق.

المدى المتوقع = وسيط مدى نفس الشمعة (نفس الوقت من اليوم) في آخر 20 يوم.
الأوامر: مدى — مدى الساعه — مدى ربع — مدى نتائج — مدى وقف — مدى شغل
المدى بالطلب فقط (مدى 15 / مدى ساعه)؛ الإرسال التلقائي مطفي إلا لو قلت «مدى شغل». البوت يحسب بالخلفية نتيجة كل توقع بعد إغلاق شمعته.
"""
import json
import statistics
import threading
from datetime import datetime, timedelta

import clock

STATE = "range.json"
NAMES = {15: "ربع الساعة", 60: "الساعة"}
DAYS = 20
LEAN = 0.10             # ميل تقدير الإغلاق عن السعر الحالي، كنسبة من المدى المتوقع
LOCK = threading.RLock()
_HIST = {}              # الرمز -> (اليوم، الشموع)


def parse(text):
    """يرجع (الأمر، الفريمات) أو None."""
    t = (text or "").strip(" .!؟?،").lower().split("@")[0]
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩ةى", "0123456789هي"))
    words = t.split()
    if not words or words[0] not in ("مدي", "المدي", "/range"):
        return None
    rest = " ".join(words[1:])
    if not rest:
        return "show", (15, 60)
    if rest in ("وقف", "ايقاف", "اوقف"):
        return "off", ()
    if rest in ("شغل", "تشغيل"):
        return "on", ()
    if rest in ("نتائج", "النتائج"):
        return "stats", ()
    if rest in ("15", "ربع", "ربع ساعه", "الربع", "15 دقيقه"):
        return "show", (15,)
    if rest in ("الساعه", "ساعه", "60", "1h"):
        return "show", (60,)
    return None


def start_of(t, minutes):
    return t.replace(minute=t.minute - t.minute % minutes if minutes < 60 else 0, second=0, microsecond=0)


def group(bars, minutes):
    """بداية الشمعة الكبيرة -> شموع الخمس اللي داخلها."""
    out = {}
    for c in bars:
        out.setdefault(start_of(c.t, minutes), []).append(c)
    return out


def typical(groups, start, minutes):
    """وسيط المدى لنفس وقت اليوم من الأيام السابقة. يرجع (المدى، عدد الأيام)."""
    slot = (start.hour, start.minute)
    same = [g for t, g in sorted(groups.items()) if t.date() < start.date() and (t.hour, t.minute) == slot]
    if same:
        full = max(len(g) for g in same)        # نستبعد الأيام الناقصة
        same = [g for g in same if len(g) == full][-DAYS:]
    if len(same) < 5:
        return None, len(same)
    return statistics.median(max(c.h for c in g) - min(c.l for c in g) for g in same), len(same)


def lean(before, price):
    """+1 أو -1: السعر فوق أو تحت متوسط آخر ساعة من الشموع."""
    closes = [c.c for c in before[-12:]]
    if not closes:
        return 0
    diff = price - sum(closes) / len(closes)
    return 1 if diff > 0 else -1 if diff < 0 else 0


def forecast(bars, groups, price, now, minutes):
    start = start_of(now, minutes)
    mine = [c for c in bars if start <= c.t < start + timedelta(minutes=minutes)]
    expected, days = typical(groups, start, minutes)
    if not mine or expected is None:
        return None
    high, low = max(max(c.h for c in mine), price), min(min(c.l for c in mine), price)
    side = lean(bars, price)
    left = max(expected - (high - low), 0.0)
    close = price + side * min(LEAN * expected, left)
    return {"minutes": minutes, "start": start, "open": mine[0].o, "price": price, "high": high, "low": low,
            "expected": expected, "days": days, "left": left, "side": side, "close": close}


def block(f, now):
    end = f["start"] + timedelta(minutes=f["minutes"])
    used = f["high"] - f["low"]
    pct = used / f["expected"] * 100 if f["expected"] else 0
    mins = max((end - now).total_seconds() / 60, 0)
    L = [f"📏 مدى {NAMES[f['minutes']]} ({f['start']:%H:%M}–{end:%H:%M} نيويورك) | باقي {mins:.0f} د",
         f"المدى المتوقع: {f['expected']:.1f} نقطة (وسيط {f['days']} يوم)",
         f"راح: {used:.1f} ({pct:.0f}%) | بقي: {f['left']:.1f}",
         f"الافتتاح {f['open']:,.1f} | الأعلى {f['high']:,.1f} | الأدنى {f['low']:,.1f}"]
    if f["left"] > 0:
        L.append(f"حد المدى: فوق {f['low'] + f['expected']:,.1f} | تحت {f['high'] - f['expected']:,.1f}")
    else:
        L.append("⚠️ المدى المعتاد خلص، أي زيادة فوق الطبيعي")
    way = "ميل صاعد 🟢" if f["side"] > 0 else "ميل هابط 🔴" if f["side"] < 0 else "بدون ميل ⚪"
    color = "خضراء" if f["close"] > f["open"] else "حمراء" if f["close"] < f["open"] else "دوجي"
    L.append(f"🎯 الإغلاق المتوقع: {f['close']:,.1f} (شمعة {color})")
    L.append(f"من السعر الحالي: {way}")
    return "\n".join(L)


def score(pending, groups, now):
    """يحسب التوقعات اللي أغلقت شموعها. يرجع (الباقية، النتائج)."""
    left, done = [], []
    for p in pending:
        start = datetime.fromisoformat(p["start"])
        end = start + timedelta(minutes=p["minutes"])
        if now < end + timedelta(minutes=1):
            left.append(p)
            continue
        g = groups[p["minutes"]].get(start.astimezone(now.tzinfo), [])
        if not g or g[-1].t < end - timedelta(minutes=5):       # البيانات متأخرة أو ناقصة
            if now < end + timedelta(minutes=30):
                left.append(p)
            continue
        final = g[-1].c
        real = max(c.h for c in g) - min(c.l for c in g)
        done.append({**p, "final": final, "real": real,
                     "way": None if not p["side"] else (final - p["price"]) * p["side"] > 0,
                     "err": abs(final - p["close"]), "base": abs(final - p["price"]),
                     "fit": 0.7 * p["expected"] <= real <= 1.3 * p["expected"]})
    return left, done


def _add(totals, r):
    t = totals.setdefault(str(r["minutes"]), {"n": 0, "ways": 0, "hit": 0, "err": 0.0, "base": 0.0, "fit": 0})
    t["n"] += 1
    t["ways"] += r["way"] is not None
    t["hit"] += bool(r["way"])
    t["err"] += r["err"]
    t["base"] += r["base"]
    t["fit"] += r["fit"]


def result_line(r):
    mark = "⚪" if r["way"] is None else "✅" if r["way"] else "❌"
    start = datetime.fromisoformat(r["start"])
    return (f"{mark} نتيجة {NAMES[r['minutes']]} {start:%H:%M}: توقعت {r['close']:,.1f} وأغلقت {r['final']:,.1f} "
            f"(فرق {r['err']:.1f}) | المدى {r['real']:.1f} مقابل {r['expected']:.1f}")


def stats_text(totals):
    L = ["📒 سجل توقعات المدى"]
    for m in (15, 60):
        t = totals.get(str(m))
        if not t or not t["n"]:
            L.append(f"{NAMES[m]}: ما فيه نتائج للحين")
            continue
        L += [f"{NAMES[m]} ({t['n']} شمعة):",
              f"• الاتجاه صح: {t['hit']} من {t['ways']} ({t['hit'] / max(t['ways'], 1) * 100:.0f}%)",
              f"• المدى قريب من المتوقع (±30%): {t['fit'] / t['n'] * 100:.0f}%",
              f"• متوسط خطأ الإغلاق: {t['err'] / t['n']:.1f} نقطة (بدون توقع: {t['base'] / t['n']:.1f})"]
    return "\n".join(L)


def load():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(state):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def history(api, ns):
    """شهر من شموع الخمس، يتحمل مرة باليوم. ES للّيل و SPX للنهار."""
    symbol = "ES=F" if getattr(ns, "night", None) else "%5EGSPC"
    today = ns.now.date()
    if symbol not in _HIST or _HIST[symbol][0] != today:
        saved = dict(clock.LAST)                # ما نخرب سطر التوقيت
        try:
            cs = api._fetch(symbol, "5m", "1mo")
        finally:
            clock.LAST.clear()
            clock.LAST.update(saved)
        _HIST[symbol] = (today, [c for c in cs if int(c.t.timestamp()) % 300 == 0])
    return _HIST[symbol][1]


def _bars(ns):
    return getattr(ns, "night", None) or ns.c5


def _build(api, ns, minutes):
    past = [c for c in history(api, ns) if c.t.date() < ns.now.date()]
    return forecast(_bars(ns), group(past, minutes), ns.price, ns.now, minutes)


def answer(api, ns, cmd):
    """رد على أمر مدى. ns ممكن يكون None لأوامر الإيقاف والنتائج."""
    what, frames = cmd
    with LOCK:
        state = load()
        if what in ("on", "off"):
            state["auto"] = what == "on"
            save(state)
            return ("🔕 المدى ما يجي لحاله، يجي بس لما تطلبه (مدى 15 / مدى ساعه)." if what == "off"
                    else "🔔 شغلت إرسال المدى التلقائي كل ربع ساعة. للإيقاف: مدى وقف.")
        if what == "stats":
            return stats_text(state.get("totals", {}))
    if not ns:
        return "⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة."
    if ns.stale:
        return "⏸️ السوق مقفل أو البيانات متوقفة، ما فيه شمعة جارية أحسب مداها."
    blocks = [block(f, ns.now) for f in (_build(api, ns, m) for m in frames) if f]
    return "\n\n".join(blocks) or "⏸️ الشمعة توها فتحت أو البيانات ما تكفي، أعد المحاولة بعد دقايق."


def tick(api, ns, send):
    """ينادى كل دورة: يحسب النتائج، ويسجل توقع كل ربع وساعة ويرسله."""
    if not ns:
        return
    with LOCK:
        state = load()
        bars = _bars(ns)
        state["pending"], done = score(state.get("pending", []), {m: group(bars, m) for m in NAMES}, ns.now)
        for r in done:
            _add(state.setdefault("totals", {}), r)
        state.setdefault("report", []).extend(result_line(r) for r in done)
        quarter = start_of(ns.now, 15)
        ready = quarter + timedelta(minutes=5) <= ns.now < quarter + timedelta(minutes=12)
        text = None
        if ready and not ns.stale and state.get("sent") != quarter.isoformat():
            made = []
            for m in ((15, 60) if quarter.minute == 0 else (15,)):
                f = _build(api, ns, m)
                if f:
                    made.append(f)
                    state["pending"].append({k: f[k] for k in ("minutes", "price", "close", "side", "expected")}
                                            | {"start": f["start"].isoformat()})
            if made:
                state["sent"] = quarter.isoformat()
                parts = [block(f, ns.now) for f in made]
                if state["report"]:
                    parts.append("\n".join(state["report"][-4:]))
                text = "\n\n".join(parts)
                state["report"] = []
        state["report"] = state.get("report", [])[-4:]
        save(state)
    if text and state.get("auto"):          # الإرسال التلقائي مطفي افتراضياً، المدى بالطلب
        send(text)
