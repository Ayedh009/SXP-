"""بوت الليل: سيناريو SPX من عقود ES الآجلة، ومتابعة صفقتك حتى الصبح.

الأوامر: كول / بوت / تحليل — دخلت كول / دخلت بوت — طلعت
يشتغل من 4:40 العصر إلى 8:55 الصبح بتوقيت نيويورك، وبعدها يستلم بوت SPX.
"""
import json
import os
import statistics
import time
from datetime import datetime, timedelta, time as dtime
from types import SimpleNamespace

import requests

import ask
import sessions
import spx_bot as s

s.SYSTEM_TAG = "🌙 نظام الليل (SPX)"
STATE = "night_state.json"
START, END = dtime(16, 40), dtime(8, 55)
MAX_RUN = timedelta(minutes=335)
api = s.Yahoo()
STATS = {}          # تتحمل مرة وحدة عند التشغيل


def in_window(now):
    t, d = now.time(), now.weekday()          # الاثنين 0 ... الأحد 6
    evening = t >= (dtime(18, 0) if d == 6 else START) and d in (6, 0, 1, 2, 3)
    morning = t < END and d <= 4
    return evening or morning


def in_rth(t):
    return dtime(9, 30) <= t.time() < dtime(16, 0)


def snapshot():
    now = datetime.now(s.NY)
    spx = [c for c in api.candles("^GSPC", "MINUTE_5", 1000) if in_rth(c.t)]
    es = api.candles("ES=F", "MINUTE_5", 2000)
    hours = api.candles("ES=F", "HOUR", 200)
    if not spx or not es:
        return None
    # فرق ES عن SPX من آخر ساعة مشتركة بينهم
    cash = {c.t: c.c for c in spx}
    basis = statistics.median([c.c - cash[c.t] for c in es if c.t in cash][-12:] or [0])

    def shift(c):
        return s.Candle(c.t, c.o - basis, c.h - basis, c.l - basis, c.c - basis, c.v)

    es, hours = [shift(c) for c in es], [shift(c) for c in hours]
    last_day = spx[-1].t.date()
    prev = [c for c in spx if c.t.date() == last_day]
    since = datetime.combine(last_day, dtime(16, 0), s.NY)
    night = [c for c in es if c.t >= since]
    closed = [c for c in es if c.t + timedelta(minutes=5) <= now]
    if len(night) < 3 or len(closed) < 30:
        return None

    ns = SimpleNamespace()
    ns.now, ns.night, ns.closed, ns.today = now, night, closed, night
    ns.day, ns.last_bar, ns.price = night[-1].t.date(), night[-1], night[-1].c
    ns.data_age = max((now - night[-1].t).total_seconds() / 60.0, 0.0)
    ns.stale = ns.data_age > 20
    ns.atr5 = s.atr(closed[-60:]) or 0.5
    ns.atr1h = s.atr(hours[-30:]) or ns.atr5 * 3
    ns.day_high, ns.day_low = max(c.h for c in night), min(c.l for c in night)
    ns.mid = (ns.day_high + ns.day_low) / 2
    high, low, close = max(c.h for c in prev), min(c.l for c in prev), prev[-1].c
    ns.prev_high, ns.prev_low, ns.prev_close = high, low, close
    ns.pivot = (high + low + close) / 3
    ns.r1, ns.s1 = 2 * ns.pivot - low, 2 * ns.pivot - high
    ctrl, ns.vwap = s.control_series(night)
    ns.control = ctrl[-1]
    ns.bias1h, ns.ctx = s.htf_bias(hours), None
    ns.zones = s.find_obs(closed[-300:], ns.atr5) + s.find_fvgs(closed[-300:], ns.atr5)
    return ns


def forecast(ns):
    """تقدير الافتتاح = سعر العقود الآجلة الحين. والاتجاه من قراءة اللحظة."""
    change = ns.price - ns.prev_close
    v = ask.votes(ns)
    up, down = sum(x > 0 for _, x in v), sum(x < 0 for _, x in v)
    trend = "صاعد 🟢" if up >= 3 and down <= 1 else "هابط 🔴" if down >= 3 and up <= 1 else "مختلط ⚪"
    out = [f"🔮 الافتتاح المتوقع: {ns.price:,.0f} ({change:+.0f} نقطة عن إغلاق أمس)"]
    err = sessions.open_error(STATS, ns.now.time()) if STATS else None
    if err:
        out.append(f"    8 من 10 ليالي الفرق أقل من {ns.price * err[1] / 100:,.0f} نقطة")
    out.append(f"الاتجاه اللحظي: {trend}")
    month, dom = ns.now.month, ns.now.day
    if month % 3 == 0 and 8 <= dom <= 22:
        out.append("⚠️ أسبوع تبديل عقد ES، قارن الرقم بمنصتك")
    return out


def session_alerts(state, now):
    """تنبيه مرة وحدة عند فتح طوكيو ولندن وقبل افتتاح أمريكا."""
    day = sessions.trade_date(now)
    marks = [("tokyo", "🇯🇵 فتحت طوكيو", sessions.tokyo_open(day), "asia"),
             ("london", "🇬🇧 فتحت لندن", sessions.london_open(day), "london"),
             ("us", "🇺🇸 قبل افتتاح أمريكا", datetime.combine(day, dtime(8, 40), s.NY), "pre")]
    for key, title, at, part in marks:
        tag = f"{day}-{key}"
        if tag in state.setdefault("sent", []) or not at <= now < at + timedelta(minutes=14):
            continue
        ns = snapshot()
        if not ns or ns.stale:
            continue
        lines = [f"{title} ({at.astimezone(s.LOCAL):%H:%M} بتوقيتك)",
                 f"SPX تقريباً: {ns.price:,.1f} | مدى الليل {ns.day_low:,.0f} – {ns.day_high:,.0f}"]
        lines += forecast(ns)
        usual = sessions.session_line(STATS, part, ns.price)
        if usual:
            lines.append(usual)
        if key == "london" and STATS.get("london_follows"):
            lines.append(f"لندن تكمل اتجاه طوكيو {STATS['london_follows']:.0f}% من الليالي")
        if key == "us" and STATS.get("day_follows"):
            lines.append(f"النهار يكمل اتجاه الليل {STATS['day_follows']:.0f}% من الأيام")
        s.tg_send("\n".join(lines))
        state["sent"] = state["sent"][-20:] + [tag]


def load():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"offset": 0, "trades": {}}


def save(state):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def open_trade(state, chat, side, ns):
    """تتبع صفقتك: هدفين قدامك ووقف خلف أقرب مستوى."""
    ups, downs = ask.levels(ns)
    call = side == "CALL"
    ahead, behind = (ups, downs) if call else (downs, ups)
    buf = ask.stop_distance(ns)
    stop = behind[0][1] - buf if call else behind[0][1] + buf
    # الهدف لازم يكون أبعد من الوقف، ما نحط هدف على بعد نقطة
    risk = abs(ns.price - stop)
    far = [v for _, v in ahead if abs(v - ns.price) >= risk]
    while len(far) < 2:
        base = far[-1] if far else ns.price
        far.append(base + risk if call else base - risk)
    t1, t2 = far[0], far[1]
    state["trades"][chat] = {"side": side, "entry": ns.price, "t1": t1, "t2": t2,
                             "stop": stop, "hit1": False, "since": ns.now.timestamp()}
    s.tg_send(f"👁 أتابع {side} من {ns.price:,.1f}\n"
              f"هدف 1: {t1:,.1f}\nهدف 2: {t2:,.1f}\nالوقف: {stop:,.1f}\n"
              f"أنبهك إذا وصل واحد منها. إذا طلعت أرسل: طلعت", chat)


def follow(state, ns):
    for chat, tr in list(state["trades"].items()):
        call = tr["side"] == "CALL"
        bars = [c for c in ns.night if c.t.timestamp() >= tr["since"]]   # شموع بعد دخولك فقط
        highs = [c.h for c in bars] + [ns.price]
        lows = [c.l for c in bars] + [ns.price]
        best = max(highs) if call else min(lows)
        worst = min(lows) if call else max(highs)
        points = (ns.price - tr["entry"]) * (1 if call else -1)
        now_line = f"SPX الآن {ns.price:,.1f} ({points:+.1f} نقطة من دخولك)"
        if (worst <= tr["stop"]) if call else (worst >= tr["stop"]):
            s.tg_send(f"❌ {tr['side']} وصل الوقف {tr['stop']:,.1f}\n{now_line}", chat)
            del state["trades"][chat]
        elif (best >= tr["t2"]) if call else (best <= tr["t2"]):
            s.tg_send(f"✅✅ {tr['side']} وصل الهدف الثاني {tr['t2']:,.1f}\n{now_line}", chat)
            del state["trades"][chat]
        elif not tr["hit1"] and ((best >= tr["t1"]) if call else (best <= tr["t1"])):
            tr["hit1"] = True
            s.tg_send(f"✅ {tr['side']} وصل الهدف الأول {tr['t1']:,.1f}\n{now_line}", chat)


def handle(state, message):
    chat = str(message.get("chat", {}).get("id", ""))
    text = (message.get("text") or "").strip()
    if chat not in s.TG_CHATS or time.time() - message.get("date", 0) > 600:
        return
    entered = ask.parse(text[5:]) if text.startswith("دخلت ") else None
    want = ask.parse(text)
    if text in ("طلعت", "/exit"):
        done = state["trades"].pop(chat, None)
        s.tg_send("تم، وقفت المتابعة." if done else "ما عندك صفقة أتابعها.", chat)
        return
    ahead = text in ("افتتاح", "توقع", "/open")
    if not want and not ahead and entered not in ("CALL", "PUT"):
        return
    ns = snapshot()
    if not ns:
        s.tg_send("⏸️ ما فيه بيانات كافية للعقود الآجلة الحين (ممكن السوق مقفل).", chat)
    elif ahead:
        s.tg_send("\n".join(forecast(ns)), chat if chat.startswith("-") else None)
    elif entered in ("CALL", "PUT"):
        if ns.stale:
            s.tg_send("⏸️ البيانات قديمة، ما أقدر أتابع صفقة الحين.", chat)
        else:
            open_trade(state, chat, entered, ns)
    else:
        note = "\n".join(["🌙 الأسعار من عقود ES محولة إلى SPX (تقريبية)"] + forecast(ns)) + "\n\n"
        s.tg_send(note + ask.answer(ns, want, ns.now), chat if chat.startswith("-") else None)


def main():
    now = datetime.now(s.NY)
    test = os.getenv("TEST_MINUTES")
    if not test and not in_window(now):
        print("خارج وقت الليل")
        return
    until = now + (timedelta(minutes=int(test)) if test else MAX_RUN)
    state, checked, alerted = load(), 0.0, 0.0
    try:
        STATS.update(sessions.load())
    except Exception as e:                      # بدون إحصائيات يكمل البوت
        print("stats error:", type(e).__name__)
    if test:
        s.tg_send("✅ بوت الليل يعمل الآن. أرسل: تحليل")
    while datetime.now(s.NY) < until and (test or in_window(datetime.now(s.NY))):
        try:
            r = requests.get(f"https://api.telegram.org/bot{s.TG_TOKEN}/getUpdates",
                             params={"offset": state["offset"], "timeout": 25}, timeout=40).json()
            for update in r.get("result", []):
                state["offset"] = update["update_id"] + 1
                handle(state, update.get("message") or {})
            if state["trades"] and time.time() - checked > 60:
                checked = time.time()
                ns = snapshot()
                if ns and not ns.stale:
                    follow(state, ns)
            if time.time() - alerted > 60:
                alerted = time.time()
                session_alerts(state, datetime.now(s.NY))
            save(state)
            if not r.get("ok", True):       # بوت ثاني يقرأ الرسائل بنفس الوقت
                time.sleep(20)
        except Exception as e:
            print("error:", type(e).__name__)
            time.sleep(10)
    if not test and not in_window(datetime.now(s.NY)) and state["trades"]:
        for chat in state["trades"]:
            s.tg_send("🌅 انتهت متابعة الليل. صفقتك ما وصلت هدف ولا وقف، راقبها بنفسك.", chat)
        state["trades"] = {}
        save(state)


if __name__ == "__main__":
    main()
