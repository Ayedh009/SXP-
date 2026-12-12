import os, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
SYSTEM_TAG = "🧪 نظام الاختبار التاريخي"
COST = 1.0          # تكلفة مفترضة بالنقاط لكل صفقة
RR = 1.5            # الهدف = 1.5 ضعف المخاطرة
MIN_RISK = 3.0      # أقل مسافة للوقف بالنقاط
NAMES = {"S": "سحب السيولة", "O": "اختراق أول 5 دقايق", "P": "ارتداد مع الاتجاه"}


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


def backtest(c, trend, strat):
    trades, trade, cur, prev, today = [], None, None, None, None
    first, done, ema, n = None, set(), None, 0
    for i, (t, o, h, l, cl) in enumerate(c):
        old_ema = ema
        ema = cl if ema is None else ema + (cl - ema) * 2 / 21
        d_now = day_of(t)
        if d_now != cur:
            prev, today, cur = today, (h, l), d_now
            first, done, n = (h, l), set(), 0
        else:
            today = (max(today[0], h), min(today[1], l))
            n += 1
        last_bar = i + 1 == len(c) or day_of(c[i + 1][0]) != d_now

        if trade:
            d, price = trade["dir"], None
            if l <= trade["stop"] if d == 1 else h >= trade["stop"]:
                price = o if (o - trade["stop"]) * d < 0 else trade["stop"]
            elif h >= trade["target"] if d == 1 else l <= trade["target"]:
                price = trade["target"]
            elif last_bar:
                price = cl
            if price is not None:
                gross = (price - trade["entry"]) * d
                trades.append(dict(trade, gross=gross, net=gross - COST))
                trade = None
            continue

        if last_bar or n == 0 or i < 20:
            continue
        pc = c[i - 1][4]
        signal = None  # (الاتجاه، الوقف)

        if strat == "S":
            highs, lows = [first[0]], [first[1]]
            if prev:
                highs.append(prev[0])
                lows.append(prev[1])
            for k in range(i - 4, max(3, i - 80), -1):
                if c[k][2] == max(x[2] for x in c[k - 3:k + 4]):
                    highs.append(c[k][2])
                    break
            for k in range(i - 4, max(3, i - 80), -1):
                if c[k][3] == min(x[3] for x in c[k - 3:k + 4]):
                    lows.append(c[k][3])
                    break
            if any(l < x < cl and pc > x for x in lows):
                signal = (1, l - 0.5)
            elif any(h > x > cl and pc < x for x in highs):
                signal = (-1, h + 0.5)
        elif strat == "O":
            mid = (first[0] + first[1]) / 2
            if cl > first[0] and pc <= first[0] and 1 not in done:
                signal = (1, mid)
            elif cl < first[1] and pc >= first[1] and -1 not in done:
                signal = (-1, mid)
            if signal:
                done.add(signal[0])
        else:
            if trend[i] == 1 and l <= ema < cl and cl > o and pc > old_ema:
                signal = (1, l - 0.5)
            elif trend[i] == -1 and h >= ema > cl and cl < o and pc < old_ema:
                signal = (-1, h + 0.5)

        if signal:
            d, stop = signal
            risk = max((cl - stop) * d, MIN_RISK)
            trade = {"dir": d, "time": t, "day": d_now, "entry": cl, "stop": cl - d * risk,
                     "target": cl + d * RR * risk, "with": trend[i] == d}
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


def report(c, trend, strat):
    days = sorted({day_of(x[0]) for x in c})
    cut = days[len(days) * 2 // 3]
    x = backtest(c, trend, strat)
    early = sum(t["net"] for t in x if t["day"] < cut)
    late = sum(t["net"] for t in x if t["day"] >= cut)
    parts = [f"📊 SPX 5 دقايق | {NAMES[strat]} | {len(days)} يوم",
             f"المعدل {len(x) / len(days):.1f} صفقة في اليوم",
             f"\n{line(x)}",
             f"الفترة الأولى: {early:+.0f} | فترة التأكيد: {late:+.0f}"]
    if strat != "P":
        parts.append(f"\n✔️ مع الاتجاه:\n{line([t for t in x if t['with']])}")
        parts.append(f"\n✖️ عكس الاتجاه:\n{line([t for t in x if not t['with']])}")
    parts.append(f"\nالتكلفة المفترضة {COST} نقطة. نقاط المؤشر مو ربح العقود.")
    return "\n".join(parts)


def send(text):
    print(text)
    for chat in os.environ["CHAT_ID"].split(","):
        r = requests.post(f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
                          data={"chat_id": chat.strip(), "text": f"{SYSTEM_TAG}\n{text}"}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Telegram error {r.status_code}")


def main():
    hourly = fetch("1h", "730d", 3600)
    m5 = fetch("5m", "60d", 300)
    trend = trend_map(m5, hourly, 300)
    for strat in NAMES:
        send(report(m5, trend, strat))


if __name__ == "__main__":
    main()
