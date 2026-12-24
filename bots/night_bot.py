"""بوت الليل: سيناريو SPX من عقود ES الآجلة، ومتابعة صفقتك حتى الصبح.

الأوامر: كول / بوت / تحليل — ملخص — نصيحتك — اسم الفريم — صانع — متابعة كول 7120 — دخلت كول / دخلت بوت — متابعة — طلعت
يشتغل من 4:40 العصر إلى 8:55 الصبح بتوقيت نيويورك، وبعدها يستلم بوت SPX.
"""
import json
import os
import re
import statistics
import time
import traceback
from datetime import datetime, timedelta, time as dtime
from types import SimpleNamespace

import requests

import ask
import channel
import chart
import clock
import dayplan
import digital
import night_trades
import flow
import follow
import gamma_feed
import gex
import help_text
import opening
import orderflow
import bigopt
import sweep
import liquidity
import madaa
import muhazzem
import waves
import reports
import sessions
import zones
import spx_bot as s

s.SYSTEM_TAG = "🌙 نظام الليل (SPX)"
clock.PRIMARY = "ES=F"      # سطر التوقيت آخر الرسالة من العقود الآجلة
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


def live_candles(interval="5m", seconds=86400):
    """عقد S&P 500 في Hyperliquid: شغال 24 ساعة وبدون تأخير."""
    now = int(time.time())
    r = requests.post("https://api.hyperliquid.xyz/info", timeout=15, json={
        "type": "candleSnapshot",
        "req": {"coin": "xyz:SP500", "interval": interval, "startTime": (now - seconds) * 1000,
                "endTime": now * 1000}})
    r.raise_for_status()
    return [s.Candle(datetime.fromtimestamp(x["t"] // 1000, s.NY), float(x["o"]), float(x["h"]),
                     float(x["l"]), float(x["c"]), float(x["v"])) for x in r.json()]


def merge_live(es, live, now):
    """يكمل آخر دقايق ES المتأخرة من المصدر اللحظي. يرجع None إذا المصدر ما ينفع."""
    es = [c for c in es if int(c.t.timestamp()) % 300 == 0]     # نشيل صف السعر غير المكتمل
    if len(es) < 20 or not live or now - live[-1].t > timedelta(minutes=10):
        return None
    cut = es[-3].t              # آخر شمعتين من ES ممكن تكون ناقصة
    by_t = {c.t: c for c in live}
    both = [(by_t[c.t], c) for c in es if c.t <= cut and c.t in by_t][-12:]
    if len(both) < 6:
        return None
    off = statistics.median(a.c - b.c for a, b in both)
    # بعد تبديل عقد ES يصير الفرق 60 إلى 70 نقطة وهذا طبيعي، المهم يكون ثابت
    if abs(off) > 150 or statistics.median(abs(a.c - b.c - off) for a, b in both) > 6:
        return None
    # فوليوم المصدر اللحظي صغير، نكبره لمقياس ES
    scale = sum(b.v for _, b in both) / (sum(a.v for a, _ in both) or 1)
    tail = [s.Candle(c.t, c.o - off, c.h - off, c.l - off, c.c - off, c.v * scale)
            for c in live if c.t > cut]
    return [c for c in es if c.t <= cut] + tail


CAL = {"adj": 0.0, "t": 0.0}      # معايرتك اليدوية للسعر اللحظي (أمر: معايرة 7345.5)
CAL_HOURS = 14                      # تنتهي بعدها لأن الفرق يتغير من يوم ليوم
CAL_RE = re.compile(r"^\s*معاير[ةه]\s*([\d,]+(?:\.\d+)?|الغاء|إلغاء)?\s*$")


def cal_adj():
    return CAL["adj"] if time.time() - CAL["t"] < CAL_HOURS * 3600 else 0.0


def calibrate(state, text):
    """يرجع رد أمر المعايرة، أو None لو النص مو أمر معايرة."""
    m = CAL_RE.match(text or "")
    if not m:
        return None
    arg = m.group(1)
    if not arg:
        return (f"الفرق المضاف الحين: {cal_adj():+.1f}\nأرسل: معايرة وبعدها السعر الصحيح عندك، مثال: معايرة 7345.5\n"
                "للإلغاء: معايرة الغاء")
    if arg in ("الغاء", "إلغاء", "0"):
        CAL.update(adj=0.0, t=0.0)
        state["cal"] = dict(CAL)
        return "✅ ألغيت المعايرة، رجع السعر مثل ما يحسبه البوت."
    ns = snapshot()
    if not ns or ns.stale:
        return "⏸️ ما فيه سعر لحظي الحين أعاير عليه."
    real = float(arg.replace(",", ""))
    adj = cal_adj() + real - ns.price
    if abs(adj) > 30:
        return f"⚠️ الفرق كبير ({real - ns.price:+.1f}). سعر البوت الحين {ns.price:,.2f}، تأكد من الرقم."
    CAL.update(adj=round(adj, 2), t=time.time())
    state["cal"] = dict(CAL)
    return (f"✅ تمت المعايرة: {ns.price:,.2f} ← {real:,.2f}\nأضيف {CAL['adj']:+.1f} على أسعار الليل لمدة {CAL_HOURS} ساعة.")


def snapshot():
    now = datetime.now(s.NY)
    spx = [c for c in api.candles("^GSPC", "MINUTE_5", 1000) if in_rth(c.t)]
    es = api.candles("ES=F", "MINUTE_5", 2000)
    hours = api.candles("ES=F", "HOUR", 200)
    if not spx or not es:
        return None
    try:
        merged = merge_live(es, live_candles(), now)
    except Exception as e:                     # يكمل على Yahoo المتأخر
        print("live source error:", type(e).__name__)
        merged = None
    if merged:
        es = merged
        start = es[-1].t.timestamp()
        clock.note("ES=F", start, min(time.time(), start + 300))
        clock.SOURCE = "Hyperliquid (لحظي، تقريبي)"
    else:
        clock.SOURCE = "Yahoo ES (متأخر)"
    # فرق ES عن SPX من آخر ساعة مشتركة بينهم
    cash = {c.t: c.c for c in spx}
    basis = statistics.median([c.c - cash[c.t] for c in es if c.t in cash][-12:] or [0])
    basis -= cal_adj()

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
    ns.m1 = minute_candles(closed, basis, now)
    try:                                        # لتقدير قيمة العقد
        ns.vix = api.candles("^VIX", "DAY", 3)[-1].c
    except Exception:
        ns.vix = None
    return ns


def minute_candles(five, basis, now):
    """شموع الدقيقة بنفس مقياس شموع الخمس: من المصدر اللحظي، وإلا من ES."""
    try:
        live = live_candles("1m", 8 * 3600)
        by_t = {c.t: c.c for c in live}
        diff = [by_t[c.t + timedelta(minutes=4)] - c.c for c in five[-24:]
                if c.t + timedelta(minutes=4) in by_t]
        if len(diff) >= 6 and now - live[-1].t <= timedelta(minutes=5):
            off = statistics.median(diff)
            return [s.Candle(c.t, c.o - off, c.h - off, c.l - off, c.c - off, c.v) for c in live]
        return [s.Candle(c.t, c.o - basis, c.h - basis, c.l - basis, c.c - basis, c.v)
                for c in api.candles("ES=F", "MINUTE", 600)]
    except Exception as e:
        print("1m error:", type(e).__name__)
        return []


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
        if key == "us":
            lines.append(night_trades.summary(state, datetime.combine(
                day - timedelta(days=1), dtime(16, 40), s.NY)))
        s.tg_send("\n".join(lines))
        state["sent"] = state["sent"][-20:] + [tag]


def load():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"offset": 0}


def save(state):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def handle(state, message):
    chat = str(message.get("chat", {}).get("id", ""))
    text = (message.get("text") or "").strip()
    new_group = bigopt.register(message, s.TG_CHATS)
    if new_group:
        s.tg_send("✅ رسايل العقود الكبيرة بتوصل هنا فقط.", new_group)
        return
    if chat not in s.TG_CHATS or time.time() - message.get("date", 0) > 600:
        return
    now = datetime.now(s.NY)
    if help_text.is_command(text):
        s.tg_send(help_text.TEXT, chat)
        return
    if muhazzem.wants(message):
        muhazzem.reply(message, api, snapshot(), state["follows"], s.tg_send, now)
        return
    if opening.is_command(text):
        s.tg_send(opening.answer(), chat)
        return
    if dayplan.parse(text):
        if dayplan.parse(text) == "stats":
            s.tg_send(dayplan.stats_text(), chat)
        else:
            ns = snapshot()
            dayplan.reply(api, now, s.TG_TOKEN, chat, s.tg_send, ns.price if ns else None, night=True)
        return
    if madaa.parse(text):
        cmd = madaa.parse(text)
        ns = snapshot() if cmd[0] == "show" else None
        s.tg_send(madaa.answer(api, ns, cmd), chat if chat.startswith("-") else None)
        return
    if waves.parse(text):
        cmd = waves.parse(text)
        ns = snapshot() if cmd == "show" else None
        s.tg_send(waves.answer(api, ns, cmd), chat if chat.startswith("-") else None)
        if cmd == "week":
            waves.send_week(api, chat if chat.startswith("-") else None, s.tg_send)
        if cmd == "show":
            waves.send_charts(api, ns, chat if chat.startswith("-") else None, s.tg_send)
        return
    if liquidity.is_command(text):
        ns = snapshot()
        s.tg_send(liquidity.handle(text, ns.price, now) if ns
                  else "⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
        return
    if chart.is_command(text) or digital.is_command(text):
        ns = snapshot()
        if not ns:
            s.tg_send("⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
        elif digital.is_command(text):
            s.tg_send(digital.message(ns), chat)
        elif not chart.send(ns, s.TG_TOKEN, chat, text, api):
            s.tg_send("⏸️ ما قدرت أرسم الحين.", chat)
        return
    reply = calibrate(state, text)
    if reply:
        s.tg_send(reply, chat)
        return
    if sweep.is_stats(text):
        s.tg_send(sweep.stats_text(), chat)
        return
    if gex.is_user_message(text):
        ns = None
        try:
            ns = snapshot()          # السعر اللحظي (Hyperliquid محوّل إلى SPX)
        except Exception as e:
            print("gex live price:", type(e).__name__)
        s.tg_send(gex.handle_user(text, live=ns.price if ns else None) or "⏸️ ما قدرت أقرأ رسالة الجاما، تأكد إنها كاملة (الكول والبوت والسعر).", chat)
        return
    if gex.is_command(text):
        try:
            s.tg_send(gex.report(tag=False)[0], chat)
        except Exception as e:
            s.tg_send(f"⏸️ ما قدرت أجلب الجاما الحين ({type(e).__name__})، أعد المحاولة بعد دقيقة.", chat)
        return
    if zones.is_command(text):
        ns = snapshot()
        s.tg_send(zones.answer(ns) if ns else "⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
        return
    if follow.handle(state["follows"], chat, text, snapshot, s.tg_send, now, message.get("message_id"),
                     (message.get("reply_to_message") or {}).get("message_id")):
        return
    want = ask.parse(text)
    ahead = text in ("افتتاح", "توقع", "/open")
    money = text in flow.WORDS
    cmd = ("summary", None) if reports.is_report(text) else reports.parse(text)
    if not want and not ahead and not money and not cmd:
        return
    ns = snapshot()
    if not ns:
        s.tg_send("⏸️ ما فيه بيانات كافية للعقود الآجلة الحين (ممكن السوق مقفل).", chat)
    elif cmd:
        held = [follow.status(x, ns, now) for x in state["follows"].values()
                if x.get("chat") == chat] if cmd[0] == "advice" else []
        try:
            out = "🌙 أسعار الليل محولة إلى SPX (تقريبية)\n" + reports.answer(api, ns, cmd, held, now)
        except Exception as e:
            print("reports:", type(e).__name__)
            out = "⏸️ تعذر التحليل الحين، أعد المحاولة بعد دقيقة."
        s.tg_send(out, chat if cmd[0] == "advice" or chat.startswith("-") else None)
    elif ahead:
        s.tg_send("\n".join(forecast(ns)), chat if chat.startswith("-") else None)
    elif money:
        r = flow.read(ns.closed, ns.atr5)
        s.tg_send(flow.message(r) if r else "⏸️ البيانات ما تكفي الحين.", chat)
    else:
        note = "\n".join(["🌙 أسعار الليل محولة إلى SPX (تقريبية)"] + forecast(ns)) + "\n\n"
        s.tg_send(note + ask.answer(ns, want, ns.now), chat if chat.startswith("-") else None)


def main():
    now = datetime.now(s.NY)
    test = os.getenv("TEST_MINUTES")
    # بوت النهار يشغلنا قبل بداية الوقت بدقايق، فننتظر
    while not test and not in_window(now) and in_window(now + timedelta(minutes=30)):
        time.sleep(30)
        now = datetime.now(s.NY)
    if not test and not in_window(now):
        print("خارج وقت الليل")
        return
    until = now + (timedelta(minutes=int(test)) if test else MAX_RUN)
    state, checked, alerted = load(), 0.0, 0.0
    state["follows"] = follow.load()          # ملف مشترك مع بوت النهار
    CAL.update(state.get("cal") or {})
    try:
        STATS.update(sessions.load())
    except Exception as e:                      # بدون إحصائيات يكمل البوت
        print("stats error:", type(e).__name__)
    if test:
        s.tg_send("✅ بوت الليل يعمل الآن. أرسل: تحليل")
    gamma_feed.start()                          # الجاما من القناة العامة
    orderflow.start("night", None)              # تجربة: تسجيل الأوردرفلو بالخلفية بدون رسائل
    while datetime.now(s.NY) < until and (test or in_window(datetime.now(s.NY))):
        try:
            r = requests.get(f"https://api.telegram.org/bot{s.TG_TOKEN}/getUpdates",
                             params={"offset": state["offset"], "timeout": 25}, timeout=40).json()
            for update in r.get("result", []):
                state["offset"] = update["update_id"] + 1
                handle(state, update.get("message") or {})
            if time.time() - checked > 30:
                checked = time.time()
                ns = snapshot()
                if ns:
                    gamma_feed.LIVE = ns.price
                    follow.check(state["follows"], ns, s.tg_send, datetime.now(s.NY))
                    try:                # القرب من جدار الجاما ورفضه
                        for msg in gex.wall_alerts(state.setdefault("walls", {}), ns):
                            s.tg_send(msg)
                    except Exception as e:
                        print("gex walls:", type(e).__name__, e)
                    try:
                        night_trades.step(state, ns, datetime.now(s.NY))
                    except Exception as e:
                        print("night trades:", type(e).__name__, e)
                        traceback.print_exc()
                    try:
                        madaa.tick(api, ns, s.tg_send)
                    except Exception as e:
                        print("range:", type(e).__name__, e)
                    try:                # موجات إليوت: تسجيل + تنبيهات
                        waves.tick(api, ns, s.tg_send)
                    except Exception as e:
                        print("waves:", type(e).__name__, e)
                    if not ns.stale:
                        try:        # ربع وساعة و4 ساعات
                            large = channel.change(state.setdefault("channelbig", {}),
                                                   channel.big(api, ns), channel.BIG_ALERT)
                            if large:
                                s.tg_send(large)
                        except Exception as e:
                            print("big channel:", type(e).__name__, e)
                        turn = ask.trend_change(state.setdefault("trend", {}), ns)
                        if turn:
                            s.tg_send(turn)
                        reading = flow.read(ns.closed, ns.atr5)
                        if flow.watch(state.setdefault("flow", {}), reading, ns.now):
                            s.tg_send(flow.message(reading))
            if time.time() - alerted > 60:
                alerted = time.time()
                session_alerts(state, datetime.now(s.NY))
            save(state)
            if not r.get("ok", True):       # بوت ثاني يقرأ الرسائل بنفس الوقت
                time.sleep(20)
        except Exception as e:
            print("error:", type(e).__name__)
            time.sleep(10)


if __name__ == "__main__":
    main()
