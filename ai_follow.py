"""مختبر الاستراتيجيات: يختبرها على آخر 60 يوم، يعتمد الناجحة، يرسل صفقاتها ويقيمها أسبوعيا."""
from datetime import timedelta

import ai_bot

ai_bot.MODELS += ["gemini-3.6-flash", "gemini-3.8-flash"]

MIN_TRADES = 20     # أقل عدد صفقات للحكم على الاستراتيجية
MIN_FACTOR = 1.15   # مجموع الربح ÷ مجموع الخسارة
MIN_STOP = 5        # أقل وقف بالنقاط
STOP_ATR = 1.5      # الوقف = 1.5 من متوسط حركة الشمعة
REWARD = 1.5        # الهدف = 1.5 ضعف الوقف
COST = 0.5          # خصم انزلاق لكل صفقة (نقاط)


# ---------- البيانات والمؤشرات ----------

def load():
    rows = ai_bot.candles("%5EGSPC", "5m", "60d")
    rows = [r for r in rows if 570 <= r["t"].hour * 60 + r["t"].minute < 960]
    return ai_bot.closed_only(rows, 5)


def ema(values, n):
    out = [values[0]]
    for v in values[1:]:
        out.append(out[-1] + (v - out[-1]) * 2 / (n + 1))
    return out


def prepare(rows):
    """يضيف المؤشرات لكل شمعة."""
    closes = [r["c"] for r in rows]
    e9, e20, e21, e50 = (ema(closes, n) for n in (9, 20, 21, 50))
    atr = gain = loss = 0.0
    day, previous, today = None, None, []
    for i, r in enumerate(rows):
        last = rows[i - 1] if i else r
        if r["t"].date() != day:
            if today:
                previous = {"h": max(x["h"] for x in today), "l": min(x["l"] for x in today),
                            "c": today[-1]["c"]}
            day, today = r["t"].date(), []
        today.append(r)
        move = r["c"] - last["c"]
        gain += (max(move, 0) - gain) / 14
        loss += (max(-move, 0) - loss) / 14
        span = max(r["h"] - r["l"], abs(r["h"] - last["c"]), abs(r["l"] - last["c"]))
        atr += (span - atr) / 14
        window = closes[max(i - 19, 0):i + 1]
        mean = sum(window) / len(window)
        dev = (sum((x - mean) ** 2 for x in window) / len(window)) ** 0.5
        before = rows[max(i - 20, 0):i] or [r]
        r.update(
            n=len(today) - 1, prev=previous, open_day=today[0]["o"], atr=atr,
            e9=e9[i], e20=e20[i], e21=e21[i], e50=e50[i],
            rsi=100 - 100 / (1 + gain / loss) if loss else 100,
            top=mean + 2 * dev, bottom=mean - 2 * dev,
            hh=max(x["h"] for x in before), ll=min(x["l"] for x in before),
            h5=today[0]["h"], l5=today[0]["l"],
            h15=max(x["h"] for x in today[:3]), l15=min(x["l"] for x in today[:3]))
    return rows


# ---------- الاستراتيجيات: ترجع 1 للـ CALL و -1 للـ PUT و 0 لا شيء ----------

def cross(a, b, up, down):
    """إغلاق يخترق المستوى العلوي أو يكسر السفلي."""
    if a["c"] <= up < b["c"]:
        return 1
    if a["c"] >= down > b["c"]:
        return -1
    return 0


def orb5(R, i):
    r = R[i]
    return cross(R[i - 1], r, r["h5"], r["l5"]) if 1 <= r["n"] <= 17 else 0


def orb15(R, i):
    r = R[i]
    return cross(R[i - 1], r, r["h15"], r["l15"]) if 3 <= r["n"] <= 23 else 0


def failed_orb(R, i):
    a, r = R[i - 1], R[i]
    if not 4 <= r["n"] <= 30:
        return 0
    if a["c"] < r["l15"] < r["c"]:
        return 1
    if a["c"] > r["h15"] > r["c"]:
        return -1
    return 0


def sweep_prev(R, i):
    r = R[i]
    p = r["prev"]
    if not p:
        return 0
    if r["l"] < p["l"] < r["c"] and r["c"] > r["o"]:
        return 1
    if r["h"] > p["h"] > r["c"] and r["c"] < r["o"]:
        return -1
    return 0


def break_prev(R, i):
    r = R[i]
    return cross(R[i - 1], r, r["prev"]["h"], r["prev"]["l"]) if r["prev"] and r["n"] else 0


def pullback(R, i, key):
    r = R[i]
    if r["e20"] > r["e50"] and r["l"] <= r[key] < r["c"] and r["c"] > r["o"]:
        return 1
    if r["e20"] < r["e50"] and r["h"] >= r[key] > r["c"] and r["c"] < r["o"]:
        return -1
    return 0


def pull20(R, i):
    return pullback(R, i, "e20")


def pull50(R, i):
    return pullback(R, i, "e50")


def ema_cross(R, i):
    a, r = R[i - 1], R[i]
    if a["e9"] <= a["e21"] and r["e9"] > r["e21"]:
        return 1
    if a["e9"] >= a["e21"] and r["e9"] < r["e21"]:
        return -1
    return 0


def rsi_turn(R, i):
    a, r = R[i - 1], R[i]
    return 1 if a["rsi"] < 30 <= r["rsi"] else -1 if a["rsi"] > 70 >= r["rsi"] else 0


def bands(R, i):
    a, r = R[i - 1], R[i]
    if a["c"] < a["bottom"] and r["c"] > r["bottom"]:
        return 1
    if a["c"] > a["top"] and r["c"] < r["top"]:
        return -1
    return 0


def channel(R, i):
    r = R[i]
    return 1 if r["c"] > r["hh"] else -1 if r["c"] < r["ll"] else 0


def engulf(R, i):
    a, r = R[i - 1], R[i]
    if r["e20"] > r["e50"] and a["c"] < a["o"] and r["c"] > a["o"] and r["o"] <= a["c"] + 0.5:
        return 1
    if r["e20"] < r["e50"] and a["c"] > a["o"] and r["c"] < a["o"] and r["o"] >= a["c"] - 0.5:
        return -1
    return 0


def fvg(R, i):
    r = R[i]
    for j in range(i - 1, max(i - 12, 2), -1):
        a, c = R[j - 2], R[j]
        if r["e20"] > r["e50"] and c["l"] - a["h"] > r["atr"] * 0.3:
            return 1 if r["l"] <= c["l"] < r["c"] and R[i - 1]["l"] > c["l"] else 0
        if r["e20"] < r["e50"] and a["l"] - c["h"] > r["atr"] * 0.3:
            return -1 if r["h"] >= c["h"] > r["c"] and R[i - 1]["h"] < c["h"] else 0
    return 0


def order_block(R, i):
    r = R[i]
    for j in range(i - 3, max(i - 30, 21), -1):
        side = channel(R, j)
        if not side:
            continue
        for k in range(j - 1, j - 8, -1):
            b = R[k]
            if (b["c"] - b["o"]) * side < 0:
                edge = b["h"] if side > 0 else b["l"]
                near = r["l"] if side > 0 else r["h"]
                before = R[i - 1]["l"] if side > 0 else R[i - 1]["h"]
                touched = (near - edge) * side <= 0 < (before - edge) * side
                return side if touched and (r["c"] - edge) * side > 0 else 0
        return 0
    return 0


def retest(R, i):
    r = R[i]
    for j in range(i - 2, max(i - 8, 21), -1):
        side = channel(R, j)
        if side:
            level = R[j]["hh"] if side > 0 else R[j]["ll"]
            near = r["l"] if side > 0 else r["h"]
            ok = (near - level) * side <= r["atr"] * 0.3 and (r["c"] - level) * side > 0
            return side if ok and (r["c"] - r["o"]) * side > 0 else 0
    return 0


def gap_fill(R, i):
    r = R[i]
    p = r["prev"]
    if not p or r["n"] != 2:
        return 0
    gap = r["open_day"] - p["c"]
    if gap > 10 and p["c"] < r["c"] < r["open_day"]:
        return -1
    if gap < -10 and p["c"] > r["c"] > r["open_day"]:
        return 1
    return 0


STRATEGIES = {
    "كسر أول 5 دقائق": orb5, "كسر أول 15 دقيقة": orb15, "فشل كسر الافتتاح": failed_orb,
    "سحب سيولة أمس": sweep_prev, "كسر قمة وقاع أمس": break_prev, "ارتداد المتوسط 20": pull20,
    "ارتداد المتوسط 50": pull50, "تقاطع 9 و 21": ema_cross, "انعكاس RSI": rsi_turn,
    "رجوع بولنجر": bands, "كسر قناة 20 شمعة": channel, "الشمعة الابتلاعية": engulf,
    "ملء فجوة FVG": fvg, "ارتداد OB": order_block, "كسر وإعادة اختبار": retest,
    "تعبئة فجوة الافتتاح": gap_fill,
}


# ---------- الاختبار ----------

def simulate(R, signal):
    """صفقة واحدة مفتوحة لكل استراتيجية. إذا لمس الوقف والهدف بنفس الشمعة تحسب خسارة."""
    trades, t = [], None
    for i in range(60, len(R)):
        r = R[i]
        end = r["t"].hour * 60 + r["t"].minute + 5
        if t:
            s = t["side"]
            low, high = (r["l"], r["h"]) if s > 0 else (r["h"], r["l"])
            price = None
            if r["t"].date() != t["time"].date():
                price = R[i - 1]["c"]
            elif (low - t["stop"]) * s <= 0:
                price = t["stop"]
            elif (high - t["target"]) * s >= 0:
                price = t["target"]
            elif end >= 960:
                price = r["c"]
            if price is None:
                continue
            t.update(exit=price, points=(price - t["entry"]) * s - COST)
            t = None
        if 575 < end <= 930:
            s = signal(R, i)
            if s:
                risk = max(r["atr"] * STOP_ATR, MIN_STOP)
                t = {"side": s, "time": r["t"], "entry": r["c"], "stop": r["c"] - s * risk,
                     "target": r["c"] + s * risk * REWARD, "exit": None}
                trades.append(t)
    return trades


def stats(trades):
    done = [t["points"] for t in trades if t["exit"] is not None]
    won = sum(p for p in done if p > 0)
    lost = -sum(p for p in done if p <= 0)
    return {"n": len(done), "wins": sum(p > 0 for p in done), "points": won - lost,
            "factor": won / lost if lost else (9.9 if won else 0)}


def judge(trades):
    """معتمدة إذا نجحت على كامل الفترة وبقيت موجبة في آخر ثلثها."""
    done = [t for t in trades if t["exit"] is not None]
    s = stats(done)
    recent = stats(done[len(done) * 2 // 3:])
    s["ok"] = (s["n"] >= MIN_TRADES and s["points"] > 0 and s["factor"] >= MIN_FACTOR
               and recent["points"] > 0)
    return s


def rate(s):
    return f"{s['wins'] * 100 // s['n']}%" if s["n"] else "-"


# ---------- التقارير ----------

def report(R, title):
    today = R[-1]["t"].date()
    monday = today - timedelta(days=today.weekday())
    rows = []
    for name, signal in STRATEGIES.items():
        trades = simulate(R, signal)
        week = stats([t for t in trades if t["time"].date() >= monday])
        rows.append((name, judge(trades), week))
    rows.sort(key=lambda x: (not x[1]["ok"], -x[1]["points"]))
    days = len({r["t"].date() for r in R})
    lines = [f"📊 {title}", f"اختبار آخر {days} يوم تداول على SPX (فريم 5 دقائق)", ""]
    for name, s, w in rows:
        lines += [
            f"{'✅ معتمدة' if s['ok'] else '🧪 تحت الاختبار'} | {name}",
            f"الفترة: {s['n']} صفقة، نجاح {rate(s)}، {s['points']:+.0f} نقطة",
            f"هذا الأسبوع: {w['n']} صفقة، {w['wins']} ربح، {w['n'] - w['wins']} خسارة، "
            f"{w['points']:+.0f} نقطة",
            "",
        ]
    lines.append("النتائج محسوبة بإعادة تطبيق القواعد على الأسعار، وليست تنفيذا فعليا ولا عقود أوبشن.")
    ai_bot.send("\n".join(lines))


def preview(state, title, live):
    """التشغيل اليدوي: يختبر كل الاستراتيجيات ويرسل التقرير."""
    R = load()
    if len(R) < 200:
        raise RuntimeError("البيانات من Yahoo غير كافية")
    report(prepare(R), "تقرير الاستراتيجيات")


# ---------- التشغيل المباشر ----------

def opinion(R, side):
    prompt = (f"إشارة {side} على SPX. آخر شموع 5 دقائق (وقت، فتح، أعلى، أدنى، إغلاق):\n"
              f"{ai_bot.table(R, 30)}\n"
              'أعد JSON فقط: {"note": "قراءتك للشارت: مع الإشارة أو ضدها ولماذا، في جملة"}')
    try:
        return str(ai_bot.ask_gemini([{"text": prompt}]).get("note", ""))
    except Exception as e:
        print("AI error:", e)
        return ""


def delay(row):
    seconds = max(int((ai_bot.now_ny() - row["t"]).total_seconds()) - 300, 0)
    close = row["t"] + timedelta(minutes=5) - timedelta(hours=1)  # شيكاغو
    return f"🕯 شمعة {close:%H:%M} شيكاغو | ⏱ التأخير {seconds // 60} د {seconds % 60} ث"


def entry_message(R, name, t, s):
    call = t["side"] > 0
    note = opinion(R, "CALL" if call else "PUT")
    lines = [
        "🟢 ادخل CALL" if call else "🔴 ادخل PUT",
        f"الدخول: {t['entry']:,.1f}",
        f"الوقف: {t['stop']:,.1f}",
        f"الهدف: {t['target']:,.1f}",
        f"سجلها: {s['n']} صفقة، نجاح {rate(s)}، {s['points']:+.0f} نقطة",
        delay(R[-1]),
    ]
    if note:
        lines.append(f"رأي المحلل: {note}")
    lines.append(f"🤖 {name}")
    return "\n".join(lines)


def market_step(state):
    now = ai_bot.now_ny()
    minutes = now.hour * 60 + now.minute
    if now.weekday() > 4 or not 575 <= minutes <= 970:
        return
    slot = f"{now:%Y-%m-%d} {minutes // 5}"
    if state.get("slot") == slot or (now.minute % 5 == 0 and now.second < 40):
        return
    state["slot"] = slot
    R = load()
    if len(R) < 200 or R[-1]["t"].date() != now.date():
        return
    prepare(R)
    today = f"{now:%Y-%m-%d}"
    results = {name: simulate(R, signal) for name, signal in STRATEGIES.items()}
    # الاعتماد من نتائج الأيام السابقة فقط، فلا يتغير أثناء اليوم
    scores = {name: judge([t for t in trades if t["time"].date() < now.date()])
              for name, trades in results.items()}
    approved = [name for name, s in scores.items() if s["ok"]]
    if state.get("sday") != today:
        state.update(sday=today, sent={})
        names = "\n".join(f"• {n}" for n in approved) or "لا توجد، لن أرسل صفقات اليوم"
        ai_bot.send(f"📋 الاستراتيجيات المعتمدة اليوم:\n{names}")
    sent = state["sent"]
    for name in approved:
        for t in results[name]:
            if t["time"].date() != now.date():
                continue
            key = f"{name} {t['time']:%H:%M}"
            if key not in sent and t["time"] == R[-1]["t"] and t["exit"] is None:
                ai_bot.send(entry_message(R, name, t, scores[name]))
                sent[key] = "open"
            elif sent.get(key) == "open" and t["exit"] is not None:
                points = (t["exit"] - t["entry"]) * t["side"]
                mark = "✅ ربح" if points > 0 else "❌ خسارة"
                side = "CALL" if t["side"] > 0 else "PUT"
                ai_bot.send(f"{mark}: اخرج من {side}\nمن {t['entry']:,.1f} إلى {t['exit']:,.1f} "
                            f"({points:+.1f} نقطة)\n{delay(R[-1])}\n🤖 {name}")
                sent[key] = "done"
    last = R[-1]["t"]
    if now.weekday() == 4 and last.hour == 15 and last.minute == 55 and state.get("weekly") != today:
        report(R, "تقرير نهاية الأسبوع")
        state["weekly"] = today


ai_bot.analyze = preview
ai_bot.market_step = market_step
ai_bot.handle_messages = lambda state: None

if __name__ == "__main__":
    ai_bot.main()
