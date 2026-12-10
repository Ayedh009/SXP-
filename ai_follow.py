"""المتابعة: خطة واحدة ثابتة يتابعها المحلل حتى تنتهي أو تنلغي."""
import re
from datetime import datetime, timedelta

import ai_bot
import ai_levels

# نماذج احتياطية تضاف بعد النماذج الأساسية عند الازدحام
ai_bot.MODELS += ["gemini-3.6-flash", "gemini-3.8-flash"]
ai_levels.RETRY_WAITS = (5, 15)

MIN_STOP = 4          # أقل مسافة للوقف بالنقاط
MIN_TARGET = 5        # أقل مسافة للهدف بالنقاط
AI_EVERY = 15         # رأي الذكاء الاصطناعي أثناء الصفقة (دقائق)
WAIT_EVERY = 30       # تذكير أثناء الانتظار (دقائق)
PLAN_LIFE = 60        # تجديد خطة الانتظار إذا لم تتفعل (دقائق)
LAST_ENTRY = 15 * 60 + 45  # لا صفقات جديدة بعد 15:45 نيويورك

base_render = ai_bot.render


def render(a, price, stamp, title):
    text = base_render(a, price, stamp, title)
    if a.get("decision") == "WAIT":
        # بدون تقييم وقت الانتظار
        text = re.sub(r"القرار: 🟡 انتظر\s+القوة: \S+", "القرار: 🟡 ننتظر الاختراق", text)
    return text


def candle_end(row):
    return row["t"] + timedelta(minutes=5)


def clock(row):
    """وقت إغلاق الشمعة بتوقيت شيكاغو."""
    return f"{candle_end(row) - timedelta(hours=1):%H:%M}"


def can_enter(row):
    end = candle_end(row)
    return end.hour * 60 + end.minute <= LAST_ENTRY


def sign_of(side):
    return 1 if side == "CALL" else -1


def add_trade(state, plan, row):
    state.setdefault("trades", []).append({
        "side": plan["side"], "entry": plan["entry"], "stop": plan["stop"],
        "target": plan["t1"], "time": candle_end(row).isoformat(), "status": "open"})


def new_plan(state, title):
    """تحليل كامل جديد يتحول إلى الخطة المعتمدة."""
    data, five = ai_bot.market_data()
    if not five:
        raise RuntimeError("لا توجد بيانات من Yahoo")
    last = five[-1]
    prompt = f"{data}\n\nتحليلك السابق (للمقارنة فقط): {state.get('last_view', '')}\n\n{ai_bot.SHAPE}"
    a = ai_bot.check(ai_bot.ask_gemini([{"text": prompt}]), last["c"])
    side = a["decision"]
    if not can_enter(last):
        side = a["decision"] = "WAIT"
    stamp = f"شمعة {candle_end(last):%m-%d %H:%M} نيويورك | أرسل {ai_bot.now_ny():%H:%M}"
    ai_bot.send(ai_bot.render(a, last["c"], stamp, title))
    plan = {
        "side": side, "created": candle_end(last).isoformat(), "seen": last["t"].isoformat(),
        "call_if": ai_bot.number(a.get("call_if")), "put_if": ai_bot.number(a.get("put_if")),
        "reason": str(a.get("reason", "")), "said": candle_end(last).isoformat(),
        "asked": candle_end(last).isoformat(), "status": "", "t1_hit": False,
    }
    if side != "WAIT":
        plan.update(entry=last["c"], stop=ai_bot.number(a["stop"]),
                    t1=ai_bot.number(a["target1"]), t2=ai_bot.number(a["target2"]))
        add_trade(state, plan, last)
    state["plan"] = plan
    state["last_view"] = f"{side}: {plan['reason']}"


def pick_levels(side, entry, broken):
    """الوقف والأهداف من المستويات المحسوبة وقت الاختراق."""
    sign = sign_of(side)
    ahead, behind = ("above", "below") if side == "CALL" else ("below", "above")
    buffer = ai_levels.ctx.get("buffer", 1)
    supports = [v for v, _ in ai_levels.ctx.get(behind, [])] + [broken]
    supports = sorted((v for v in supports if (entry - v) * sign >= MIN_STOP - buffer),
                      key=lambda v: abs(entry - v))
    stop = supports[0] - sign * buffer if supports else entry - sign * 8
    risk = abs(entry - stop)
    targets = []
    for v, _ in ai_levels.ctx.get(ahead, []):
        last = targets[-1] if targets else entry
        if (v - last) * sign >= MIN_TARGET:
            targets.append(v)
    t1 = targets[0] if targets else entry + sign * max(risk, MIN_TARGET)
    t2 = targets[1] if len(targets) > 1 else t1 + sign * max(risk, MIN_TARGET)
    return round(stop, 1), round(t1, 1), round(t2, 1)


def activate(state, plan, side, row):
    ai_bot.market_data()  # يحدث المستويات
    entry = row["c"]
    broken = plan["call_if"] if side == "CALL" else plan["put_if"]
    stop, t1, t2 = pick_levels(side, entry, broken)
    plan.update(side=side, entry=entry, stop=stop, t1=t1, t2=t2, t1_hit=False,
                status="", said=candle_end(row).isoformat(), asked=candle_end(row).isoformat())
    add_trade(state, plan, row)
    word = "صاعد" if side == "CALL" else "هابط"
    frames = ai_levels.ctx.get("summary", "").split(" | ")
    agree = sum(word in f for f in frames)
    ai_bot.send(
        f"{'🟢' if side == 'CALL' else '🔴'} ادخل {side}\n"
        f"أغلقت شمعة {clock(row)} {'فوق' if side == 'CALL' else 'تحت'} {broken:,.1f}\n\n"
        f"الدخول: {entry:,.1f}\nالوقف: {stop:,.1f}\nهدف 1: {t1:,.1f}\nهدف 2: {t2:,.1f}\n"
        f"توافق الفريمات: {agree} من {len(frames)}\n\nأتابعها معك حتى تنتهي.")


def finish(state, plan, price, message):
    for t in state.get("trades", []):
        if t["status"] == "open":
            t["status"] = "target" if plan["t1_hit"] else "stop"
            t["exit"] = price
    points = (price - plan["entry"]) * sign_of(plan["side"])
    ai_bot.send(f"{message}\n{plan['side']} من {plan['entry']:,.1f} إلى {price:,.1f} ({points:+.1f} نقطة)")
    state["last_view"] = f"انتهت صفقة {plan['side']} بنتيجة {points:+.1f}"
    state["plan"] = None


def ai_opinion(plan, five):
    """رأي قصير في استمرار الصفقة. إذا فشل نكمل بدونه."""
    prompt = (
        f"صفقة {plan['side']} على SPX مفتوحة. الدخول {plan['entry']:.1f}، الوقف {plan['stop']:.1f}، "
        f"هدف1 {plan['t1']:.1f}، هدف2 {plan['t2']:.1f}. سبب الدخول: {plan['reason']}\n"
        f"آخر شموع 5 دقائق (وقت، فتح، أعلى، أدنى، إغلاق):\n{ai_bot.table(five, 24)}\n"
        "تابع الصفقة: هل الزخم والهيكل ما زالا معها؟ أعد JSON فقط: "
        '{"verdict": "استمر أو انتبه أو اخرج", "note": "جملتان قصيرتان"}'
    )
    try:
        a = ai_levels.ask_with_retry([{"text": prompt}])
        return f"🤖 رأي المحلل: {a.get('verdict', '-')}\n{a.get('note', '')}"
    except Exception as e:
        print("follow-up AI error:", e)
        return ""


def minutes_since(stamp, row):
    return (candle_end(row) - datetime.fromisoformat(stamp)).total_seconds() / 60


def follow_trade(state, plan, row, five, newest):
    call = plan["side"] == "CALL"
    sign = sign_of(plan["side"])
    if (row["l"] <= plan["stop"]) if call else (row["h"] >= plan["stop"]):
        message = "⚪ رجع للدخول بعد هدف 1، اخرج" if plan["t1_hit"] else "❌ ضرب الوقف، السيناريو انلغى"
        finish(state, plan, plan["stop"], message)
        return
    if (row["h"] >= plan["t2"]) if call else (row["l"] <= plan["t2"]):
        plan["t1_hit"] = True
        finish(state, plan, plan["t2"], "🏁 وصل هدف 2، اخرج")
        return
    if not plan["t1_hit"] and ((row["h"] >= plan["t1"]) if call else (row["l"] <= plan["t1"])):
        plan["t1_hit"] = True
        plan["stop"] = plan["entry"]
        plan["said"] = candle_end(row).isoformat()
        ai_bot.send(f"✅ وصل هدف 1: {plan['t1']:,.1f}\n"
                    f"انقل الوقف للدخول {plan['entry']:,.1f} واستمر إلى {plan['t2']:,.1f}")
        return
    if not newest:
        return
    recent = [r for r in five[-2:] if r["t"] <= row["t"]]
    against = len(recent) == 2 and all((r["c"] - r["o"]) * sign < 0 for r in recent)
    status = "⚠️ انتبه: شمعتان عكس الصفقة" if against else "✋ استمر"
    changed = status != plan["status"]
    ask = minutes_since(plan["asked"], row) >= AI_EVERY
    if not (changed or ask):
        return
    plan["status"] = status
    target = plan["t2"] if plan["t1_hit"] else plan["t1"]
    text = (f"📍 متابعة {plan['side']} | شمعة {clock(row)}\n{status}\n"
            f"السعر {row['c']:,.1f} ({(row['c'] - plan['entry']) * sign:+.1f} نقطة)\n"
            f"باقي للهدف {abs(target - row['c']):,.1f} | باقي للوقف {abs(row['c'] - plan['stop']):,.1f}")
    if ask:
        plan["asked"] = candle_end(row).isoformat()
        opinion = ai_opinion(plan, five)
        if opinion:
            text += "\n\n" + opinion
    ai_bot.send(text)


def follow_waiting(state, plan, row, newest):
    up, down, price = plan["call_if"], plan["put_if"], row["c"]
    if can_enter(row):
        if up and price > up:
            activate(state, plan, "CALL", row)
            return
        if down and price < down:
            activate(state, plan, "PUT", row)
            return
        if newest and minutes_since(plan["created"], row) >= PLAN_LIFE:
            new_plan(state, "خطة جديدة (السابقة لم تتفعل)")
            return
    if newest and minutes_since(plan["said"], row) >= WAIT_EVERY:
        plan["said"] = candle_end(row).isoformat()
        ai_bot.send(f"⏳ نفس الخطة | السعر {price:,.1f}\n"
                    f"باقي للـ CALL {max(up - price, 0):,.1f} (فوق {up:,.1f})\n"
                    f"باقي للـ PUT {max(price - down, 0):,.1f} (تحت {down:,.1f})")


def market_step(state):
    now = ai_bot.now_ny()
    minutes = now.hour * 60 + now.minute
    if now.weekday() > 4 or not 9 * 60 + 35 <= minutes <= 16 * 60 + 10:
        return
    slot = f"{now:%Y-%m-%d} {minutes // 5}"
    if state.get("slot") == slot or (now.minute % 5 == 0 and now.second < 40):
        return
    state["slot"] = slot
    five = ai_bot.closed_only(ai_bot.candles("%5EGSPC", "5m", "1d"), 5)
    if not five or five[-1]["t"].date() != now.date():
        return
    today = f"{now:%Y-%m-%d}"
    if state.get("day") != today:
        state.update(day=today, trades=[], plan=None, last_view="")

    plan = state.get("plan")
    if plan:
        seen = datetime.fromisoformat(plan["seen"])
        for row in [r for r in five if r["t"] > seen]:
            newest = row is five[-1]
            if plan["side"] == "WAIT":
                follow_waiting(state, plan, row, newest)
            else:
                follow_trade(state, plan, row, [r for r in five if r["t"] <= row["t"]], newest)
            plan["seen"] = row["t"].isoformat()
            if state.get("plan") is not plan:
                break

    if minutes >= 16 * 60:
        if state.get("reported") != today and five[-1]["t"].hour == 15 and five[-1]["t"].minute == 55:
            ai_bot.daily_report(state, five)
            state["reported"] = today
            state["plan"] = None
        return
    if not state.get("plan") and can_enter(five[-1]):
        new_plan(state, "خطة المتابعة")


ai_bot.render = render
ai_bot.market_step = market_step

if __name__ == "__main__":
    ai_bot.main()
