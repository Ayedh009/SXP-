# -*- coding: utf-8 -*-
"""سيناريو حركة اليوم: يدور على أيام تشبه اليوم (القفزة وبداية الحركة) ويرسم مسارها المتوقع
على شارت ربع ساعة، وآخر اليوم يقارنه بالحركة الفعلية.

الأوامر: سيناريو اليوم — سيناريو نتائج
"""
import csv
import io
import json
import os
import statistics
from datetime import datetime, timedelta, time as dtime

import requests

STATE = "dayplan.json"
LOG = os.path.join("stats", "day_scenario.csv")
HEADER = ["date", "made_ny", "dir", "anchor", "predicted", "actual", "inside", "error", "flat_error", "verdict"]
BARS = 26               # شموع الربع ساعة في الجلسة
K = 10                  # عدد الأيام المشابهة
SIDE = 0.7              # يعطي اتجاه إذا 7 من 10 اتفقت
_HIST = {}


def parse(text):
    t = " ".join((text or "").strip(" .!؟?،").split("@")[0].replace("ـ", "").split())
    if t in ("سيناريو اليوم", "سيناريو يوم", "/day"):
        return "show"
    if t in ("سيناريو نتائج", "نتائج السيناريو"):
        return "stats"
    return None


def split_days(cs):
    days = {}
    for c in cs:
        if dtime(9, 30) <= c.t.time() < dtime(16, 0) and int(c.t.timestamp()) % 900 == 0:
            days.setdefault(c.t.date(), []).append(c)
    return days


def fetch(api):
    return split_days(api._fetch("%5EGSPC", "15m", "60d"))


def build(past, today, gap, prev_move, price=None):
    """past: قائمة أيام كاملة بالترتيب. today: شموع اليوم المغلقة (ممكن فاضية).
    gap: قفزة الافتتاح عن إغلاق أمس. prev_move: حركة أمس."""
    n = len(today)
    days = []                                   # (الأيام، القفزة، حركة اليوم اللي قبله)
    for i in range(2, len(past)):
        d, before = past[i], past[i - 1]
        days.append((d, d[0].o / before[-1].c - 1, before[-1].c / past[i - 2][-1].c - 1))
    if len(days) < 15 or n >= BARS:
        return None
    path = [c.c / today[0].o - 1 for c in today]
    gap_sd = statistics.pstdev(x[1] for x in days) or 1e-4
    prev_sd = statistics.pstdev(x[2] for x in days) or 1e-4
    step_sd = statistics.pstdev(x[0][-1].c / x[0][0].o - 1 for x in days) or 1e-4

    def distance(x):
        d, g, p = x
        score = abs(g - gap) / gap_sd
        if n:
            score += 2 * (sum((d[i].c / d[0].o - 1 - path[i]) ** 2 for i in range(n)) / n) ** 0.5 / step_sd
        else:
            score += 0.5 * abs(p - prev_move) / prev_sd
        return score

    near = sorted(days, key=distance)[:K]
    anchor = today[-1].c if n else price
    ref = lambda d: d[n - 1].c if n else d[0].o
    q = lambda vals: statistics.quantiles(vals, n=4)
    mid, low, high = [], [], []
    for i in range(n, BARS):
        a, b, c = q([d[i].c / ref(d) - 1 for d, _, _ in near])
        low.append(anchor * (1 + a))
        mid.append(anchor * (1 + b))
        high.append(anchor * (1 + c))
    up = sum(d[-1].c > ref(d) for d, _, _ in near)
    side = 1 if up >= SIDE * len(near) else -1 if up <= (1 - SIDE) * len(near) else 0
    top = anchor * (1 + statistics.median(max(x.h for x in d[n:]) / ref(d) - 1 for d, _, _ in near))
    bottom = anchor * (1 + statistics.median(min(x.l for x in d[n:]) / ref(d) - 1 for d, _, _ in near))
    return {"n": n, "anchor": anchor, "mid": mid, "low": low, "high": high, "side": side, "up": up,
            "of": len(near), "top": top, "bottom": bottom}


def grade(plan, day):
    """يقارن السيناريو بشموع اليوم الفعلية."""
    rest = day[plan["n"]:BARS]
    if not rest:
        return None
    pairs = list(zip(rest, plan["mid"], plan["low"], plan["high"]))
    actual = rest[-1].c
    inside = sum(lo <= c.c <= hi for c, _, lo, hi in pairs) / len(pairs)
    error = sum(abs(c.c - m) for c, m, _, _ in pairs) / len(pairs)
    flat = sum(abs(c.c - plan["anchor"]) for c, _, _, _ in pairs) / len(pairs)
    way = None if not plan["side"] else (actual - plan["anchor"]) * plan["side"] > 0
    calm = plan["low"][-1] <= actual <= plan["high"][-1]        # للمتذبذب: أغلق داخل النطاق
    good = (inside >= 0.5) + (calm if way is None else way)
    verdict = "صح" if good == 2 else "جزئي" if good == 1 else "خطأ"
    return {"actual": actual, "inside": inside, "error": error, "flat_error": flat, "way": way,
            "verdict": verdict}


def text(plan, when):
    way = {1: "صاعد 🟢", -1: "هابط 🔴", 0: "متذبذب ⚪"}[plan["side"]]
    return "\n".join([
        f"🧭 سيناريو {when}",
        f"• الميل: {way} ({plan['up']} من {plan['of']} أيام مشابهة أغلقت أعلى)",
        f"• الإغلاق المتوقع: {plan['mid'][-1]:,.0f} (بين {plan['low'][-1]:,.0f} و {plan['high'][-1]:,.0f})",
        f"• ممكن يوصل فوق {plan['top']:,.0f} وتحت {plan['bottom']:,.0f}",
        "تقدير من أيام سابقة، مو توصية"])


def draw(plan, today, day=None):
    """today: شموع وقت عمل السيناريو. day: اليوم كامل بعد الإغلاق للمقارنة."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5))
    for i, c in enumerate(day or today):
        color = "#0a8f55" if c.c >= c.o else "#c62828"
        ax.vlines(i, c.l, c.h, color=color, lw=0.9)
        ax.vlines(i, min(c.o, c.c), max(c.o, c.c), color=color, lw=5)
    n = plan["n"]
    xs = list(range(n - 1, BARS))
    add = lambda ys: [plan["anchor"]] + ys
    ax.fill_between(xs, add(plan["low"]), add(plan["high"]), color="#1565c0", alpha=0.12)
    ax.plot(xs, add(plan["mid"]), color="#1565c0", lw=2, ls="--")
    ticks = list(range(0, BARS, 4))
    start = datetime(2000, 1, 1, 9, 30)
    ax.set_xticks(ticks, [f"{start + timedelta(minutes=15 * i):%H:%M}" for i in ticks])
    ax.set_xlim(-1.5, BARS)
    ax.set_title("SPX 15m day scenario" + (" vs actual" if day else "") + " (New York)")
    ax.grid(alpha=0.2)
    ax.yaxis.tick_right()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    plt.close(fig)
    return buf.getvalue()


def photo(token, chats, png, caption):
    for chat in chats:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                          data={"chat_id": chat, "caption": caption},
                          files={"photo": ("day.png", png, "image/png")}, timeout=40)
        except Exception as e:
            print("day photo:", type(e).__name__)


def _make(days, now, price=None):
    """سيناريو من بيانات اللحظة. price: سعر العقود الآجلة (للجلسة الجاية)."""
    today_date = now.date()
    past = [d for k, d in sorted(days.items())
            if len(d) >= BARS and (k < today_date or (k == today_date and now.time() >= dtime(16, 0)))]
    today = [c for c in days.get(today_date, []) if c.t + timedelta(minutes=15) <= now]
    if now.time() >= dtime(16, 0) or now.weekday() >= 5:
        today = []
    if len(past) < 3:
        return None, today
    prev_move = past[-1][-1].c / past[-2][-1].c - 1
    if today:
        gap = today[0].o / past[-1][-1].c - 1
    else:
        price = price or past[-1][-1].c
        gap = price / past[-1][-1].c - 1
    return build(past, today, gap, prev_move, price), today


def stats_text():
    try:
        with open(LOG, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        rows = []
    if not rows:
        return "📒 ما فيه نتائج سيناريو للحين، أول نتيجة بعد إغلاق السوق."
    count = lambda v: sum(r["verdict"] == v for r in rows)
    sided = [r for r in rows if r["dir"] != "0"]
    hit = sum((float(r["actual"]) - float(r["anchor"])) * int(r["dir"]) > 0 for r in sided)
    return "\n".join([f"📒 نتائج سيناريو اليوم ({len(rows)} يوم)",
                      f"✅ صح {count('صح')} | 🟡 جزئي {count('جزئي')} | ❌ خطأ {count('خطأ')}",
                      f"الاتجاه صح: {hit} من {len(sided)}"])


def reply(api, now, token, chat, send, price=None, night=False):
    """رد على «سيناريو اليوم»."""
    plan, today = _make(fetch(api), now, price)
    if not plan:
        send("⏸️ ما أقدر أبني سيناريو الحين (البيانات ما تكفي أو الجلسة خلصت).", chat)
        return
    when = "الجلسة الجاية" if night or not today else "باقي اليوم"
    photo(token, [chat], draw(plan, today), text(plan, when))


def _save(state):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def tick(api, now, token, chats, send):
    """9:45 يرسل سيناريو اليوم ويحفظه، وبعد 4:05 يفحصه."""
    if now.weekday() >= 5:
        return
    try:
        with open(STATE, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    date = str(now.date())
    if dtime(9, 45) <= now.time() < dtime(10, 30) and state.get("date") != date:
        plan, today = _make(fetch(api), now)
        if plan and today:
            _save({"date": date, "made": f"{now:%H:%M}", "plan": plan, "scored": False})
            photo(token, chats, draw(plan, today), text(plan, "اليوم"))
    elif now.time() >= dtime(16, 5) and state.get("date") == date and not state.get("scored"):
        day = fetch(api).get(now.date(), [])
        if len(day) < BARS and now.time() < dtime(16, 20):
            return
        plan = state["plan"]
        g = grade(plan, day)
        if not g:
            return
        state["scored"] = True
        _save(state)
        os.makedirs("stats", exist_ok=True)
        new = not os.path.exists(LOG)
        with open(LOG, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=HEADER)
            if new:
                w.writeheader()
            w.writerow({"date": date, "made_ny": state["made"], "dir": plan["side"],
                        "anchor": f"{plan['anchor']:.2f}", "predicted": f"{plan['mid'][-1]:.2f}",
                        "actual": f"{g['actual']:.2f}", "inside": f"{g['inside']:.2f}",
                        "error": f"{g['error']:.2f}", "flat_error": f"{g['flat_error']:.2f}",
                        "verdict": g["verdict"]})
        mark = {"صح": "✅", "جزئي": "🟡", "خطأ": "❌"}[g["verdict"]]
        way = "بدون اتجاه" if g["way"] is None else "صح" if g["way"] else "خطأ"
        photo(token, chats, draw(plan, day[:plan["n"]], day), "\n".join([
            f"{mark} نتيجة سيناريو اليوم: {g['verdict']}",
            f"• المتوقع {plan['mid'][-1]:,.0f} | أغلق {g['actual']:,.0f}",
            f"• الاتجاه: {way}",
            f"• السعر داخل النطاق المتوقع: {g['inside'] * 100:.0f}% من اليوم"]))
