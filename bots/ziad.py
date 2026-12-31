"""استراتيجية زياد: الإعدادات A و B و C و E من كورس Day Trading Mastery على SPX (تحت التجربة).

  A : ارتداد مع الترند لمنطقة فيبو 38.2-61.8% عند EMA20 أو VWAP، والزناد شمعة دقيقتين (9:45-11:30 نيويورك)
  B : اختراق نطاق أول 15 دقيقة بإغلاق 5د وفوليوم فوق المعتاد (9:45-11:00)
  C : اختراق كاذب لقمة/قاع أمس أو الأسبوع الماضي ثم رجوع (9:35-15:30)
  E : (تجربة) قطع خط VWAP بإغلاق 5د، والخروج بإغلاق عكسي (9:45-15:30، أقصاها 4 باليوم)

البيع (PUT) هو نفس منطق الشراء على شموع معكوسة (mirror) فالقواعد متطابقة.
ما يرسل إلا لقروب «استراتيجية زياد». الفوليوم من SPY، والنقاط على SPX مو سعر العقد.
"""
import csv
import json
import os
import threading
from datetime import time as dtime, timedelta
from types import SimpleNamespace

CHAT_FILE = "ziad_chat.json"      # خارج git لأن المستودع عام
STATE_FILE = "ziad_state.json"
LOG = "stats/ziad.csv"
FIELDS = ["date", "time", "setup", "side", "entry", "stop", "t1", "t2", "event", "exit", "points", "r"]
TAG = "🎓 استراتيجية زياد"

TICK = 0.25
MIN_RR = 1.5              # العائد للهدف الأول ÷ المخاطرة (قائمة ما قبل الدخول)
MAX_LOSSES = 2            # خسارتين في نفس الإعداد = نوقفه اليوم
A_HOURS = (dtime(9, 45), dtime(11, 30))
B_HOURS = (dtime(9, 45), dtime(11, 0))
C_HOURS = (dtime(9, 35), dtime(15, 30))
E_HOURS = (dtime(9, 45), dtime(15, 30))
E_MAX = 4                 # أقصى إشارات E باليوم
E_STOP_ATR = 2.0          # وقف الطوارئ
EOD = dtime(15, 55)
NAMES = {"A": "ارتداد مع الترند", "B": "اختراق الافتتاح", "C": "اختراق كاذب", "E": "خط VWAP (تجربة)"}
_lock = threading.Lock()


# ───────────── القروب ─────────────
def group():
    env = os.getenv("ZIAD_CHAT_ID", "").strip()
    if env:
        return env
    try:
        with open(CHAT_FILE, encoding="utf-8") as fh:
            return json.load(fh).get("chat")
    except (OSError, ValueError):
        return None


def register(message, owners):
    """رسالة من صاحب البوت في قروب اسمه فيه «زياد» (أو «هنا زياد») تسجل القروب. يرجع رقمه لو جديد."""
    chat = message.get("chat", {})
    if chat.get("type") not in ("group", "supergroup"):
        return None
    if str(message.get("from", {}).get("id", "")) not in owners:
        return None
    text = " ".join((message.get("text") or "").split())
    if text not in ("هنا زياد", "/ziad") and "زياد" not in chat.get("title", ""):
        return None
    cid = str(chat["id"])
    if cid in owners or cid == group():
        return None
    with open(CHAT_FILE, "w", encoding="utf-8") as fh:
        json.dump({"chat": cid}, fh)
    return cid


# ───────────── أدوات ─────────────
def bar(t, o, h, l, c, v=0.0):
    return SimpleNamespace(t=t, o=o, h=h, l=l, c=c, v=v)


def mirror(bars):
    return [bar(b.t, -b.o, -b.l, -b.h, -b.c, b.v) for b in bars]


def group_bars(bars, minutes):
    """يجمع الشموع لفريم أكبر من بداية الجلسة 9:30. يرجع المكتملة والجارية."""
    out, last = [], None
    for b in bars:
        key = (b.t.date(), (b.t.hour * 60 + b.t.minute - 570) // minutes)
        if key != last:
            out.append(bar(b.t, b.o, b.h, b.l, b.c, b.v))
            last = key
        else:
            x = out[-1]
            x.h, x.l, x.c, x.v = max(x.h, b.h), min(x.l, b.l), b.c, x.v + b.v
    return out


def closed_groups(bars, minutes, now):
    """المكتملة فقط."""
    return [b for b in group_bars(bars, minutes)
            if b.t - timedelta(minutes=(b.t.hour * 60 + b.t.minute - 570) % minutes) + timedelta(minutes=minutes) <= now]


def rth(bars):
    return [b for b in bars if dtime(9, 30) <= b.t.time() < dtime(16, 0)]


def ema(values, n):
    out, k = [], 2 / (n + 1)
    for v in values:
        out.append(v if not out else out[-1] + k * (v - out[-1]))
    return out


def atr(bars, n=14):
    tr = [b.h - b.l if i == 0 else max(b.h - b.l, abs(b.h - bars[i - 1].c), abs(b.l - bars[i - 1].c))
          for i, b in enumerate(bars)]
    tail = tr[-n:]
    return sum(tail) / len(tail) if tail else 0.0


def vwap(today, vol):
    num = den = 0.0
    for b in today:
        v = vol.get(b.t, 0.0)
        num += (b.h + b.l + b.c) / 3 * v
        den += v
    if den:
        return num / den
    return sum((b.h + b.l + b.c) / 3 for b in today) / len(today)


def swings(bars):
    highs = [b.h for i, b in enumerate(bars[1:-1], 1) if b.h > bars[i - 1].h and b.h >= bars[i + 1].h]
    lows = [b.l for i, b in enumerate(bars[1:-1], 1) if b.l < bars[i - 1].l and b.l <= bars[i + 1].l]
    return highs, lows


def rr_ok(entry, stop, t1):
    risk = entry - stop
    return risk > 0 and t1 - entry >= MIN_RR * risk


# ───────────── الإعدادات (منطق الشراء فقط) ─────────────
def setup_a(c5, today, two, vw):
    """c5: كل شموع 5د المغلقة، today: اليوم، two: شموع دقيقتين المغلقة اليوم."""
    if len(today) < 6 or len(two) < 3:
        return None
    highs, lows = swings(closed_groups(c5[-90:], 15, c5[-1].t + timedelta(minutes=5)))
    if len(highs) < 2 or len(lows) < 2 or highs[-1] <= highs[-2] or lows[-1] <= lows[-2]:
        return None
    closes = [b.c for b in c5[-120:]]
    e9, e20 = ema(closes, 9)[-1], ema(closes, 20)[-1]
    if e9 <= e20 or today[-1].c <= vw:
        return None
    window = today[-24:]
    hi = max(range(len(window)), key=lambda i: window[i].h)
    if hi == 0 or hi == len(window) - 1:
        return None                                   # ما فيه ارتداد للحين
    top = window[hi].h
    base = min(b.l for b in window[:hi + 1])
    leg, a = top - base, atr(c5)
    if leg < 2 * a:
        return None
    pull = min(b.l for b in window[hi + 1:])
    deep = top - 0.786 * leg
    if not (top - 0.618 * leg - TICK * 2 <= pull <= top - 0.382 * leg):
        return None
    if any(b.c < deep for b in window[hi + 1:]):
        return None
    if min(abs(pull - e20), abs(pull - vw)) > a:
        return None
    last, prev = two[-1], two[-2]
    if last.c <= prev.h or last.c <= last.o or last.t <= window[hi].t:
        return None
    entry, stop = last.c, min(pull - 2 * TICK, deep - TICK)
    t1, t2 = top, base + 1.272 * leg
    if entry - stop > 1.5 * a or not rr_ok(entry, stop, t1):
        return None
    return {"entry": entry, "stop": stop, "t1": t1, "t2": t2}


def setup_b(today, days, vw, vol, vol_norm, prev_high):
    """days: {تاريخ: شموع 5د} للأيام السابقة. vol_norm: متوسط فوليوم SPY لنفس الوقت."""
    if len(today) < 4 or today[0].t.time() != dtime(9, 30):
        return None
    opening = today[:3]
    hi, lo = max(b.h for b in opening), min(b.l for b in opening)
    height = hi - lo
    normal = [max(b.h for b in d[:3]) - min(b.l for b in d[:3]) for d in days.values() if len(d) >= 3]
    if normal and height > 1.5 * sum(normal) / len(normal):
        return None
    last = today[-1]
    if hi <= vw or last.c <= hi or any(b.c > hi for b in today[3:-1]):
        return None                                   # أول إغلاق فوق النطاق فقط
    if vol_norm and vol.get(last.t, 0.0) <= vol_norm:
        return None
    entry = last.c
    stop = max((hi + lo) / 2, last.l - TICK)
    if entry - stop < 2.0:                            # وقف ملاصق = نرجع لمنتصف النطاق
        stop = (hi + lo) / 2
    t1 = hi + height
    if prev_high is not None and 0 <= prev_high - entry < 2.0:
        return None
    if not rr_ok(entry, stop, t1):
        return None
    t2 = prev_high if prev_high is not None and prev_high > t1 else None
    return {"entry": entry, "stop": stop, "t1": t1, "t2": t2, "edge": hi}


def setup_c(c5, today, vw, levels):
    """levels: [(سعر، اسم)] قيعان ينكسرون كذباً ثم يرجع السعر فوقهم."""
    if len(today) < 2:
        return None
    last, a = today[-1], atr(c5)
    e20 = ema([b.c for b in c5[-120:]], 20)
    if vw - last.c > 3 * a and len(e20) > 5 and e20[-6] - e20[-1] > a:
        return None                                   # يوم ترند قوي ضدنا
    rng = last.h - last.l
    if rng <= 0 or (min(last.o, last.c) - last.l) / rng < 0.4:
        return None                                   # لازم ذيل رفض
    recent = today[-3:]
    before = today[:-3]
    for level, name in levels:
        if last.c <= level or min(b.l for b in recent) > level - 2 * TICK:
            continue
        if before and before[-1].c <= level:
            continue                                  # السعر أصلاً تحت المستوى من قبل، مو اختراق
        extreme = min(b.l for b in recent)
        entry, stop = last.c, extreme - 2 * TICK
        hi, lo = max(b.h for b in today), min(b.l for b in today)
        t1s = [x for x in (vw, (hi + lo) / 2) if rr_ok(entry, stop, x)]
        if not t1s:
            continue
        t1 = min(t1s)
        t2 = hi if hi > t1 + 1 else None
        return {"entry": entry, "stop": stop, "t1": t1, "t2": t2, "level": level, "name": name}
    return None


def vwaps(today, vol):
    return [vwap(today[:i + 1], vol) for i in range(len(today))]


def setup_e(c5, today, vol):
    """الشمعة قفلت فوق VWAP بعد ما كانت تحته. يتجاهل الخط المسطح اللي يقطعه السعر كثير."""
    if len(today) < 4:
        return None
    line = vwaps(today, vol)
    last, prev = today[-1], today[-2]
    if last.c <= line[-1] or prev.c > line[-2]:
        return None
    a = atr(c5)
    sides = [b.c > v for b, v in zip(today[-12:], line[-12:])]
    crosses = sum(x != y for x, y in zip(sides, sides[1:]))
    flat = len(line) > 6 and abs(line[-1] - line[-7]) < 0.25 * a
    if a <= 0 or (flat and crosses >= 3):
        return None
    return {"entry": last.c, "stop": last.c - E_STOP_ATR * a, "t1": None, "t2": None}


# ───────────── الرسائل ─────────────
def entry_text(tr):
    put = tr["side"] == "PUT"
    lines = [f"{'🔴' if put else '🟢'} إشارة {tr['setup']} — {NAMES[tr['setup']]}: {'بوت (PUT)' if put else 'كول (CALL)'}"]
    if tr.get("name"):
        lines.append(f"📍 المستوى: {tr['name']} {tr['level']:,.1f}")
    lines += [f"💵 الدخول {tr['entry']:,.1f}", f"🛑 الوقف {tr['stop']:,.1f}"]
    if tr["setup"] == "E":
        lines.append(f"🚪 الخروج: إغلاق 5د {'فوق' if put else 'تحت'} خط VWAP، أو آخر اليوم")
    else:
        lines.append(f"🎯 TP1 {tr['t1']:,.1f}")
    if tr.get("t2"):
        lines.append(f"🎯 TP2 {tr['t2']:,.1f}")
    lines.append(f"⚖️ المخاطرة {abs(tr['entry'] - tr['stop']):.1f} نقطة")
    lines.append("⚠️ تحت التجربة، وتأكد ما فيه خبر خلال 10 دقايق")
    return "\n".join(lines)


def follow(tr, bars, ema9=None, five=(), vol=None):
    """يطبق شموع الدقيقة بعد الدخول. يرجع (رسائل، انتهت؟)."""
    put = tr["side"] == "PUT"
    d = -1 if put else 1
    msgs = []

    def finish(event, price, title):
        move = (price - tr["entry"]) * d
        points = 0.5 * (tr["t1"] - tr["entry"]) * d + 0.5 * move if tr["hit1"] else move
        risk = abs(tr["entry"] - tr["stop"])
        tr.update(event=event, exit=round(price, 2), points=round(points, 1), r=round(points / risk, 2))
        msgs.append(f"{title}\nالإعداد {tr['setup']}: دخول {tr['entry']:,.1f} → خروج {price:,.1f}\n"
                    f"النتيجة: {points:+.1f} نقطة ({points / risk:+.1f}R)")
        return msgs, True

    for b in bars:
        if b.t <= tr["last"]:
            continue
        tr["last"] = b.t
        worst, best = (b.h, b.l) if put else (b.l, b.h)
        stop = tr["entry"] if tr["hit1"] else tr["stop"]
        if (worst - stop) * d <= 0:                    # الوقف أولاً
            if tr["hit1"]:
                return finish("be", stop, "⚪ رجع لسعر الدخول بعد الهدف الأول")
            return finish("stop", stop, "🛑 ضرب الوقف — اخرج")
        if tr["setup"] == "E":
            if b.t.time() >= EOD:
                return finish("eod", b.c, "🔔 قرب الإغلاق — اقفل الصفقة")
            continue
        if not tr["hit1"] and (best - tr["t1"]) * d >= 0:
            tr["hit1"] = True
            if not tr.get("t2") and tr["setup"] != "B":
                tr["hit1"] = False
                return finish("t1", tr["t1"], "🏁 وصل الهدف — اقفل")
            msgs.append(f"🎯 وصل TP1 {tr['t1']:,.1f}\nاقفل نصف الصفقة وانقل الوقف للدخول {tr['entry']:,.1f}")
        if tr.get("t2") and (best - tr["t2"]) * d >= 0:
            return finish("t2", tr["t2"], "🏁 وصل TP2 — اقفل الباقي")
        if b.t.time() >= EOD:
            return finish("eod", b.c, "🔔 قرب الإغلاق — اقفل الصفقة")
    if tr["setup"] == "E" and five:
        for b, line in zip(five, vwaps(list(five), vol or {})):
            if b.t + timedelta(minutes=5) > tr["opened"] and (b.c - line) * d < 0:
                return finish("cross", b.c, "↔️ قفل عكس خط VWAP — اخرج")
    if tr["setup"] == "B" and five and five[-1].t + timedelta(minutes=5) > tr["opened"]:
        if tr["hit1"] and ema9 is not None and (five[-1].c - ema9) * d < 0:
            return finish("trail", five[-1].c, "🏁 إغلاق 5د عكس EMA9 — اقفل الباقي")
        after = [b for b in five if b.t >= tr["opened"]]
        if not tr["hit1"] and len(after) >= 2 and all((b.c - tr["edge"]) * d < 0 for b in after[-2:]):
            return finish("back", after[-1].c, "↩️ رجع داخل نطاق الافتتاح بإغلاقين — اخرج")
    return msgs, False


# ───────────── التشغيل ─────────────
def load(path=STATE_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(state, path=STATE_FILE):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, default=str)


def _dates(tr):
    from datetime import datetime
    for k in ("opened", "last"):
        if isinstance(tr.get(k), str):
            tr[k] = datetime.fromisoformat(tr[k])
    return tr


def record(tr, path=None):
    path = path or LOG
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({**tr, "date": f"{tr['opened']:%Y-%m-%d}", "time": f"{tr['opened']:%H:%M}",
                    "entry": round(tr["entry"], 2), "stop": round(tr["stop"], 2),
                    "t1": round(tr["t1"], 2) if tr.get("t1") else "", "t2": round(tr["t2"], 2) if tr.get("t2") else ""})


def signals(state, now, c5, m1, vol, week):
    """يرجع قائمة الإشارات الجديدة. c5 و m1 شموع مغلقة، vol: {وقت: فوليوم SPY}، week: (قمة، قاع) الأسبوع الماضي."""
    today = [b for b in c5 if b.t.date() == now.date()]
    if not today or now - (today[-1].t + timedelta(minutes=5)) > timedelta(minutes=5):
        return []                                      # بيانات متأخرة
    days = {}
    for b in c5:
        if b.t.date() < now.date():
            days.setdefault(b.t.date(), []).append(b)
    prev = days[max(days)] if days else []
    ph = max((b.h for b in prev), default=None)
    pl = min((b.l for b in prev), default=None)
    same = [vol[b.t] for d in days.values() for b in d if b.t.time() == today[-1].t.time() and b.t in vol]
    norm = sum(same) / len(same) if same else 0
    vw = vwap(today, vol)
    two = closed_groups([b for b in m1 if b.t.date() == now.date()], 2, now)
    if two and now - (two[-1].t + timedelta(minutes=2)) > timedelta(minutes=4):
        two = []
    seen = state.setdefault("seen", [])
    out = []
    for side, d in (("CALL", 1), ("PUT", -1)):
        f = (lambda x: x) if d > 0 else mirror
        hist, day, small = f(c5), f(today), f(two)
        old = {k: f(v) for k, v in days.items()}
        levels = []
        if d > 0:
            levels = [(pl, "قاع أمس")] + ([(week[1], "قاع الأسبوع الماضي")] if week else [])
        else:
            levels = [(-ph if ph is not None else None, "قمة أمس")] + ([(-week[0], "قمة الأسبوع الماضي")] if week else [])
        levels = [x for x in levels if x[0] is not None]
        edge_prev = (ph if d > 0 else (-pl if pl is not None else None))
        found = []
        if A_HOURS[0] <= now.time() <= A_HOURS[1] and two:
            found.append(("A", setup_a(hist, day, small, vw * d), f"A{side}{two[-1].t.isoformat()}"))
        if B_HOURS[0] <= now.time() <= B_HOURS[1]:
            found.append(("B", setup_b(day, old, vw * d, vol, norm, edge_prev), f"B{side}{now.date()}"))
        if C_HOURS[0] <= now.time() <= C_HOURS[1]:
            x = setup_c(hist, day, vw * d, levels)
            found.append(("C", x, f"C{side}{x['name']}{now.date()}" if x else ""))
        if E_HOURS[0] <= now.time() <= E_HOURS[1]:
            # الفوليوم بنفس وقت الشمعة، فيصلح للشموع المعكوسة
            found.append(("E", setup_e(hist, day, vol), f"E{side}{today[-1].t.isoformat()}"))
        for setup, x, key in found:
            if not x or key in seen:
                continue
            trades = state.get("trades", [])
            if any(t["setup"] == setup and not t.get("event") for t in trades):
                continue                               # صفقة مفتوحة من نفس الإعداد
            if setup == "E":
                if sum(t["setup"] == "E" for t in trades) >= E_MAX:
                    continue
            elif sum(t["setup"] == setup and t.get("points", 0) < 0 for t in trades) >= MAX_LOSSES:
                continue
            seen.append(key)
            for k in ("entry", "stop", "t1", "t2", "edge", "level"):
                if x.get(k) is not None:
                    x[k] = x[k] * d
            x.update(setup=setup, side=side, opened=now, hit1=False,
                     last=now.replace(second=0, microsecond=0) - timedelta(seconds=1))
            state.setdefault("trades", []).append(x)
            out.append(x)
    return out


def step(state, now, c5, m1, vol, week, send):
    """دورة وحدة: تابع المفتوح ثم ابحث عن إشارة. send(text, reply_to) يرجع رقم الرسالة."""
    today = now.date().isoformat()
    if state.get("day") != today:
        state.clear()
        state["day"] = today
    five = [b for b in c5 if b.t.date() == now.date()]
    bars = [b for b in (m1 or c5) if b.t.date() == now.date()]
    e9 = ema([b.c for b in c5[-120:]], 9)[-1] if c5 else None
    for tr in state.get("trades", []):
        _dates(tr)
        if tr.get("event"):
            continue
        msgs, done = follow(tr, bars, e9, five, vol)
        for m in msgs:
            send(m, tr.get("mid"))
        if done:
            record(tr)
            if tr["points"] < 0:
                send(ADVICE_LOSS, tr.get("mid"))
    for tr in signals(state, now, c5, m1, vol, week):
        tr["mid"] = send(entry_text(tr), None)


def tick(api, ns, send):
    """يستدعيه بوت SPX كل دورة. send(text, chat, reply_to)."""
    chat = group()
    now = ns.now
    if not chat or now.weekday() >= 5 or not dtime(9, 20) <= now.time() <= dtime(16, 10):
        return
    with _lock:
        state = load()
        today = now.date().isoformat()
        if state.get("day") != today:
            state = {"day": today}
        if not state.get("morning") and now.time() <= dtime(9, 45):
            state["morning"] = bool(send(PLAN, chat, None))
        if ns.day == now.date():
            vol = {b.t: b.v for b in api.candles("SPY", "MINUTE_5", 500)}
            week = last_week(api.candles("^GSPC", "DAY", 30), now.date())
            c5 = rth([b for b in ns.c5 if b.t + timedelta(minutes=5) <= now])
            m1 = rth([b for b in ns.m1 if b.t + timedelta(minutes=1) <= now])
            step(state, now, c5, m1, vol, week, lambda t, r: send(t, chat, r))
        save(state)


def last_week(daily, today):
    start = today - timedelta(days=today.weekday())
    bars = [b for b in daily if start - timedelta(days=7) <= b.t.date() < start]
    return (max(b.h for b in bars), min(b.l for b in bars)) if bars else None


# ───────────── النصيحة والخطة (عند الطلب) ─────────────
ADVICE = [
    "حدد مبلغ خسارتك قبل الدخول. لو خسارته تضايقك فالحجم كبير.",
    "لا تبعد الوقف أبداً. حركه بس باتجاه ربحك.",
    "لا تعزز على صفقة خسرانة.",
    "فاتتك الحركة؟ لا تلاحقها، فيه فرصة ثانية.",
    "احكم على الاستراتيجية بعد 50-100 صفقة، مو بعد 3.",
    "قيّم نفسك بالتزامك بالقواعد، مو بربح اليوم.",
    "لا تتداول وأنت تعبان أو معصب.",
    "وقت الظهر السيولة ضعيفة، لا تدخل من الطفش.",
    "لا تكبر الحجم بعد سلسلة أرباح.",
]
ADVICE_LOSS = ("🧘 خسارة وحدة طبيعية. لا تدخل عشان تعوض، ولو خسرت مرتين ورا بعض خذ 15 دقيقة بعيد عن الشاشة.")

PLAN = """📋 خطة اليوم (بتوقيتك)
7:00-8:00 الأخبار وأوقاتها
8:00-8:20 علّم قمة وقاع أمس والأسبوع
8:30-8:45 راقب نطاق الافتتاح ولا تستعجل
8:45-10:30 أفضل وقت (A و B)
بعد 10:30 إشارات C فقط وبحذر
بعد الإغلاق: سجل كل صفقة ودرس واحد

🛡 المخاطرة
• 0.5% إلى 1% من الحساب للصفقة
• وقف اليوم: 3 خسائر ورا بعض أو -2R
• عقود 0DTE ممكن تروح قيمتها كاملة"""

CHECK = """✅ قبل الدخول
1) هل هي من إعداداتك (A أو B أو C أو E)؟
2) الفريم الأكبر معك؟
3) السعر عند مستوى مخطط له؟
4) شمعة الزناد أقفلت؟
5) وين وقفك بالضبط؟
6) الحجم داخل حدك؟
7) العائد للهدف الأول 1.5 ضعف المخاطرة أو أكثر؟
8) فيه خبر خلال 10 دقايق؟
9) باقي لك حد خسارة اليوم؟
10) أنت هادي، ولا تلاحق أو تعوض؟"""

HELP = """🎓 أوامر قروب زياد
نصيحة — نصيحة نفسية
خطة — خطة اليوم وإدارة المخاطر
قبل الدخول — قائمة التأكد
نتائج — سجل الإشارات"""


def stats_text(path=None):
    try:
        with open(path or LOG, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        rows = []
    if not rows:
        return "📒 ما فيه صفقات مكتملة للحين"

    def line(name, group_rows):
        if not group_rows:
            return f"{name}: —"
        pts = [float(r["points"]) for r in group_rows]
        total_r = sum(float(r["r"]) for r in group_rows)
        wins = sum(p > 0 for p in pts) / len(pts) * 100
        return f"{name}: {len(pts)} صفقة | رابحة {wins:.0f}% | {sum(pts):+.1f} نقطة | {total_r:+.1f}R"

    return "\n".join(["📒 نتائج استراتيجية زياد (نقاط SPX)", line("الكل", rows)]
                     + [line(f"{k} {NAMES[k]}", [r for r in rows if r["setup"] == k]) for k in "ABCE"])


def answer(text, count=0):
    """رد أوامر القروب، أو None لو الرسالة مو أمر."""
    t = " ".join((text or "").split())
    if t in ("نصيحة", "نصيحه"):
        return f"🧠 {ADVICE[count % len(ADVICE)]}"
    if t in ("خطة", "خطه", "خطة التداول", "خطه التداول"):
        return PLAN
    if t in ("قبل الدخول", "تشيك"):
        return CHECK
    if t in ("نتائج", "نتائج زياد"):
        return stats_text()
    if t in ("الأوامر", "الاوامر", "مساعدة", "مساعده", "/start", "/help"):
        return HELP
    return None
