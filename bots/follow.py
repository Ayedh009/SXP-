"""متابعة عقدك: اتجاه معاكس، تذبذب يحرق القيمة، ضعف الحركة.

الأوامر:
  متابعة كول 7120        (التاريخ اختياري: 12/14 ، وسعر شرائك اختياري: بسعر 3.5)
  7120 c   أو   7120p 12/14
  دخلت كول / دخلت بوت
  دخلت كول 7110   (يسألك بكم اشتريت، وبعد ردك يبدأ المتابعة)
  متابعة          (حالة كل العقود)
  طلعت            (مع أكثر من عقد: رد على رسالته، أو طلعت 7120 ، أو طلعت الكل)

كل عقد له متابعة مستقلة، ورسائله ترد على رسالة طلبك.
"""
import json
import math
import re
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import ask

FILE = "follow.json"
LOCAL = ZoneInfo("America/Chicago")
STATUS_EVERY = 5 * 60
CHOP_EVERY = 30 * 60
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
SIDES = {"كول": "CALL", "call": "CALL", "c": "CALL", "بوت": "PUT", "put": "PUT", "p": "PUT"}
SIDE_RE = r"(كول|بوت|call|put|c|p)"
STOP_RE = (r"(?:طلعت|/exit|وقف المتابعة|وقف المتابعه|الغاء المتابعة|إلغاء المتابعة)"
           r"( الكل| كل)?(?: (كول|بوت|call|put|c|p))?(?: ?(\d{3,5}))?(?: ?(كول|بوت|call|put|c|p))?")
FOLLOW_RE = r"(?<!\S)(متابعة|متابعه|تابع|follow)(?!\S)"
PENDING = {}                 # المحادثة -> طلب "دخلت" ينتظر سعر الشراء
PENDING_FOR = 10 * 60
NO_PRICE = {"تخطي", "بدون", "بدون سعر", "ما ادري", "ما أدري", "مدري"}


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
    m = re.fullmatch(STOP_RE, t)
    if m:
        side = m[2] or m[4]
        return "stop", {"all": bool(m[1]), "side": SIDES[side] if side else None,
                        "strike": int(m[3]) if m[3] else None}
    if t in ("متابعة", "متابعه", "/follow"):
        return "status", None
    paid = None
    m = re.search(r"(?:بسعر|سعر|@) ?(\d+(?:\.\d+)?)", t)
    if m:
        paid = float(m[1])
        t = " ".join((t[:m.start()] + " " + t[m.end():]).split())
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
    return "open", {"side": side, "strike": strike, "day": day, "paid": paid, "entered": entered}


def price_reply(text):
    """رد على سؤال السعر. يرجع (فهمناه، السعر أو None إذا تخطى)."""
    t = " ".join((text or "").translate(DIGITS).lower().split()).strip(" .!؟?،$")
    if t in NO_PRICE:
        return True, None
    m = re.fullmatch(r"(?:بسعر |سعر |ب ?|@ ?)?\$? ?(\d+(?:\.\d+)?) ?(?:\$|دولار)?", t)
    if not m or not float(m[1]):
        return False, None
    value = float(m[1])
    return True, value / 100 if value >= 100 else value     # 350 معناها 350$ يعني 3.50


def ask_price(chat, req, ns, now, msg_id):
    """يحفظ الطلب ويرجع سؤال السعر، أو رسالة خطأ."""
    strike, side = req["strike"], req["side"]
    xsp = strike < 2000
    full = strike * 10 if xsp else strike
    if abs(full / ns.price - 1) > 0.1:
        return f"⚠️ السترايك بعيد جداً عن SPX الآن ({ns.price:,.0f}). تأكد من الرقم وأعد الإرسال."
    expiry, note = expiry_for(req["day"], now)
    value = model_value({"strike": full, "side": side, "xsp": xsp, "expiry": expiry.isoformat()},
                        ns.price, ns, now)
    PENDING[chat] = {"req": req, "msg": msg_id, "t": now.timestamp()}
    out = [f"✍️ سجلت دخولك: {side} {strike}{' XSP' if xsp else ''} — انتهاء {expiry:%m/%d}",
           f"SPX الآن {ns.price:,.1f} | قيمة العقد التقديرية ≈ {value:,.0f}$",
           "", "كم سعر شرائك؟ اكتب الرقم بس (مثل 3.5)، أو اكتب: تخطي"]
    if note:
        out.insert(1, note)
    return "\n".join(out)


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


def model_value(f, spot, ns, now):
    """قيمة العقد التقديرية بالدولار."""
    mins = minutes_left(date.fromisoformat(f["expiry"]), now)
    vix = getattr(ns, "vix", None) or f.get("vix") or 16.0
    return premium(spot, f["strike"], f["side"], vix, mins) * (10 if f["xsp"] else 100)


def money(f, spot, ns, now):
    """(التكلفة، القيمة الحين). إذا كتبت سعر شرائك نضيف عليه تغير القيمة التقديرية."""
    value = model_value(f, spot, ns, now)
    if f.get("v0") is None:            # متابعة بدأت قبل إضافة الربح
        f["v0"] = model_value(f, f["entry"], ns, now)
    if f.get("paid") is None:
        return f.get("v0"), value
    cost = f["paid"] * 100
    if minutes_left(date.fromisoformat(f["expiry"]), now) <= 0:
        return cost, value
    return cost, max(cost + value - f["v0"], 0.0)


def pl_line(f, cost, value):
    if not cost:
        return []
    diff = value - cost
    base = "شرائك" if f.get("paid") is not None else "البداية ≈"
    mark = "🟩 ربح" if diff >= 0 else "🟥 خسارة"
    return [f"{mark} تقديري {abs(diff):,.0f}$ ({diff / cost * 100:+.0f}%) | {base} {cost:,.0f}$"]


def move_line(f, spot):
    """للتقرير: من وين بدأ السعر ووين وصل."""
    move = spot - f["entry"]
    mine = move * (1 if f["side"] == "CALL" else -1)
    tag = "لصالحك" if mine > 0 else "ضدك" if mine < 0 else "ثابت"
    return f"SPX: من {f['entry']:,.1f} إلى {spot:,.1f} ({move:+.1f} نقطة، {tag})"


def contract_lines(f, ns, now):
    """قيمة العقد التقديرية، ذوبانها، والربح."""
    if not f.get("strike"):
        return []
    mins = minutes_left(date.fromisoformat(f["expiry"]), now)
    vix = getattr(ns, "vix", None) or 16.0
    mult = 10 if f["xsp"] else 100
    value = premium(ns.price, f["strike"], f["side"], vix, mins)
    lost = value - premium(ns.price, f["strike"], f["side"], vix, mins - 30)
    gap = (ns.price - f["strike"]) * (1 if f["side"] == "CALL" else -1)
    where = f"داخل السترايك بـ {gap:.1f}" if gap > 0 else f"يبعد عن السترايك {-gap:.1f} نقطة"
    cost, now_value = money(f, ns.price, ns, now)
    return [where, f"قيمة تقديرية ≈ {now_value:,.0f}$ | ذوبان لو وقف السعر ≈ {lost * mult:,.0f}$ كل 30 دقيقة"
            ] + pl_line(f, cost, now_value)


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
    agree, against, _ = reading(f, ns)
    if efficiency(ns) < 0.2:
        state = "🌀 تذبذب"
    elif agree >= 3 and against <= 1:
        state = "✅ الاتجاه معك"
    elif against >= 3:
        state = "⛔ الاتجاه ضدك"
    else:
        state = "⚠️ مختلط"
    points = (ns.price - f["entry"]) * (1 if f["side"] == "CALL" else -1)
    return "\n".join([title(f), f"SPX الآن {ns.price:,.1f} ({points:+.1f} من بداية المتابعة)",
                      f"{state} | معك {agree} وضدك {against}"] + contract_lines(f, ns, now))


def report(f, ns, now):
    """تقرير مختصر عند الخروج أو انتهاء العقد."""
    fresh = bool(ns and not ns.stale)
    spot = ns.price if fresh else f.get("last", f["entry"])
    sg = 1 if f["side"] == "CALL" else -1
    mins = int((now.timestamp() - f["since"]) // 60)
    start = datetime.fromtimestamp(f["since"], LOCAL)
    best = max((f.get("best", spot) - f["entry"]) * sg, (spot - f["entry"]) * sg, 0)
    worst = min((f.get("worst", spot) - f["entry"]) * sg, (spot - f["entry"]) * sg, 0)
    out = ["📋 تقرير الصفقة", title(f),
           f"المدة: {f'{mins // 60}س ' if mins >= 60 else ''}{mins % 60}د "
           f"({start:%H:%M} ← {now.astimezone(LOCAL):%H:%M} بتوقيتك)",
           move_line(f, spot),
           f"أفضل حركة معك: {best:+.1f} | أسوأ حركة ضدك: {worst:+.1f}"]
    if f.get("strike"):
        cost, value = money(f, spot, ns, now)
        out.append(f"القيمة: من {cost:,.0f}$ إلى {value:,.0f}$")
        out += pl_line(f, cost, value)
        if f.get("peak"):
            out.append(f"أعلى قيمة وصلها ≈ {max(f['peak'], value):,.0f}$")
    done = f.get("done", [])
    out.append(f"هدف 1 {'✅' if 't1' in done else '—'} | هدف 2 {'✅' if 't2' in done else '—'} | "
               f"مستوى الخروج {'❌ انكسر' if 'stop' in done else 'ما انكسر'}")
    if not fresh:
        out.append("⚠️ على آخر سعر معروف.")
    if f.get("strike"):
        out.append("الأرقام المالية تقديرية، الدقيق في منصتك.")
    return "\n".join(out)


def start(data, key, chat, req, ns, now):
    """يرجع (نص الرد، هل بدأت المتابعة)."""
    expiry, note = expiry_for(req["day"], now)
    side, strike = req["side"], req["strike"]
    xsp = bool(strike and strike < 2000)
    if xsp:
        strike *= 10
    if strike and abs(strike / ns.price - 1) > 0.1:
        return f"⚠️ السترايك بعيد جداً عن SPX الآن ({ns.price:,.0f}). تأكد من الرقم وأعد الإرسال.", False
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
    for k, old in list(data.items()):          # نفس العقد ما يتكرر
        if old.get("chat", k) == chat and (old["side"], old.get("strike"), old["expiry"]) == (
                side, strike, expiry.isoformat()):
            del data[k]
    f = {"chat": chat, "msg": None, "msgs": [], "side": side, "strike": strike, "xsp": xsp,
         "expiry": expiry.isoformat(), "entry": ns.price, "since": now.timestamp(), "best": ns.price,
         "worst": ns.price, "last": ns.price, "t1": far[0], "t2": far[1], "stop": stop,
         "sent": now.timestamp(), "done": [], "res": ups[0][1], "sup": downs[0][1],
         "paid": req.get("paid") if strike else None, "vix": getattr(ns, "vix", None)}
    data[key] = f
    out = ["👁 بدأت المتابعة", status(f, ns, now), "",
           f"هدف 1: {far[0]:,.1f} | هدف 2: {far[1]:,.1f} | مستوى الخروج: {stop:,.1f}"]
    if strike:
        f["v0"] = f["peak"] = model_value(f, ns.price, ns, now)
        if f["paid"] is not None:
            f["peak"] = f["paid"] * 100
        cost = money(f, ns.price, ns, now)[0]
        at = lambda level: money(f, level, ns, now)[1] - cost
        out.append(f"المتوقع لو وصل هدف 1: {at(far[0]):+,.0f}$ | لو وصل مستوى الخروج: {at(stop):+,.0f}$")
        if f["paid"] is None:
            out.append("اكتب سعر شرائك (مثل: بسعر 3.5) عشان يكون الحساب أدق.")
    out += ["أنبهك فوراً إذا انكسر دعم أو مقاومة أو انعكس الاتجاه، وتحديث كل 5 دقايق.",
            "لإيقافها رد على هذي الرسالة بكلمة: طلعت"]
    if note:
        out.insert(1, note)
    return "\n".join(out), True


def _mine(data, chat):
    return {k: f for k, f in data.items() if f.get("chat", k) == chat}


def _post(f, text, send):
    """يرسل رداً على رسالة الطلب ويحفظ رقم رسالتنا حتى تقدر ترد عليها."""
    mid = send(text, f["chat"], f.get("msg"))
    if mid:
        f["msgs"] = f.get("msgs", [])[-40:] + [mid]


def _pick(mine, req, reply_to):
    """أي عقد تقصد بكلمة طلعت."""
    if reply_to:
        hit = [k for k, f in mine.items() if reply_to == f.get("msg") or reply_to in f.get("msgs", [])]
        if hit:
            return hit
    if req["all"]:
        return list(mine)
    out = []
    for k, f in mine.items():
        strikes = {f.get("strike"), f["strike"] // 10 if f.get("xsp") else None}
        if (not req["side"] or f["side"] == req["side"]) and (not req["strike"] or req["strike"] in strikes):
            out.append(k)
    return out


def handle(data, chat, text, get_ns, send, now, msg_id=None, reply_to=None):
    """يرجع True إذا الرسالة من أوامر المتابعة."""
    wait = PENDING.get(chat)
    if wait and now.timestamp() - wait["t"] > PENDING_FOR:
        wait = PENDING.pop(chat) and None
    if wait:
        ok, paid = price_reply(text)
        if ok:
            ns = get_ns()
            if not ns or ns.stale:
                send("⏸️ البيانات متأخرة الحين، أرسل السعر مرة ثانية بعد دقيقة.", chat, msg_id)
                return True
            del PENDING[chat]
            for k, f in data.items():
                f.setdefault("chat", k)
            key = f"{chat}:{wait['msg'] or now.timestamp()}"
            out, started = start(data, key, chat, dict(wait["req"], paid=paid), ns, now)
            if started:
                data[key]["msg"] = wait["msg"]
                _post(data[key], out, send)
                save(data)
            else:
                send(out, chat, msg_id)
            return True
    cmd = parse(text)
    if not cmd:
        return False
    kind, req = cmd
    had_pending = PENDING.pop(chat, None)          # أمر جديد يلغي سؤال السعر القديم
    if kind == "stop" and had_pending and not _mine(data, chat):
        send("تم، ألغيت طلب الدخول.", chat, msg_id)
        return True
    for k, f in data.items():          # ملفات قديمة: المفتاح كان رقم المحادثة
        f.setdefault("chat", k)
    mine = _mine(data, chat)
    if kind == "stop":
        hit = _pick(mine, req, reply_to)
        if not hit:
            send("ما عندك عقد أتابعه بهذا الوصف." if mine else "ما عندك عقد أتابعه.", chat, msg_id)
        elif len(hit) > 1 and not req["all"]:
            send("عندك أكثر من عقد:\n" + "\n".join(title(mine[k]) for k in hit)
                 + "\n\nرد على رسالة العقد بكلمة طلعت، أو أرسل: طلعت 7120 ، أو: طلعت الكل", chat, msg_id)
        else:
            ns = get_ns()
            for k in hit:
                f = data.pop(k)
                send("تم، وقفت المتابعة.\n\n" + report(f, ns, now), chat, f.get("msg") or msg_id)
    elif kind == "status" and not mine:
        send("ما عندك عقد أتابعه. أرسل مثلاً: متابعة كول 7120", chat, msg_id)
    else:
        ns = get_ns()
        if not ns or (kind == "open" and ns.stale):
            send("⏸️ السوق مقفل أو البيانات متأخرة، ما أقدر أبدأ المتابعة الحين. أرسلها بعد ما يفتح.",
                 chat, msg_id)
        elif kind == "open" and req["entered"] and req["strike"] and req["paid"] is None:
            send(ask_price(chat, req, ns, now, msg_id), chat, msg_id)
        elif kind == "status":
            for f in mine.values():
                _post(f, status(f, ns, now), send)
        else:
            key = f"{chat}:{msg_id or now.timestamp()}"
            text, ok = start(data, key, chat, req, ns, now)
            if ok:
                data[key]["msg"] = msg_id
                _post(data[key], text, send)
            else:
                send(text, chat, msg_id)
    save(data)
    return True


def check(data, ns, send, now):
    """يُستدعى كل دورة: يرسل التنبيهات للعقود المتابعة."""
    for key, f in list(data.items()):
        f.setdefault("chat", key)
        expiry = date.fromisoformat(f["expiry"])
        if now.date() > expiry or (now.date() == expiry and now.time() >= dtime(16, 0)):
            at_close = datetime.combine(expiry, dtime(16, 0), now.tzinfo)
            _post(f, "🏁 انتهى العقد، وقفت المتابعة.\n\n" + report(f, None, at_close), send)
            del data[key]
            continue
        if not ns or ns.stale:
            continue
        msgs = alerts(f, ns, now)
        f["last"] = ns.price
        f["worst"] = (min if f["side"] == "CALL" else max)(f.get("worst", ns.price), ns.price)
        if f.get("strike"):
            f["peak"] = max(f.get("peak", 0), money(f, ns.price, ns, now)[1])
        for msg in msgs:
            _post(f, f"{msg}\n\n{status(f, ns, now)}", send)
            f["sent"] = now.timestamp()
        if now.timestamp() - f["sent"] >= STATUS_EVERY - 20:
            _post(f, "🕒 تحديث\n" + status(f, ns, now), send)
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
