"""متابعة عقدك: اتجاه معاكس، تذبذب يحرق القيمة، ضعف الحركة.

الأوامر:
  متابعة كول 7120        (التاريخ اختياري: 12/14)
  7120 c   أو   7120p 12/14
  دخلت كول / دخلت بوت
  متابعة          (الحالة الحين)
  طلعت            (إيقاف المتابعة)
"""
import json
import math
import re
from datetime import date, datetime, timedelta, time as dtime

import ask

FILE = "follow.json"
STATUS_EVERY = 5 * 60
CHOP_EVERY = 30 * 60
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
SIDES = {"كول": "CALL", "call": "CALL", "c": "CALL", "بوت": "PUT", "put": "PUT", "p": "PUT"}
SIDE_RE = r"(كول|بوت|call|put|c|p)"
STOP_WORDS = {"طلعت", "/exit", "وقف المتابعة", "وقف المتابعه", "الغاء المتابعة", "إلغاء المتابعة"}
FOLLOW_RE = r"(?<!\S)(متابعة|متابعه|تابع|follow)(?!\S)"


def load():
    try:
        with open(FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(data):
    with open(FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def parse(text):
    """يرجع (النوع، البيانات) أو None. الأنواع: stop, status, open."""
    t = " ".join((text or "").translate(DIGITS).lower().split()).strip(" .!؟?،")
    if t in STOP_WORDS:
        return "stop", None
    if t in ("متابعة", "متابعه", "/follow"):
        return "status", None
    day = None
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})[/\\](\d{1,2})(?:[/\\](\d{2,4}))?", t)
    if m:
        if m[1]:
            day = (int(m[1]), int(m[2]), int(m[3]))
        else:
            a, b = int(m[4]), int(m[5])
            month, dom = (b, a) if a > 12 else (a, b)
            day = (int(m[6]) if m[6] else None, month, dom)
        t = " ".join((t[:m.start()] + " " + t[m.end():]).split())
    t = " ".join(re.sub(r"(تاريخ|اليوم)", " ", t).split())
    entered = t.startswith("دخلت ")
    wants = entered or bool(re.search(FOLLOW_RE, t))
    core = " ".join(re.sub(FOLLOW_RE + r"|دخلت|عقد", " ", t).split())
    m = (re.fullmatch(rf"{SIDE_RE} ?(\d{{3,5}})?", core)
         or re.fullmatch(rf"(\d{{3,5}}) ?{SIDE_RE}", core))
    if not m:
        return None
    a, b = m[1], m[2]
    side, strike = (SIDES[b], int(a)) if a.isdigit() else (SIDES[a], int(b) if b else None)
    if not wants and strike is None:      # "كول" لحالها سيناريو مو متابعة
        return None
    return "open", {"side": side, "strike": strike, "day": day}


def _trading(d):
    return d.weekday() < 5


def expiry_for(day, now):
    """يرجع (تاريخ الانتهاء، ملاحظة)."""
    first = now.date()
    if not _trading(first) or now.time() >= dtime(16, 0):
        first += timedelta(days=1)
    while not _trading(first):
        first += timedelta(days=1)
    if not day:
        return first, ""
    y, m, d = day
    try:
        y = now.year if y is None else y + 2000 if y < 100 else y
        want = date(y, m, d)
        if day[0] is None and (now.date() - want).days > 180:
            want = date(y + 1, m, d)
    except ValueError:
        return first, f"⚠️ التاريخ غير صحيح، حسبتها على {first:%m/%d}"
    if want < first or not _trading(want):
        return first, f"⚠️ {want:%m/%d} ما فيه تداول باقي، حسبتها على {first:%m/%d}"
    return want, ""


def minutes_left(expiry, now):
    """دقايق التداول الباقية حتى إغلاق يوم الانتهاء."""
    total, d = 0.0, now.date()
    while d <= expiry:
        if _trading(d):
            if d == now.date():
                start = max(now.hour * 60 + now.minute, 9 * 60 + 30)
                total += max(16 * 60 - start, 0)
            else:
                total += 390
        d += timedelta(days=1)
    return total


def premium(spot, strike, side, vix, mins):
    """سعر تقديري للعقد بالنقاط (Black-Scholes بتذبذب VIX)."""
    intrinsic = max(spot - strike, 0.0) if side == "CALL" else max(strike - spot, 0.0)
    if mins <= 0:
        return intrinsic
    sd = vix / 100 * math.sqrt(mins / (252 * 390))
    d1 = (math.log(spot / strike) + sd * sd / 2) / sd
    cdf = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    call = spot * cdf(d1) - strike * cdf(d1 - sd)
    return call if side == "CALL" else call - spot + strike


def contract_lines(f, ns, now):
    """قيمة العقد التقديرية وكم يخسر لو السعر واقف."""
    if not f.get("strike"):
        return []
    mins = minutes_left(date.fromisoformat(f["expiry"]), now)
    vix = getattr(ns, "vix", None) or 16.0
    mult = 10 if f["xsp"] else 100
    value = premium(ns.price, f["strike"], f["side"], vix, mins)
    lost = value - premium(ns.price, f["strike"], f["side"], vix, mins - 30)
    gap = (ns.price - f["strike"]) * (1 if f["side"] == "CALL" else -1)
    where = f"داخل السترايك بـ {gap:.1f}" if gap > 0 else f"يبعد عن السترايك {-gap:.1f} نقطة"
    return [where,
            f"قيمة تقديرية ≈ {value * mult:,.0f}$ | ذوبان لو وقف السعر ≈ {lost * mult:,.0f}$ كل 30 دقيقة"]


def reading(f, ns):
    """(كم عامل معك، كم ضدك، هل كسر هيكل ضدك)."""
    want = 1 if f["side"] == "CALL" else -1
    v = ask.votes(ns)
    bars = ns.closed[-7:]
    broke = False
    if len(bars) == 7:
        broke = (bars[-1].c < min(c.l for c in bars[:-1]) if want == 1
                 else bars[-1].c > max(c.h for c in bars[:-1]))
    return sum(x == want for _, x in v), sum(x == -want for _, x in v), broke


def efficiency(ns, n=12):
    closes = [c.c for c in ns.closed[-n - 1:]]
    path = sum(abs(b - a) for a, b in zip(closes, closes[1:]))
    return abs(closes[-1] - closes[0]) / path if path else 0.0


def title(f):
    k = f" {f['strike'] // 10 if f['xsp'] else f['strike']}{' XSP' if f['xsp'] else ''}" if f.get("strike") else ""
    e = date.fromisoformat(f["expiry"])
    return f"{'🟢' if f['side'] == 'CALL' else '🔴'} {f['side']}{k} — انتهاء {e:%m/%d}"


def status(f, ns, now):
    points = (ns.price - f["entry"]) * (1 if f["side"] == "CALL" else -1)
    agree, against, _ = reading(f, ns)
    if efficiency(ns) < 0.2:
        state = "🌀 تذبذب"
    elif agree >= 3 and against <= 1:
        state = "✅ الاتجاه معك"
    elif against >= 3:
        state = "⛔ الاتجاه ضدك"
    else:
        state = "⚠️ مختلط"
    return "\n".join([title(f), f"SPX {ns.price:,.1f} ({points:+.1f} من بداية المتابعة)",
                      f"{state} | معك {agree} وضدك {against}"] + contract_lines(f, ns, now))


def start(data, chat, req, ns, now):
    expiry, note = expiry_for(req["day"], now)
    side, strike = req["side"], req["strike"]
    xsp = bool(strike and strike < 2000)
    if xsp:
        strike *= 10
    if strike and abs(strike / ns.price - 1) > 0.1:
        return f"⚠️ السترايك بعيد جداً عن SPX الآن ({ns.price:,.0f}). تأكد من الرقم وأعد الإرسال."
    ups, downs = ask.levels(ns)
    call = side == "CALL"
    ahead, behind = (ups, downs) if call else (downs, ups)
    buf = ask.stop_distance(ns)
    stop = behind[0][1] - buf if call else behind[0][1] + buf
    risk = abs(ns.price - stop)
    far = [v for _, v in ahead if abs(v - ns.price) >= risk]
    while len(far) < 2:
        base = far[-1] if far else ns.price
        far.append(base + risk if call else base - risk)
    f = {"side": side, "strike": strike, "xsp": xsp, "expiry": expiry.isoformat(), "entry": ns.price,
         "since": now.timestamp(), "best": ns.price, "t1": far[0], "t2": far[1], "stop": stop,
         "sent": now.timestamp(), "done": [], "res": ups[0][1], "sup": downs[0][1]}
    data[chat] = f
    out = ["👁 بدأت المتابعة", status(f, ns, now), "",
           f"هدف 1: {far[0]:,.1f} | هدف 2: {far[1]:,.1f} | مستوى الخروج: {stop:,.1f}",
           "أنبهك فوراً إذا انكسر دعم أو مقاومة أو انعكس الاتجاه، وتحديث كل 5 دقايق.",
           "لإيقافها أرسل: طلعت"]
    if note:
        out.insert(1, note)
    return "\n".join(out)


def handle(data, chat, text, get_ns, send, now):
    """يرجع True إذا الرسالة من أوامر المتابعة."""
    cmd = parse(text)
    if not cmd:
        return False
    kind, req = cmd
    if kind == "stop":
        send("تم، وقفت المتابعة." if data.pop(chat, None) else "ما عندك عقد أتابعه.", chat)
    elif kind == "status" and chat not in data:
        send("ما عندك عقد أتابعه. أرسل مثلاً: متابعة كول 7120", chat)
    else:
        ns = get_ns()
        if not ns or (kind == "open" and ns.stale):
            send("⏸️ السوق مقفل أو البيانات متأخرة، ما أقدر أبدأ المتابعة الحين. أرسلها بعد ما يفتح.", chat)
        elif kind == "status":
            send(status(data[chat], ns, now), chat)
        else:
            send(start(data, chat, req, ns, now), chat)
    save(data)
    return True


def check(data, ns, send, now):
    """يُستدعى كل دورة: يرسل التنبيهات للعقود المتابعة."""
    for chat, f in list(data.items()):
        expiry = date.fromisoformat(f["expiry"])
        if now.date() > expiry or (now.date() == expiry and now.time() >= dtime(16, 0)):
            send(f"🏁 انتهى العقد، وقفت المتابعة.\n{title(f)}", chat)
            del data[chat]
            continue
        if not ns or ns.stale:
            continue
        for msg in alerts(f, ns, now):
            send(f"{msg}\n\n{status(f, ns, now)}", chat)
            f["sent"] = now.timestamp()
        if now.timestamp() - f["sent"] >= STATUS_EVERY:
            send("🕒 تحديث\n" + status(f, ns, now), chat)
            f["sent"] = now.timestamp()
    save(data)


def alerts(f, ns, now):
    call = f["side"] == "CALL"
    sg = 1 if call else -1
    out, done, ts = [], f["done"], now.timestamp()
    atr = ns.atr5
    bars = [c for c in ns.closed if c.t.timestamp() >= f["since"]]   # شموع بعد بداية المتابعة
    reach = [c.h if call else c.l for c in bars] + [ns.price, f["best"]]
    worst = [c.l if call else c.h for c in bars] + [ns.price]
    best = max(reach) if call else min(reach)

    if "stop" not in done and ((min(worst) <= f["stop"]) if call else (max(worst) >= f["stop"])):
        done.append("stop")
        out.append(f"❌ وصل مستوى الخروج {f['stop']:,.1f}")
    for key, name in (("t1", "الهدف الأول"), ("t2", "الهدف الثاني")):
        if key not in done and (best - f[key]) * sg >= 0:
            done.append(key)
            out.append(f"✅ وصل {name} {f[key]:,.1f}")

    # كسر دعم أو مقاومة: على السعر الحالي بدون انتظار إغلاق الشمعة
    buf = max(1.0, 0.25 * atr)
    res, sup = f.get("res"), f.get("sup")
    up = res is not None and ns.price > res + buf
    down = sup is not None and ns.price < sup - buf
    if up or down:
        mine = up == call
        out.append(f"⚡ {'اختراق مقاومة' if up else 'كسر دعم'} {res if up else sup:,.1f} — "
                   + ("لصالحك" if mine else "ضدك، انتبه"))
    if up or down or res is None:
        ups, downs = ask.levels(ns)
        f["res"], f["sup"] = ups[0][1], downs[0][1]

    # الانعكاس
    agree, against, broke = reading(f, ns)
    if (against >= 3 and agree <= 1) or (broke and against >= agree):
        if not f.get("reversed"):
            f["reversed"] = True
            out.append("🔄 انعكاس ضدك" + (" (كسر آخر 30 دقيقة)" if broke else "") + " — فكر بالخروج")
    elif f.get("reversed") and agree >= 3:
        f["reversed"] = False
        out.append("↩️ الاتجاه رجع معك")

    if efficiency(ns) < 0.2 and ts - f.get("chop_t", 0) >= CHOP_EVERY and ts - f["since"] >= 600:
        f["chop_t"] = ts
        out.append("🌀 تذبذب: السعر يروح ويرجع بآخر ساعة، والوقت يأكل قيمة العقد")

    gain, back = (best - f["entry"]) * sg, (best - ns.price) * sg
    if gain >= 2 * atr and back >= max(2 * atr, 0.5 * gain) and f.get("weak_at") != best:
        f["weak_at"] = best
        out.append(f"📉 الحركة ضعفت: رجع {back:.1f} نقطة من أفضل سعر {best:,.1f}")
    f["best"] = best

    if "late" not in done and f["expiry"] == now.date().isoformat() and dtime(15, 0) <= now.time():
        done.append("late")
        out.append("⏰ آخر ساعة على انتهاء العقد: الذوبان سريع جداً")
    return out
