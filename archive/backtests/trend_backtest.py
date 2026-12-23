"""أي طريقة تحدد مسار السوق أفضل؟ متوسط الساعة، متوسط 4 ساعات، أو كسر القمم والقيعان.
لا يرسل أي شي لتيليجرام، النتيجة في stats/trend_backtest.md"""
import csv, time
from bisect import bisect_right
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")


def fetch(interval, rng):
    for attempt in range(4):
        r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
                         params={"interval": interval, "range": rng},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        if r.status_code != 429:
            break
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        d = datetime.fromtimestamp(t, NY)
        if None not in (o, h, l, c) and 570 <= d.hour * 60 + d.minute < 960:
            out.append((d, o, h, l, c))
    return out


def group(bars, minutes):
    """يجمع شموع أصغر في شموع أكبر داخل نفس اليوم (بداية من 9:30)"""
    out, key = [], None
    for d, o, h, l, c in bars:
        k = (d.date(), (d.hour * 60 + d.minute - 570) // minutes)
        if k != key:
            out.append((d, o, h, l, c))
            key = k
        else:
            a = out[-1]
            out[-1] = (a[0], a[1], max(a[2], h), min(a[3], l), c)
    return out


def ema(vals, n):
    k, e = 2 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def ema_trend(cs):
    """نفس معادلة البوت (htf_bias)"""
    closes = [x[4] for x in cs[-120:]]
    if len(closes) < 30:
        return 0
    now, before = ema(closes, 20), ema(closes[:-3], 20)
    if closes[-1] > now and now > before:
        return 1
    if closes[-1] < now and now < before:
        return -1
    return 0


def break_trend(cs, k):
    """آخر كسر: إغلاق تحت آخر قاع = هابط، إغلاق فوق آخر قمة = صاعد.
    القمة/القاع تتأكد بعد k شموع على الجانبين (بدون نظر للمستقبل)."""
    hi = lo = None
    state = 0
    for i in range(len(cs)):
        j = i - k
        if j >= k:
            win = cs[j - k:i + 1]
            if cs[j][2] >= max(x[2] for x in win):
                hi = cs[j][2]
            if cs[j][3] <= min(x[3] for x in win):
                lo = cs[j][3]
        if hi is not None and cs[i][4] > hi:
            state = 1
        elif lo is not None and cs[i][4] < lo:
            state = -1
    return state


class Market:
    def __init__(self):
        self.m5 = fetch("5m", "60d")
        self.h1 = fetch("60m", "730d")
        self.m5t = [x[0] for x in self.m5]
        self.h1t = [x[0] for x in self.h1]
        self.cache = {}

    def views(self, i):
        """المسارات كما كانت معروفة عند إغلاق شمعة 5 دقايق رقم i"""
        if i in self.cache:
            return self.cache[i]
        d = self.m5[i][0]
        m = d.hour * 60 + d.minute
        start = d.replace(hour=(570 + (m - 570) // 60 * 60) // 60, minute=30, second=0)
        live = group(self.m5[bisect_right(self.m5t, start.replace(minute=29)):i + 1], 60)
        hours = self.h1[:bisect_right(self.h1t, start.replace(minute=29))][-600:] + live
        four = group(hours, 240)
        m15 = group(self.m5[max(0, i - 600):i + 1], 15)
        e1, e4 = ema_trend(hours), ema_trend(four)
        b15, b1, b4 = break_trend(m15, 3), break_trend(hours[-200:], 2), break_trend(four[-120:], 2)
        v = {"متوسط الساعة (الحالي)": e1,
             "متوسط 4 ساعات": e4,
             "متوسط الساعة و4 ساعات متفقين": e1 if e1 == e4 else 0,
             "كسر قمم/قيعان 15 دقيقة": b15,
             "كسر قمم/قيعان ساعة": b1,
             "كسر قمم/قيعان 4 ساعات": b4,
             "كسر 15 دقيقة و4 ساعات متفقين": b15 if b15 == b4 else 0}
        self.cache[i] = v
        return v


def atr5(m5, i):
    trs = [max(m5[j][2] - m5[j][3], abs(m5[j][2] - m5[j - 1][4]), abs(m5[j][3] - m5[j - 1][4]))
           for j in range(i - 13, i + 1)]
    return sum(trs) / len(trs)


def outcome(m5, i, side):
    """دخول على إغلاق الشمعة i: وقف 1R، عند 1R ينتقل الوقف للدخول، هدف 2R"""
    entry, day = m5[i][4], m5[i][0].date()
    risk = min(max(1.5 * atr5(m5, i), 6.0), 25.0)
    stop, hit1, last = entry - side * risk, False, entry
    for d, o, h, l, c in m5[i + 1:]:
        if d.date() != day:
            break
        worst, best = (l, h) if side == 1 else (h, l)
        if (worst - stop) * side <= 0:
            return 0.0 if hit1 else -1.0
        if (best - entry) * side >= 2 * risk:
            return 2.0
        if not hit1 and (best - entry) * side >= risk:
            hit1, stop = True, entry
        last = c
    return (last - entry) * side / risk


def stat(rs):
    if not rs:
        return "0 | - | - | -"
    wins = sum(r > 0 for r in rs)
    return f"{len(rs)} | {wins / len(rs) * 100:.0f}% | {sum(rs) / len(rs):+.2f} | {sum(rs):+.1f}"


def bots_section():
    mk = Market()
    m5 = mk.m5
    index = {d: i for i, d in enumerate(mk.m5t)}
    out = ["# اختبار تحديد المسار (SPX)", "",
           f"شموع 5 دقايق: {m5[0][0]:%Y-%m-%d} إلى {m5[-1][0]:%Y-%m-%d}", ""]

    # 1) صفقات البوت المسجلة
    trades, missing = [], 0
    for x in csv.DictReader(open("stats/trades.csv", encoding="utf-8")):
        d = datetime.strptime(f"{x['date']} {x['open_time']}" if "open_time" in x else
                              f"{x['date']} {x['open_time_ny']}", "%Y-%m-%d %H:%M").replace(tzinfo=NY)
        if d in index:
            trades.append((index[d], 1 if x["side"] == "CALL" else -1, float(x["r_multiple"])))
        else:
            missing += 1
    out += [f"## صفقات البوت المسجلة ({len(trades)} صفقة، {missing} بدون بيانات)", "",
            "تنحسب فقط الصفقة اللي مع المسار حسب كل طريقة.", "",
            "| الطريقة | العدد | رابحة | متوسط R | المجموع R | منها كول | منها بوت |",
            "|---|---|---|---|---|---|---|"]

    def trade_row(name, chosen):
        nc = sum(s == 1 for _, s, _ in chosen)
        out.append(f"| {name} | {stat([r for _, _, r in chosen])} | {nc} | {len(chosen) - nc} |")

    trade_row("بدون فلتر", trades)
    for name in mk.views(trades[-1][0]):
        trade_row(name, [t for t in trades if mk.views(t[0])[name] == t[1]])
    trades_today = m5[-1][0].date()
    out += ["", f"## آخر يوم ({trades_today}): قراءة كل طريقة (بتوقيت نيويورك)", ""]
    names = list(mk.views(len(m5) - 1))
    out += ["| الوقت | السعر | " + " | ".join(names) + " |", "|" + "---|" * (len(names) + 2)]
    word = {1: "صاعد", -1: "هابط", 0: "محايد"}
    for i, x in enumerate(m5):
        if x[0].date() == trades_today and x[0].minute == 25:
            out.append(f"| {x[0]:%H:%M} | {x[4]:.0f} | " + " | ".join(word[mk.views(i)[n]] for n in names) + " |")

    # 2) عينة كبيرة
    points = [i for i, x in enumerate(m5) if i > 700 and x[0].minute in (10, 40) and 10 <= x[0].hour < 15]
    days = sorted({m5[i][0].date() for i in points})
    mid = days[len(days) // 2]
    res = {(i, s): outcome(m5, i, s) for i in points for s in (1, -1)}
    out += ["", f"## عينة كبيرة: دخول كل نص ساعة مع المسار ({len(days)} يوم)", "",
            "وقف 1.5×ATR، تأمين الدخول عند 1R، هدف 2R. بدون تكلفة العقد.", "",
            "| الطريقة | العدد | رابحة | متوسط R | المجموع R | متوسط كول | متوسط بوت | النصف الأول | النصف الثاني |",
            "|---|---|---|---|---|---|---|---|---|"]

    def avg(rs):
        return f"{sum(rs) / len(rs):+.2f}" if rs else "-"

    def big_row(name, chosen):
        out.append(f"| {name} | {stat([res[k] for k in chosen])} | "
                   f"{avg([res[k] for k in chosen if k[1] == 1])} | {avg([res[k] for k in chosen if k[1] == -1])} | "
                   f"{avg([res[k] for k in chosen if m5[k[0]][0].date() < mid])} | "
                   f"{avg([res[k] for k in chosen if m5[k[0]][0].date() >= mid])} |")

    big_row("بدون مسار (كول وبوت كل مرة)", list(res))
    for name in names:
        big_row(name, [(i, mk.views(i)[name]) for i in points if mk.views(i)[name]])
    text = "\n".join(out) + "\n"
    open("stats/trend_backtest.md", "w", encoding="utf-8").write(text)
    print(text)


# ───── دقة المسار على سنتين: لليوم وللأسبوع ─────
def pivots_trend(cs, k=2):
    return break_trend(cs[-120:], k)


def read_trends(hours, days, day_bars):
    """كل طريقة تقرأ المسار من البيانات المعروفة لحظتها فقط.
    hours: شموع ساعة حتى الآن، days: الأيام المكتملة، day_bars: ساعات اليوم الحالي"""
    price = hours[-1][4]
    today = (day_bars[0][0], day_bars[0][1], max(x[2] for x in day_bars),
             min(x[3] for x in day_bars), price)
    daily = days[-150:] + [today]
    four = group(hours[-500:], 240)
    sign = lambda x: 1 if x > 0 else (-1 if x < 0 else 0)
    prev = days[-1]
    week = today[0].isocalendar()[:2]
    wk = [x for x in days[-6:] if x[0].isocalendar()[:2] == week]
    week_open = wk[0][1] if wk else today[1]
    e1, e4, ed = ema_trend(hours), ema_trend(four), ema_trend(daily)
    s4, sd = pivots_trend(four), pivots_trend(daily)
    above_open = sign(price - today[1])
    return {"متوسط الساعة": e1,
            "متوسط 4 ساعات": e4,
            "متوسط اليومي": ed,
            "قمم/قيعان 4 ساعات": s4,
            "قمم/قيعان يومي": sd,
            "فوق/تحت إغلاق أمس": sign(price - prev[4]),
            "فوق/تحت افتتاح اليوم": above_open,
            "فوق/تحت افتتاح الأسبوع": sign(price - week_open),
            "كسر قمة/قاع أمس": 1 if price > prev[2] else (-1 if price < prev[3] else 0),
            "اليومي و4 ساعات متفقين": ed if ed == e4 else 0,
            "4 ساعات وافتتاح اليوم متفقين": e4 if e4 == above_open else 0,
            "اليومي وافتتاح اليوم متفقين": ed if ed == above_open else 0,
            "الساعة و4 ساعات واليومي متفقين": e1 if e1 == e4 == ed else 0}


def corrections(hours):
    """كم وصل عمق التصحيح (نسبة فيبوناتشي من الموجة) قبل ما يكمل المسار؟"""
    four = group(hours, 240)
    depths, flips = [], 0
    state, start, end, bounce, hi, lo = 0, None, None, None, None, None
    for i, b in enumerate(four):
        j = i - 2
        if j >= 2:
            win = four[j - 2:i + 1]
            if four[j][2] >= max(x[2] for x in win):
                hi = four[j][2]
            if four[j][3] <= min(x[3] for x in win):
                lo = four[j][3]
        new = 1 if hi and b[4] > hi else (-1 if lo and b[4] < lo else state)
        if new != state:
            if state and bounce is not None and abs(bounce - end) > 0.2 * abs(start - end):
                flips += 1
            state = new
            start = lo if new == 1 else hi
            end, bounce = (b[2] if new == 1 else b[3]), None
            continue
        if not state or start is None:
            continue
        ext = b[2] if state == 1 else b[3]
        back = b[3] if state == 1 else b[2]
        if (ext - end) * state > 0:                      # قمة/قاع جديد
            if bounce is not None and start != end:
                d = (end - bounce) / (end - start)
                if d > 0.2:
                    depths.append(d)
                    start = bounce
            end, bounce = ext, None
        elif bounce is None or (back - bounce) * state < 0:
            bounce = back
    return depths, flips


def accuracy_section():
    hours = fetch("60m", "730d")
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
                     params={"interval": "1d", "range": "5y"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    daily = [(datetime.fromtimestamp(t, NY), o, h, l, c) for t, o, h, l, c in
             zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]
    by_day = {}
    for i, b in enumerate(hours):
        by_day.setdefault(b[0].date(), []).append(i)
    dates = sorted(by_day)
    closes = [hours[by_day[d][-1]][4] for d in dates]
    rows, di = [], 0                                     # (اليوم، القراءات، حركة اليوم، حركة الأسبوع)
    for n, d in enumerate(dates[30:], 30):
        while di < len(daily) and daily[di][0].date() < d:
            di += 1
        idx = by_day[d]
        for pos in range(min(5, len(idx) - 1)):
            i = idx[pos]
            price = hours[i][4]
            rest = hours[i + 1:idx[-1] + 1]
            day_move = (rest[-1][4] - price, max(x[2] for x in rest) - price, price - min(x[3] for x in rest))
            week_move = None
            if n + 5 < len(dates):
                fut = hours[i + 1:by_day[dates[n + 5]][-1] + 1]
                week_move = (closes[n + 5] - price, max(x[2] for x in fut) - price, price - min(x[3] for x in fut))
            v = read_trends(hours[max(0, i - 599):i + 1], daily[:di], [hours[k] for k in idx[:pos + 1]])
            rows.append((d, v, day_move, week_move))
    mid = dates[len(dates) // 2]
    out = ["# دقة تحديد المسار (سنتين)", "", f"{dates[30]} إلى {dates[-1]}، قراءة كل ساعة.",
           "«الدقة المتوازنة» = متوسط دقة الصاعد ودقة الهابط (50% = مثل رمي العملة).",
           "«مع/عكس» = متوسط أقصى حركة بالنقاط مع المسار وضده.", ""]

    def pct(x):
        return "-" if x is None else f"{x * 100:.0f}%"

    def balanced(sel, col):
        acc = []
        for side in (1, -1):
            m = [(x[col][0] * side) > 0 for x in sel if x[1] == side]
            acc.append(sum(m) / len(m) if m else None)
        return acc, (sum(acc) / 2 if None not in acc else None)

    for title, col in (("باقي اليوم", 2), ("خلال 5 أيام", 3)):
        out += [f"## {title}", "",
                "| الطريقة | قراءات | دقة الصاعد | دقة الهابط | المتوازنة | مع / عكس | النصف الأول | النصف الثاني |",
                "|---|---|---|---|---|---|---|---|"]
        for name in rows[0][1]:
            sel = [(x[0], x[1][name], x[2], x[3]) for x in rows if x[1][name] and x[col] is not None]
            (up, down), bal = balanced(sel, col)
            fav = sum(x[col][1] if x[1] == 1 else x[col][2] for x in sel) / len(sel)
            adv = sum(x[col][2] if x[1] == 1 else x[col][1] for x in sel) / len(sel)
            h1 = balanced([x for x in sel if x[0] < mid], col)[1]
            h2 = balanced([x for x in sel if x[0] >= mid], col)[1]
            out.append(f"| {name} | {len(sel)} | {pct(up)} | {pct(down)} | {pct(bal)} | "
                       f"{fav:.0f} / {adv:.0f} | {pct(h1)} | {pct(h2)} |")
        base = [x for x in rows if x[col] is not None]
        out += ["", f"مرجع: السوق أغلق أعلى في {pct(sum(x[col][0] > 0 for x in base) / len(base))} من القراءات.", ""]

    depths, flips = corrections(hours)
    n = len(depths) + flips
    out += ["## عمق التصحيح على 4 ساعات (فيبوناتشي)", "",
            f"{n} تصحيح: {len(depths)} أكمل بعده المسار، {flips} انقلب فيه المسار.", "",
            "| وين انتهى التصحيح قبل ما يكمل | العدد | النسبة من اللي كملوا |", "|---|---|---|"]
    for name, a, b in (("أقل من 38.2%", 0, .382), ("38.2% - 50%", .382, .5), ("50% - 61.8%", .5, .618),
                       ("61.8% - 78.6%", .618, .786), ("أكثر من 78.6%", .786, 99)):
        c = sum(a <= x < b for x in depths)
        out.append(f"| {name} | {c} | {pct(c / max(len(depths), 1))} |")
    text = "\n".join(out) + "\n"
    open("stats/trend_accuracy.md", "w", encoding="utf-8").write(text)
    print(text)


def main():
    accuracy_section()
    bots_section()


if __name__ == "__main__":
    main()
