"""مختبر الاستراتيجيات: يجرب كل استراتيجية بعدة طرق، يعتمد الأفضل، ويتابع صفقاتها بالرد على رسالتها."""
from datetime import timedelta

import requests

import ai_bot

ai_bot.MODELS += ["gemini-3.6-flash", "gemini-3.8-flash"]
# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
ai_bot.SYSTEM_TAG = "🟣 نظام مختبر الاستراتيجيات"

MIN_AVG = 8         # أقل متوسط نقاط للصفقة حتى تعتمد
MAX_ACTIVE = 3      # أقصى عدد استراتيجيات ترسل صفقاتها
MIN_TRAIN = 10      # أقل عدد صفقات في فترة الاختيار
MIN_TEST = 5        # أقل عدد صفقات في فترة التأكيد
MIN_STOP = 5        # أقل وقف بالنقاط
STOP_ATR = 1.5      # الوقف = 1.5 من متوسط حركة الشمعة
COST = 0.5          # خصم انزلاق لكل صفقة (نقاط)

# طرق الخروج: مضاعف الهدف من الوقف، و 0 يعني وقف متحرك بدون هدف
EXITS = {"هدف 1.5 ضعف": 1.5, "هدف ضعفين": 2, "هدف 3 أضعاف": 3, "وقف متحرك": 0}
FILTERS = {"كل الإشارات": False, "مع الاتجاه العام": True}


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
    e9, e20, e21, e50, big = (ema(closes, n) for n in (9, 20, 21, 50, 240))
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
            e9=e9[i], e20=e20[i], e21=e21[i], e50=e50[i], big=big[i],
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

def signals(R, signal):
    return [0] * 60 + [signal(R, i) for i in range(60, len(R))]


def simulate(R, S, reward, with_trend):
    """صفقة واحدة مفتوحة. إذا لمس الوقف والهدف بنفس الشمعة تحسب بالوقف."""
    trades, t = [], None
    for i in range(60, len(R)):
        r = R[i]
        end = r["t"].hour * 60 + r["t"].minute + 5
        if t:
            s = t["side"]
            low, high = (r["l"], r["h"]) if s > 0 else (r["h"], r["l"])
            price, why = None, "time"
            if r["t"].date() != t["time"].date():
                price = R[i - 1]["c"]
            elif (low - t["stop"]) * s <= 0:
                price, why = t["stop"], "stop"
            elif reward and (high - t["target"]) * s >= 0:
                price, why = t["target"], "target"
            elif end >= 960:
                price = r["c"]
            if price is None:
                if (high - t["best"]) * s > 0:
                    t["best"] = high
                if not reward and (r["c"] - s * t["risk"] - t["stop"]) * s > 0:
                    t["stop"] = r["c"] - s * t["risk"]  # يتحرك مع إغلاق الشمعة
                continue
            t.update(exit=price, why=why, points=(price - t["entry"]) * s - COST,
                     minutes=int((r["t"] - t["time"]).total_seconds() // 60))
            t = None
        s = S[i]
        if s and 575 < end <= 930 and (not with_trend or (r["c"] - r["big"]) * s > 0):
            risk = max(r["atr"] * STOP_ATR, MIN_STOP)
            t = {"side": s, "time": r["t"], "entry": r["c"], "risk": risk,
                 "stop": r["c"] - s * risk, "target": r["c"] + s * risk * reward if reward else 0,
                 "best": r["c"], "exit": None}
            trades.append(t)
    return trades


def stats(trades):
    done = [t for t in trades if t["exit"] is not None]
    points = sum(t["points"] for t in done)

    def average_minutes(win):
        times = [t["minutes"] for t in done if (t["points"] > 0) == win and t["why"] != "time"]
        return round(sum(times) / len(times)) if times else 0

    return {"n": len(done), "wins": sum(t["points"] > 0 for t in done), "points": points,
            "avg": points / len(done) if done else 0,
            "win_time": average_minutes(True), "loss_time": average_minutes(False)}


def evaluate(R, S, before=None):
    """يختار أفضل طريقة من أول ثلثي الأيام ثم يتأكد منها على آخر ثلث."""
    days = sorted({r["t"].date() for r in R if before is None or r["t"].date() < before})
    split = days[len(days) * 2 // 3]
    best = None
    for exit_name, reward in EXITS.items():
        for filter_name, with_trend in FILTERS.items():
            trades = [t for t in simulate(R, S, reward, with_trend)
                      if before is None or t["time"].date() < before]
            train = stats([t for t in trades if t["time"].date() < split])
            rank = (train["n"] >= MIN_TRAIN, train["avg"])
            if best is None or rank > best["rank"]:
                best = {"rank": rank, "exit": exit_name, "filter": filter_name, "train": train,
                        "test": stats([t for t in trades if t["time"].date() >= split]),
                        "all": stats(trades)}
    train, test = best["train"], best["test"]
    best["ok"] = (train["n"] >= MIN_TRAIN and test["n"] >= MIN_TEST
                  and train["avg"] >= MIN_AVG and test["avg"] >= MIN_AVG)
    del best["rank"]
    return best


def choose(R, before=None):
    """يقيم كل الاستراتيجيات ويرجع النتائج مع أسماء المعتمدة."""
    found = {name: evaluate(R, signals(R, f), before) for name, f in STRATEGIES.items()}
    good = [n for n in found if found[n]["ok"]]
    good.sort(key=lambda n: -min(found[n]["train"]["avg"], found[n]["test"]["avg"]))
    return found, good[:MAX_ACTIVE]


def run(R, name, pick):
    return simulate(R, signals(R, STRATEGIES[name]), EXITS[pick["exit"]], FILTERS[pick["filter"]])


# ---------- الإرسال والتقارير ----------

def post(text, reply=None):
    """يرسل ويرجع رقم الرسالة لكل محادثة، ويرد على رسالة الصفقة إذا أعطي رقمها."""
    ids = {}
    for chat in ai_bot.CHATS:
        body = {"chat_id": chat, "text": ai_bot.clock.stamped(f"{ai_bot.SYSTEM_TAG}\n{text}")}
        if reply and chat in reply:
            body["reply_parameters"] = {"message_id": reply[chat],
                                        "allow_sending_without_reply": True}
        try:
            r = requests.post(f"{ai_bot.TG}/sendMessage", json=body, timeout=30)
            if r.ok:
                ids[chat] = r.json()["result"]["message_id"]
            else:
                print("telegram send failed", r.status_code)
        except requests.RequestException as e:
            print("telegram send error", type(e).__name__)
    return ids


def report(R, title):
    today = R[-1]["t"].date()
    monday = today - timedelta(days=today.weekday())
    found, active = choose(R)
    names = sorted(found, key=lambda n: (n not in active,
                                         -min(found[n]["train"]["avg"], found[n]["test"]["avg"])))
    days = len({r["t"].date() for r in R})
    lines = [f"📊 {title}", f"آخر {days} يوم تداول على SPX | شرط الاعتماد: متوسط {MIN_AVG} نقاط",
             f"المعتمدة: {len(active)} من {len(found)}", ""]
    for name in names:
        p = found[name]
        week = stats([t for t in run(R, name, p) if t["time"].date() >= monday])
        a, b, c = p["train"], p["test"], p["all"]
        lines += [
            f"{'✅ معتمدة' if name in active else '🧪 تحت الاختبار'} | {name}",
            f"أفضل طريقة: {p['exit']}، {p['filter']}",
            f"فترة الاختيار: {a['n']} صفقة، متوسط {a['avg']:+.1f}",
            f"فترة التأكيد: {b['n']} صفقة، متوسط {b['avg']:+.1f}",
            f"هذا الأسبوع: {week['n']} صفقة، {week['wins']} ربح، {week['n'] - week['wins']} خسارة، "
            f"{week['points']:+.0f} نقطة",
            f"متوسط المدة: للربح {c['win_time']} د | للخسارة {c['loss_time']} د",
            "",
        ]
    lines.append("النتائج محسوبة بإعادة تطبيق القواعد على الأسعار، وليست تنفيذا فعليا ولا عقود أوبشن.")
    ai_bot.send("\n".join(lines))


def preview(state, title, live):
    """التشغيل اليدوي: يختبر كل الاستراتيجيات ويرسل التقرير."""
    R = load()
    if len(R) < 500:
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


def entry_message(R, name, t, pick):
    call = t["side"] > 0
    c = pick["all"]
    note = opinion(R, "CALL" if call else "PUT")
    goal = (f"الهدف: {t['target']:,.1f} ({abs(t['target'] - t['entry']):.0f} نقطة)" if t["target"]
            else "الهدف: مفتوح، نمشي مع الوقف المتحرك")
    lines = [
        "🟢 ادخل CALL" if call else "🔴 ادخل PUT",
        f"الدخول: {t['entry']:,.1f}",
        f"الوقف: {t['stop']:,.1f} ({t['risk']:.0f} نقطة)",
        goal,
        f"سجلها: {c['n']} صفقة، نجاح {c['wins'] * 100 // max(c['n'], 1)}%، متوسط {c['avg']:+.1f}",
        f"عادة: للربح {c['win_time']} د | للخسارة {c['loss_time']} د",
        delay(R[-1]),
    ]
    if note:
        lines.append(f"رأي المحلل: {note}")
    lines.append(f"🤖 {name}")
    return "\n".join(lines)


def exit_message(R, name, t):
    points = (t["exit"] - t["entry"]) * t["side"]
    if t["why"] == "target":
        head = "✅ تحقق الهدف"
    elif t["why"] == "stop":
        head = "✅ خرجنا بالوقف المتحرك على ربح" if points > 0 else "❌ ضرب الوقف"
    else:
        head = "⏰ انتهى اليوم، اخرج"
    return (f"{head}\nمن {t['entry']:,.1f} إلى {t['exit']:,.1f} ({points:+.1f} نقطة)\n"
            f"⏳ المدة من الإشارة: {t['minutes']} دقيقة تقريبا\n{delay(R[-1])}\n🤖 {name}")


def progress_message(R, name, t):
    """متابعة مرة واحدة: نصف الطريق للهدف، أو انتقال الوقف المتحرك للدخول."""
    s = t["side"]
    passed = int((R[-1]["t"] - t["time"]).total_seconds() // 60)
    if t["target"]:
        if (t["best"] - t["entry"]) * s < (t["target"] - t["entry"]) * s / 2:
            return ""
        head = "📍 قطع نصف الطريق للهدف"
    else:
        if (t["stop"] - t["entry"]) * s < 0:
            return ""
        head = f"📍 الوقف المتحرك صار على الدخول أو أفضل: {t['stop']:,.1f}"
    return (f"{head}\nالسعر {R[-1]['c']:,.1f} ({(R[-1]['c'] - t['entry']) * s:+.1f} نقطة)\n"
            f"⏳ مضى {passed} دقيقة\n🤖 {name}")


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
    if len(R) < 500 or R[-1]["t"].date() != now.date():
        return
    prepare(R)
    today = f"{now:%Y-%m-%d}"
    if state.get("lab_day") != today:
        # الاعتماد من الأيام السابقة فقط، فلا يتغير أثناء اليوم
        found, active = choose(R, now.date())
        state.update(lab_day=today, live={}, picks={n: found[n] for n in active})
        names = "\n".join(f"• {n} ({found[n]['exit']}، {found[n]['filter']})" for n in active)
        post("📋 الاستراتيجيات المعتمدة اليوم:\n"
             + (names or f"لا توجد استراتيجية متوسطها {MIN_AVG} نقاط، لن أرسل صفقات اليوم"))
    live = state["live"]
    for name, pick in state["picks"].items():
        for t in run(R, name, pick):
            if t["time"].date() != now.date():
                continue
            key = f"{name} {t['time']:%H:%M}"
            sent = live.get(key)
            if sent is None:
                if t["time"] == R[-1]["t"] and t["exit"] is None:
                    ids = post(entry_message(R, name, t, pick))
                    live[key] = {"ids": ids, "half": False, "done": False}
            elif sent["done"]:
                continue
            elif t["exit"] is not None:
                post(exit_message(R, name, t), sent["ids"])
                sent["done"] = True
            elif not sent["half"]:
                text = progress_message(R, name, t)
                if text:
                    post(text, sent["ids"])
                    sent["half"] = True
    last = R[-1]["t"]
    if now.weekday() == 4 and last.hour == 15 and last.minute == 55 and state.get("weekly") != today:
        report(R, "تقرير نهاية الأسبوع")
        state["weekly"] = today


ai_bot.analyze = preview
ai_bot.market_step = market_step
ai_bot.handle_messages = lambda state: None

if __name__ == "__main__":
    ai_bot.main()
