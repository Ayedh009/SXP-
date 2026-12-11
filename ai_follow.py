"""المتابعة: الكود يحسب خطة واحدة قريبة (دخول، وقف، أهداف) ويتابعها، والذكاء الاصطناعي يشرح فقط."""
from datetime import datetime, timedelta
from statistics import median

import ai_bot
import ai_levels

# نماذج احتياطية تضاف بعد النماذج الأساسية عند الازدحام
ai_bot.MODELS += ["gemini-3.6-flash", "gemini-3.8-flash"]
ai_levels.RETRY_WAITS = (5, 15)

INDEX = "%5EGSPC"
MAX_AWAY = 35       # أبعد منطقة دخول عن السعر (نقاط)
MAX_ZONE = 8        # أقصى عرض لمنطقة الدخول
MIN_STOP = 5        # أقل مسافة للوقف
MIN_TARGET = 7      # أقل مسافة للهدف وبين الأهداف
MAX_TARGET = 90     # أبعد هدف عن الدخول
AI_EVERY = 15       # رأي الذكاء الاصطناعي أثناء الصفقة (دقائق)
CHECK_EVERY = 15    # فحص تغير الاتجاه أثناء الانتظار (دقائق)
WAIT_EVERY = 30     # تذكير أثناء الانتظار (دقائق)
LAST_ENTRY = 15 * 60 + 45  # لا صفقات جديدة بعد 15:45 نيويورك


def candle_end(row):
    return row["t"] + timedelta(minutes=5)


def stamp(row):
    end = candle_end(row)
    now = ai_bot.now_ny()
    delay = max(int((now - end).total_seconds()), 0)
    hour = timedelta(hours=1)  # شيكاغو
    text = (f"🕯 شمعة {end - hour:%H:%M} | 📤 {now - hour:%H:%M} شيكاغو | "
            f"⏱ التأخير {delay // 60} د {delay % 60} ث")
    if not ai_levels.in_session(row["t"]):
        text += "\n🌙 السعر من ES (معدل ليقارب SPX)"
    return text


def can_enter(row):
    end = candle_end(row)
    return end.hour * 60 + end.minute <= LAST_ENTRY


def later(row, minutes):
    return (candle_end(row) + timedelta(minutes=minutes)).isoformat()


# ---------- حساب الخطة ----------

def load_frames():
    """يجلب البيانات ويرجع شموع كل فريم."""
    _, five = ai_bot.market_data()
    if not five:
        raise RuntimeError("لا توجد بيانات من Yahoo")
    return {
        "5M": five,
        "15M": ai_bot.closed_only(ai_levels.cache[(INDEX, "15m")], 15),
        "1H": ai_bot.closed_only(ai_levels.cache[(INDEX, "60m")], 60),
        "4H": ai_bot.to_4h(ai_bot.closed_only(ai_levels.cache[(INDEX, "60m")], 60)),
    }


def analyse(rows):
    size = ai_levels.atr(rows)
    pivots, trend, _, blocks = ai_levels.structure(rows)
    return {
        "pivots": pivots, "trend": trend,
        "ob": blocks[-8:],
        "fvg": ai_levels.gaps(rows, size * 0.25)[-8:],
        "liq": ai_levels.liquidity(rows, pivots, size * 0.1),
    }


def bias(info):
    """الاتجاه من 4 ساعات (وزن 1) والساعة و15 دقيقة (وزن 2)."""
    score = info["4H"]["trend"] + 2 * info["1H"]["trend"] + 2 * info["15M"]["trend"]
    return "CALL" if score > 0 else "PUT" if score < 0 else None


def wave_targets(pivots, sign):
    """أهداف الموجة 1 و 1.272 و 1.618 على فريم 5 دقائق."""
    swings = []
    for kind, _, price in sorted(pivots, key=lambda p: p[1]):
        if swings and swings[-1][0] == kind:
            if (price > swings[-1][1]) == (kind == "H"):
                swings[-1] = (kind, price)
        else:
            swings.append((kind, price))
    start_kind = "L" if sign > 0 else "H"
    starts = [p for k, p in swings if k == start_kind]
    legs = [abs(b[1] - a[1]) for a, b in zip(swings, swings[1:]) if a[0] == start_kind]
    if not starts or not legs:
        return []
    size = median(legs[-8:])
    return [starts[-1] + sign * size * x for x in (1, 1.272, 1.618)]


def find_zone(info, price, sign, buffer):
    """أقرب منطقة OB (ثم FVG ثم قمة أو قاع) للدخول مع الاتجاه."""
    side = "bull" if sign > 0 else "bear"
    swing = "L" if sign > 0 else "H"
    groups = [
        [("OB " + f, b, t) for f in ("5M", "15M") for s, b, t in info[f]["ob"] if s == side],
        [("FVG " + f, b, t) for f in ("5M", "15M") for s, b, t in info[f]["fvg"] if s == side],
        [("سيولة " + f, p - 2, p + 2) for f in ("5M", "15M")
         for k, _, p in info[f]["pivots"] if k == swing],
    ]
    for group in groups:
        found = []
        for label, bottom, top in group:
            near = top if sign > 0 else bottom
            width = min(max(top - bottom, 2), MAX_ZONE)
            away = (price - near) * sign  # المسافة حتى يرجع السعر للمنطقة
            if -width / 2 <= away <= MAX_AWAY:
                found.append((away, near, near - sign * width, label))
        if found:
            _, near, far, label = min(found)
            return near, far, label
    near = price - sign * (buffer * 4)
    return near, near - sign * 4, "ارتداد تقريبي"


def targets_from(info, entry, price, risk, sign):
    side = "bear" if sign > 0 else "bull"
    values = []
    for f in ("5M", "15M", "1H"):
        values += [b if sign > 0 else t for s, b, t in info[f]["ob"] + info[f]["fvg"] if s == side]
        values += [p for _, p in info[f]["liq"]]
    values += wave_targets(info["5M"]["pivots"], sign)
    first = max(MIN_TARGET, risk)
    picked = []
    for v in sorted(values, key=lambda v: (v - entry) * sign):
        if not first <= (v - entry) * sign <= MAX_TARGET or (v - price) * sign < 3:
            continue
        if picked and (v - picked[-1]) * sign < MIN_TARGET:
            continue
        picked.append(round(v, 1))
        if len(picked) == 3:
            break
    while len(picked) < 2:
        base = picked[-1] if picked else entry
        picked.append(round(base + sign * max(risk * 1.2, MIN_TARGET), 1))
    return picked


def break_level(info, five, price, sign):
    """أقرب دعم (للـ PUT) أو مقاومة (للـ CALL) كسره يعطي دخولا بديلا."""
    side = "bear" if sign > 0 else "bull"
    swing = "قمة" if sign > 0 else "قاع"
    values = [t if sign > 0 else b for s, b, t in info["5M"]["ob"] if s == side]
    for f in ("5M", "15M"):
        values += [p for name, p in info[f]["liq"]
                   if name == swing or name == ("EQH" if sign > 0 else "EQL")]
    ahead = [v for v in values if 1 <= (v - price) * sign <= MAX_AWAY]
    if ahead:
        return round(min(ahead, key=lambda v: abs(v - price)), 1)
    recent = five[-24:]
    return round(max(r["h"] for r in recent) if sign > 0 else min(r["l"] for r in recent), 1)


def build_plan(frames):
    info = {name: analyse(rows) for name, rows in frames.items()}
    side = bias(info)
    five = frames["5M"]
    row = five[-1]
    price = row["c"]
    if not side:
        return None
    sign = 1 if side == "CALL" else -1
    buffer = max(ai_levels.atr(five) * 0.4, 2)
    near, far, label = find_zone(info, price, sign, buffer)
    stop = far - sign * buffer
    if (near - stop) * sign < MIN_STOP:
        stop = near - sign * MIN_STOP
    brk = break_level(info, five, price, sign)
    words = {1: "صاعد", -1: "هابط", 0: "غير واضح"}
    return {
        "v": 2, "state": "wait", "side": side, "near": round(near, 1), "far": round(far, 1),
        "zone": label, "stop": round(stop, 1), "buffer": buffer,
        "targets": targets_from(info, near, price, abs(near - stop), sign),
        "brk": brk, "brk_targets": targets_from(info, brk, price, MIN_STOP * 1.5, sign),
        "touched": False, "broke": False,
        "trends": " | ".join(f"{f} {words[info[f]['trend']]}" for f in ("4H", "1H", "15M", "5M")),
        "seen": row["t"].isoformat(), "said": candle_end(row).isoformat(),
        "checked": candle_end(row).isoformat(),
    }


def explain(plan, five):
    """الذكاء الاصطناعي يشرح الخطة ولا يغير أرقامها."""
    prompt = (
        f"خطة {plan['side']} على SPX محسوبة بالكود: منطقة الدخول {plan['near']:.1f} - {plan['far']:.1f}، "
        f"الوقف {plan['stop']:.1f}، الأهداف {plan['targets']}، مستوى الكسر {plan['brk']:.1f}.\n"
        f"اتجاه الفريمات: {plan['trends']}\n"
        f"آخر شموع 5 دقائق (وقت، فتح، أعلى، أدنى، إغلاق):\n{ai_bot.table(five, 36)}\n"
        "لا تغير الأرقام. أعد JSON فقط: "
        '{"reason": "سبب الخطة من الزخم والشموع والسيولة في جملتين", "risk": "أهم خطر في جملة"}'
    )
    try:
        a = ai_levels.ask_with_retry([{"text": prompt}])
        return str(a.get("reason", "")), str(a.get("risk", ""))
    except Exception as e:
        print("explain AI error:", e)
        return "", ""


def plan_text(plan, row, title, reason, risk):
    call = plan["side"] == "CALL"
    low, high = sorted((plan["near"], plan["far"]))
    goals = " ← ".join(f"{t:,.1f}" for t in plan["targets"])
    brk_goals = " ← ".join(f"{t:,.1f}" for t in plan["brk_targets"][:2])
    lines = [
        f"🤖 {title}",
        f"SPX  {row['c']:,.1f}",
        stamp(row),
        "",
        f"{'🟢 الاتجاه: صاعد، نبحث عن CALL' if call else '🔴 الاتجاه: هابط، نبحث عن PUT'}",
        f"📍 الدخول: {'نزول' if call else 'ارتداد'} إلى {low:,.1f} - {high:,.1f} ({plan['zone']}) "
        f"ثم شمعة رفض",
        f"🛑 الوقف: إغلاق 5 دقائق {'تحت' if call else 'فوق'} {plan['stop']:,.1f}",
        f"🎯 الأهداف: {goals}",
        f"🔁 البديل: إغلاق {'فوق' if call else 'تحت'} {plan['brk']:,.1f} ثم إعادة اختبار فاشلة، "
        f"أهدافه {brk_goals}",
        "",
        f"📈 {plan['trends']}",
    ]
    if reason:
        lines.append(f"السبب: {reason}")
    if risk:
        lines.append(f"⚠️ الخطر: {risk}")
    return "\n".join(lines)


def new_plan(state, title):
    frames = load_frames()
    five = frames["5M"]
    row = five[-1]
    plan = build_plan(frames)
    if not plan:
        if not state.get("no_direction"):
            ai_bot.send(f"🟡 الفريمات متعارضة، لا توجد خطة الآن. أبلغك عند وضوح الاتجاه.\n{stamp(row)}")
        state.update(no_direction=True, plan=None, pause_until=later(row, CHECK_EVERY))
        return
    reason, risk = explain(plan, five)
    plan["reason"] = reason
    ai_bot.send(plan_text(plan, row, title, reason, risk))
    state.update(no_direction=False, plan=plan)


def preview(state, title, live):
    """التشغيل اليدوي: يعرض الخطة بدون متابعة."""
    frames = load_frames()
    row = frames["5M"][-1]
    plan = build_plan(frames)
    if not plan:
        ai_bot.send(f"🟡 الفريمات متعارضة، لا توجد خطة الآن.\n{stamp(row)}")
        return
    reason, risk = explain(plan, frames["5M"])
    ai_bot.send(plan_text(plan, row, title, reason, risk))


# ---------- المتابعة ----------

def drop(state, row, message, pause=0):
    ai_bot.send(f"{message}\n{stamp(row)}")
    state["plan"] = None
    state["pause_until"] = later(row, pause)


def enter(state, plan, row, stop, targets, how):
    call = plan["side"] == "CALL"
    sign = 1 if call else -1
    entry = row["c"]
    ahead = [t for t in targets if (t - entry) * sign >= MIN_TARGET / 2]
    if not ahead or (ahead[0] - entry) * sign < abs(entry - stop) * 0.8:
        drop(state, row, "⏭ تأكد الدخول متأخرا والهدف قريب مقارنة بالوقف، لا تدخل.", CHECK_EVERY)
        return
    plan.update(state="open", entry=entry, stop=round(stop, 1), targets=ahead, hit=0,
                status="", asked=candle_end(row).isoformat())
    state.setdefault("trades", []).append({
        "side": plan["side"], "entry": entry, "stop": plan["stop"], "target": ahead[0],
        "time": candle_end(row).isoformat(), "status": "open"})
    ai_bot.send(
        f"{'🟢' if call else '🔴'} ادخل {plan['side']} ({how})\n"
        f"الدخول: {entry:,.1f}\n"
        f"الوقف: إغلاق {'تحت' if call else 'فوق'} {plan['stop']:,.1f}\n"
        f"الأهداف: {' ← '.join(f'{t:,.1f}' for t in ahead)}\n{stamp(row)}")


def follow_waiting(state, plan, row, newest):
    call = plan["side"] == "CALL"
    sign = 1 if call else -1
    close, near, brk = row["c"], plan["near"], plan["brk"]
    with_trend = (close - row["o"]) * sign > 0
    pullback = row["l"] if call else row["h"]   # أقصى رجوع عكس الاتجاه
    push = row["h"] if call else row["l"]       # أقصى امتداد مع الاتجاه

    if (close - plan["stop"]) * sign < 0:
        drop(state, row, f"❌ انلغت خطة {plan['side']}: إغلاق عند {close:,.1f}", CHECK_EVERY)
        return
    if not can_enter(row):
        return

    first_touch = not plan["touched"] and (pullback - near) * sign <= 0
    plan["touched"] = plan["touched"] or first_touch
    if plan["touched"] and with_trend and (close - near) * sign > 0:
        enter(state, plan, row, plan["stop"], plan["targets"], "رفض من المنطقة")
        return
    if first_touch:
        ai_bot.send(f"👀 وصل منطقة الدخول، ننتظر شمعة رفض. لا تدخل قبلها.\n{stamp(row)}")
        return

    if not plan["broke"]:
        if (close - brk) * sign > 0:
            plan["broke"] = True
            ai_bot.send(f"⚡ إغلاق {'فوق' if call else 'تحت'} {brk:,.1f}، ننتظر إعادة الاختبار.\n"
                        f"{stamp(row)}")
            return
    elif (close - brk) * sign < 0:
        plan["broke"] = False
        ai_bot.send(f"↩️ كسر كاذب، رجع {'تحت' if call else 'فوق'} {brk:,.1f}\n{stamp(row)}")
        return
    else:
        if (pullback - brk) * sign <= plan["buffer"] and with_trend:
            stop = brk - sign * max(MIN_STOP, plan["buffer"] * 2)
            enter(state, plan, row, stop, plan["brk_targets"], "إعادة اختبار الكسر")
            return
        if (push - plan["brk_targets"][0]) * sign >= 0:
            drop(state, row, "🏃 مشى بدون إعادة اختبار، فاتت الفرصة ولا تلحقها.")
            return

    if newest and candle_end(row) - datetime.fromisoformat(plan["checked"]) >= timedelta(
            minutes=CHECK_EVERY):
        plan["checked"] = candle_end(row).isoformat()
        fresh = build_plan(load_frames())
        if not fresh or fresh["side"] != plan["side"]:
            drop(state, row, f"🔄 تغير اتجاه الفريمات، ألغيت خطة {plan['side']}")
            return
        far_away = abs(close - near) > MAX_AWAY
        if far_away and not plan["broke"]:
            drop(state, row, "📏 السعر ابتعد عن منطقة الدخول، أحسب خطة أقرب.")
            return

    if newest and candle_end(row) - datetime.fromisoformat(plan["said"]) >= timedelta(
            minutes=WAIT_EVERY):
        plan["said"] = candle_end(row).isoformat()
        ai_bot.send(f"⏳ نفس خطة {plan['side']} | السعر {close:,.1f}\n"
                    f"باقي للمنطقة {max((close - near) * sign, 0):,.1f} | "
                    f"باقي للكسر {max((brk - close) * sign, 0):,.1f}\n{stamp(row)}")


def finish(state, plan, price, message, row):
    for t in state.get("trades", []):
        if t["status"] == "open":
            t["status"] = "target" if plan["hit"] else "stop"
            t["exit"] = price
    points = (price - plan["entry"]) * (1 if plan["side"] == "CALL" else -1)
    drop(state, row, f"{message}\n{plan['side']} من {plan['entry']:,.1f} إلى {price:,.1f} "
                     f"({points:+.1f} نقطة)", CHECK_EVERY if points <= 0 else 0)


def ai_opinion(plan, five):
    prompt = (
        f"صفقة {plan['side']} على SPX مفتوحة. الدخول {plan['entry']:.1f}، الوقف {plan['stop']:.1f}، "
        f"الأهداف {plan['targets']}.\n"
        f"آخر شموع 5 دقائق (وقت، فتح، أعلى، أدنى، إغلاق):\n{ai_bot.table(five, 24)}\n"
        "هل الزخم والهيكل ما زالا مع الصفقة؟ أعد JSON فقط: "
        '{"verdict": "استمر أو انتبه أو اخرج", "note": "جملة قصيرة"}'
    )
    try:
        a = ai_levels.ask_with_retry([{"text": prompt}])
        return f"🤖 {a.get('verdict', '-')}: {a.get('note', '')}"
    except Exception as e:
        print("follow-up AI error:", e)
        return ""


def follow_trade(state, plan, row, five, newest):
    call = plan["side"] == "CALL"
    sign = 1 if call else -1
    close = row["c"]
    push = row["h"] if call else row["l"]
    if (close - plan["stop"]) * sign < 0:
        message = "⚪ رجع للدخول بعد هدف 1، اخرج" if plan["hit"] else "❌ ضرب الوقف، السيناريو انلغى"
        finish(state, plan, close, message, row)
        return
    reached = sum((push - t) * sign >= 0 for t in plan["targets"])
    if reached > plan["hit"]:
        plan["hit"] = reached
        if reached == len(plan["targets"]):
            finish(state, plan, plan["targets"][-1], "🏁 وصل آخر هدف، اخرج", row)
            return
        plan["stop"] = plan["entry"] if reached == 1 else plan["targets"][reached - 2]
        ai_bot.send(f"✅ وصل هدف {reached}: {plan['targets'][reached - 1]:,.1f}\n"
                    f"انقل الوقف إلى {plan['stop']:,.1f} والهدف التالي {plan['targets'][reached]:,.1f}\n"
                    f"{stamp(row)}")
        return
    if not newest:
        return
    recent = five[-2:]
    against = len(recent) == 2 and all((r["c"] - r["o"]) * sign < 0 for r in recent)
    status = "⚠️ انتبه: شمعتان عكس الصفقة" if against else "✋ استمر"
    ask = candle_end(row) - datetime.fromisoformat(plan["asked"]) >= timedelta(minutes=AI_EVERY)
    if status == plan["status"] and not ask:
        return
    plan["status"] = status
    target = plan["targets"][plan["hit"]]
    text = (f"📍 متابعة {plan['side']}: {status}\n"
            f"السعر {close:,.1f} ({(close - plan['entry']) * sign:+.1f} نقطة)\n"
            f"باقي للهدف {abs(target - close):,.1f} | باقي للوقف {abs(close - plan['stop']):,.1f}")
    if ask:
        plan["asked"] = candle_end(row).isoformat()
        opinion = ai_opinion(plan, five)
        if opinion:
            text += "\n" + opinion
    ai_bot.send(f"{text}\n{stamp(row)}")


def market_step(state):
    now = ai_bot.now_ny()
    minutes = now.hour * 60 + now.minute
    if now.weekday() > 4 or not 9 * 60 + 35 <= minutes <= 16 * 60 + 10:
        return
    slot = f"{now:%Y-%m-%d} {minutes // 5}"
    if state.get("slot") == slot or (now.minute % 5 == 0 and now.second < 40):
        return
    state["slot"] = slot
    five = ai_bot.closed_only(ai_bot.candles(INDEX, "5m", "1d"), 5)
    if not five or five[-1]["t"].date() != now.date():
        return
    today = f"{now:%Y-%m-%d}"
    if state.get("day") != today:
        state.update(day=today, trades=[], plan=None, pause_until="", no_direction=False)

    plan = state.get("plan")
    if plan and plan.get("v") != 2:  # خطة من النسخة القديمة
        plan = state["plan"] = None
    if plan:
        seen = datetime.fromisoformat(plan["seen"])
        for row in [r for r in five if r["t"] > seen]:
            newest = row is five[-1]
            if plan["state"] == "wait":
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
    paused = state.get("pause_until") and candle_end(five[-1]).isoformat() < state["pause_until"]
    if not state.get("plan") and not paused and can_enter(five[-1]):
        new_plan(state, "خطة المتابعة")


ai_bot.analyze = preview
ai_bot.market_step = market_step

if __name__ == "__main__":
    ai_bot.main()
