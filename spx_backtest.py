import os, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
COST = 1.0          # تكلفة مفترضة بالنقاط لكل صفقة
MIN_RR = 2.0        # أقل عائد مقابل المخاطرة
MIN_BODY = 0.60     # جسم شمعة الكسر
WAIT_BREAK = 6      # شموع انتظار كسر الهيكل
WAIT_FILL = 6       # شموع انتظار رجوع السعر للفجوة


def fetch(interval, rng, sec):
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
                     params={"interval": interval, "range": rng},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    now = time.time()
    return [(t, o, h, l, c) for t, o, h, l, c in
            zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])
            if None not in (o, h, l, c) and t + sec <= now]


def day_of(t):
    return datetime.fromtimestamp(t, NY).date()


def trend_map(c, hourly, sec):
    """اتجاه الساعة: آخر إغلاق ساعة مقارنة بمتوسط 50، من الشموع المغلقة فقط"""
    marks, ema = [], None
    for n, (t, *_, close) in enumerate(hourly):
        ema = close if ema is None else ema + (close - ema) * 2 / 51
        if n >= 50:
            end = datetime.fromtimestamp(t, NY).replace(hour=16, minute=0).timestamp()
            marks.append((min(t + 3600, end), 1 if close > ema else -1))
    out, j, cur = [], 0, 0
    for t, *_ in c:
        while j < len(marks) and marks[j][0] <= t + sec:
            cur = marks[j][1]
            j += 1
        out.append(cur)
    return out


def levels_at(c, i, prev):
    highs, lows = [], []
    if prev:
        highs.append(prev[0])
        lows.append(prev[1])
    for k in range(i - 4, max(3, i - 80), -1):
        w = c[k - 3:k + 4]
        if len(highs) < 6 and c[k][2] == max(x[2] for x in w):
            highs.append(c[k][2])
        if len(lows) < 6 and c[k][3] == min(x[3] for x in w):
            lows.append(c[k][3])
    return highs, lows


def backtest(c, trend, mode, intraday=True):
    trades, setup, order, trade = [], None, None, None
    prev, today, cur = None, None, None
    for i, (t, o, h, l, cl) in enumerate(c):
        d_now = day_of(t)
        if d_now != cur:
            prev, today, cur = today, (h, l), d_now
            if intraday:
                setup = order = None
        else:
            today = (max(today[0], h), min(today[1], l))
        last_bar = i + 1 == len(c) or (intraday and day_of(c[i + 1][0]) != d_now)
        filled_now = False

        if order:
            d = order["dir"]
            touched = l <= order["entry"] if d == 1 else h >= order["entry"]
            if touched:
                price = min(o, order["entry"]) if d == 1 else max(o, order["entry"])
                if (price - order["stop"]) * d > 0:
                    trade = dict(order, entry=price)
                    filled_now = True
                order = None
            elif (h >= order["target"] if d == 1 else l <= order["target"]) or i - order["i"] >= WAIT_FILL:
                order = None  # فات الدخول، ما نطارد

        if trade:
            d, price = trade["dir"], None
            if l <= trade["stop"] if d == 1 else h >= trade["stop"]:
                gap = not filled_now and (o - trade["stop"]) * d < 0
                price = o if gap else trade["stop"]
            elif not filled_now and (h >= trade["target"] if d == 1 else l <= trade["target"]):
                price = trade["target"]
            elif last_bar:
                price = cl
            if price is not None:
                gross = (price - trade["entry"]) * d
                trades.append({"time": trade["time"], "gross": gross, "net": gross - COST,
                               "with": trade["with"]})
                trade = None
            continue

        if order or last_bar or i < 20:
            continue

        highs, lows = levels_at(c, i, prev)
        if setup:
            d = setup["dir"]
            setup["ext"] = min(setup["ext"], l) if d == 1 else max(setup["ext"], h)
            body = abs(cl - o) / (h - l) if h > l else 0
            if i - setup["i"] > WAIT_BREAK:
                setup = None
            elif (cl - setup["brk"]) * d > 0 and (cl - o) * d > 0 and body >= MIN_BODY:
                entry = cl if mode == "close" else None
                if mode == "fvg":
                    for k in (i, i - 1, i - 2):
                        a, b = c[k - 2], c[k]
                        if d == 1 and b[3] > a[2]:
                            entry = b[3]
                            break
                        if d == -1 and b[2] < a[3]:
                            entry = b[2]
                            break
                if entry is not None:
                    risk = (entry - setup["ext"]) * d
                    ahead = [x for x in (highs if d == 1 else lows) if (x - cl) * d > 0]
                    ahead = [x for x in ahead if risk > 0 and (x - entry) * d / risk >= MIN_RR]
                    if ahead:
                        plan = {"dir": d, "i": i, "time": t, "entry": entry, "stop": setup["ext"],
                                "target": min(ahead) if d == 1 else max(ahead),
                                "with": trend[i] == d}
                        if mode == "fvg":
                            order = plan
                        else:
                            trade = plan
                setup = None
                continue
        if not setup:
            recent = c[i - 5:i + 1]
            pc = c[i - 1][4]
            for d, lvls in ((1, lows), (-1, highs)):
                for lvl in lvls:
                    swept = (l < lvl < cl and pc > lvl) if d == 1 else (h > lvl > cl and pc < lvl)
                    if swept and not setup:
                        brk = max(x[2] for x in recent) if d == 1 else min(x[3] for x in recent)
                        setup = {"dir": d, "i": i, "brk": brk, "ext": l if d == 1 else h}
    return trades


def line(x):
    if not x:
        return "لا توجد صفقات"
    n = len(x)
    wins = sum(t["net"] > 0 for t in x)
    gross = sum(t["gross"] for t in x)
    net = sum(t["net"] for t in x)
    top = sum(sorted((t["net"] for t in x), reverse=True)[:2])
    return (f"{n} صفقة | رابحة {wins / n:.0%}\n"
            f"قبل التكلفة {gross:+.0f} | بعدها {net:+.0f} نقطة\n"
            f"بدون أفضل صفقتين {net - top:+.0f}")


def report(c, trend, title, intraday=True):
    cut = c[len(c) * 2 // 3][0]
    days = len({day_of(x[0]) for x in c})
    parts = [f"📊 SPX | {title} | {days} يوم تداول"]
    for mode, name in (("fvg", "دخول عند الفجوة FVG"), ("close", "دخول عند إغلاق الكسر")):
        all_t = backtest(c, trend, mode, intraday)
        with_t = [x for x in all_t if x["with"]]
        against = [x for x in all_t if not x["with"]]
        parts.append(f"\n🔹 {name} (مع الاتجاه)\n{line(with_t)}")
        parts.append(f"الفترة الأولى: {sum(x['net'] for x in with_t if x['time'] < cut):+.0f} | "
                     f"فترة التأكيد: {sum(x['net'] for x in with_t if x['time'] >= cut):+.0f}")
        parts.append(f"عكس الاتجاه (للمعلومة):\n{line(against)}")
    parts.append(f"\nالتكلفة المفترضة {COST} نقطة. هذي نقاط المؤشر مو ربح العقود.")
    return "\n".join(parts)


def send(text):
    print(text)
    for chat in os.environ["CHAT_ID"].split(","):
        r = requests.post(f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
                          data={"chat_id": chat.strip(), "text": text}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Telegram error {r.status_code}")


def main():
    hourly = fetch("1h", "730d", 3600)
    m15 = fetch("15m", "60d", 900)
    send(report(m15, trend_map(m15, hourly, 900), "15 دقيقة، الخروج قبل الإغلاق"))
    send(report(hourly, trend_map(hourly, hourly, 3600), "ساعة، الصفقة ممكن تبقى أيام", intraday=False))


if __name__ == "__main__":
    main()
