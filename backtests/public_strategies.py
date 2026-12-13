"""اختبار استراتيجيتين منشورتين على أسهمنا. لا يرسل رسائل. النتيجة في stats/public_strategies.md

1) الزخم اللحظي (Zarattini, Aziz, Barbon 2024): دخول عند خروج السعر من "منطقة الضجيج".
2) الليلة: شراء عند الإغلاق وبيع عند الافتتاح.
القواعد ثابتة من قبل الاختبار، وما فيه ضبط أرقام على النتائج.
"""
import statistics as st
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
STOCKS = ["SPY", "QQQ", "TSLA", "META", "AMD", "NVDA", "MU", "AAPL", "MSFT", "SNDK"]
COST_SIDE = 0.0002      # تكلفة وانزلاق لكل جهة (0.02%)
LOOKBACK = 14


def yahoo(symbol, interval, span):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"interval": interval, "range": span},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c, v in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"]):
        if None not in (o, h, l, c):
            out.append((datetime.fromtimestamp(t, NY), o, h, l, c, v or 0))
    return out


def t_stat(xs):
    if len(xs) < 3 or st.stdev(xs) == 0:
        return 0.0
    return st.mean(xs) / (st.stdev(xs) / len(xs) ** 0.5)


def summary(xs):
    """xs: صافي كل صفقة كنسبة. يرجع أعمدة: عدد، نجاح، متوسط%، t"""
    if not xs:
        return "0 | - | - | -"
    win = 100 * sum(x > 0 for x in xs) / len(xs)
    return f"{len(xs)} | {win:.0f}% | {100 * st.mean(xs):+.3f}% | {t_stat(xs):+.1f}"


def momentum(symbol, interval, span, minutes):
    days = {}
    for d, o, h, l, c, v in yahoo(symbol, interval, span):
        start = d.hour * 60 + d.minute
        if 570 <= start < 960:
            days.setdefault(d.date(), []).append((min(start + minutes, 960), o, h, l, c, v))
    keys = sorted(days)
    trades = []
    for i in range(LOOKBACK, len(keys)):
        day, prev_close = days[keys[i]], days[keys[i - 1]][-1][4]
        day_open = day[0][1]
        past = {}
        for k in keys[i - LOOKBACK:i]:
            first = days[k][0][1]
            for bar in days[k]:
                past.setdefault(bar[0], []).append(abs(bar[4] / first - 1))
        pv = vol = 0.0
        side, entry = 0, 0.0
        for end, o, h, l, c, v in day:
            pv += (h + l + c) / 3 * v
            vol += v
            check = 600 <= end < 960 and (end % 30 == 0)
            if not check or vol == 0 or len(past.get(end, [])) < LOOKBACK // 2:
                continue
            sigma, vwap = st.mean(past[end]), pv / vol
            upper = max(day_open, prev_close) * (1 + sigma)
            lower = min(day_open, prev_close) * (1 - sigma)
            out = (side == 1 and c < max(upper, vwap)) or (side == -1 and c > min(lower, vwap))
            if out:
                trades.append((keys[i], side * (c / entry - 1) - 2 * COST_SIDE))
                side = 0
            if side == 0:
                if c > upper and c > vwap:
                    side, entry = 1, c
                elif c < lower and c < vwap:
                    side, entry = -1, c
        if side:
            trades.append((keys[i], side * (day[-1][4] / entry - 1) - 2 * COST_SIDE))
    return trades


def overnight(symbol):
    rows = yahoo(symbol, "1d", "10y")
    res = {"كل ليلة": [], "بعد يوم صاعد": [], "بعد يوم نازل": [], "إغلاق قرب القمة": [],
           "إغلاق قرب القاع": [], "فوق متوسط 20": [], "ليلة الخميس": []}
    day_moves, gaps = [], []
    for i in range(20, len(rows) - 1):
        d, o, h, l, c, _ = rows[i]
        nxt = rows[i + 1][1]
        r = nxt / c - 1 - 2 * COST_SIDE
        pos = (c - l) / (h - l) if h > l else 0.5
        rules = {"كل ليلة": True, "بعد يوم صاعد": c > o, "بعد يوم نازل": c < o,
                 "إغلاق قرب القمة": pos >= 0.8, "إغلاق قرب القاع": pos <= 0.2,
                 "فوق متوسط 20": c > st.mean(x[4] for x in rows[i - 19:i + 1]), "ليلة الخميس": d.weekday() == 3}
        for name, ok in rules.items():
            if ok:
                res[name].append((d.date(), r))
        day_moves.append(c / o - 1)
        gaps.append(abs(nxt / c - 1))
    return res, day_moves, gaps, rows[20][0].date(), rows[-1][0].date()


def split(trades):
    """آخر ثلث من الأيام منفصل حتى نشوف هل النتيجة باقية"""
    dates = sorted({d for d, _ in trades})
    if not dates:
        return [], []
    cut = dates[len(dates) * 2 // 3]
    return [r for d, r in trades if d < cut], [r for d, r in trades if d >= cut]


def main():
    head = "| السهم | صفقات | نجاح | متوسط الصافي | t | آخر ثلث: صفقات | نجاح | متوسط | t |\n|" + "---|" * 9
    out = ["# اختبار استراتيجيات منشورة", "",
           "الأرقام حركة **السهم نفسه** بعد تكلفة 0.04% للصفقة، مو ربح عقد الأوبشن.",
           "t أقل من 2 تقريباً = ممكن تكون صدفة.", ""]
    for title, args in [("الزخم اللحظي، شموع ساعة (سنتين)", ("60m", "730d", 60)),
                        ("الزخم اللحظي، شموع 5 دقايق (60 يوم)", ("5m", "60d", 5))]:
        out += [f"## {title}", "", head]
        for s in STOCKS:
            try:
                tr = momentum(s, *args)
                _, last = split(tr)
                out.append(f"| {s} | {summary([r for _, r in tr])} | {summary(last)} |")
            except Exception as e:  # سهم واحد ما يوقف الباقي
                out.append(f"| {s} | تعذر: {type(e).__name__} |")
        out.append("")
    out += ["## الليلة: شراء الإغلاق وبيع الافتتاح (حتى 10 سنين)", ""]
    for s in STOCKS:
        try:
            res, moves, gaps, a, b = overnight(s)
        except Exception as e:
            out += [f"### {s}: تعذر ({type(e).__name__})", ""]
            continue
        out += [f"### {s} ({a} إلى {b})",
                f"متوسط حركة النهار (فتح إلى إغلاق): {100 * st.mean(moves):+.3f}% | "
                f"ليالي فجوتها أكبر من 2%: {100 * sum(g > 0.02 for g in gaps) / len(gaps):.0f}%", "",
                "| الشرط | ليالي | نجاح | متوسط الصافي | t | آخر ثلث: ليالي | نجاح | متوسط | t |", "|" + "---|" * 9]
        for name, tr in res.items():
            _, last = split(tr)
            out.append(f"| {name} | {summary([r for _, r in tr])} | {summary(last)} |")
        out.append("")
    with open("stats/public_strategies.md", "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
