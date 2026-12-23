"""اختبار على البيانات السابقة لنظام: نطاق VIX + مناطق محورية + تأكيد الشمعة + إدارة المخاطرة.
لا يرسل أي رسائل. يكتب النتيجة في stats/system_backtest.md"""
import csv, random
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
WICK = 0.50       # ذيل الرفض من مدى الشمعة
BODY = 0.60       # جسم شمعة الاختراق من مداها
STOP_ATR = 0.25   # الوقف خلف المستوى
MIN_RISK = 0.50   # أقل مسافة وقف (ATR)
RR = 1.5          # العائد إلى المخاطرة
COST = 0.5        # تكلفة وانزلاق بالنقاط
FIRST, LAST = 9 * 60 + 45, 15 * 60 + 30   # وقت إغلاق شمعة الإشارة (نيويورك)
RANDOM_RUNS = 500


def yahoo(symbol, interval, span):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"interval": interval, "range": span},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = []
    for t, o, h, l, c, v in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"]):
        if None not in (o, h, l, c):
            rows.append({"t": datetime.fromtimestamp(t, NY), "o": o, "h": h, "l": l, "c": c, "v": v or 0})
    return rows


def minute(t):
    return t.hour * 60 + t.minute


def sessions(rows):
    days = {}
    for r in rows:
        if 570 <= minute(r["t"]) < 960:
            days.setdefault(r["t"].date(), []).append(r)
    return days


def prepare(spx, spy, vix):
    """يضيف لكل شمعة: ATR و VWAP (من حجم SPY) ولكل يوم: قمة وقاع أمس والحركة المتوقعة."""
    spy_by_time = {r["t"]: r for r in spy}
    vix_close = sorted((r["t"].date(), r["c"]) for r in vix)
    out, prev, atr, last_c = [], None, None, None
    for day, bars in sorted(sessions(spx).items()):
        pv = vol = 0.0
        for r in bars:
            span = r["h"] - r["l"] if last_c is None else max(
                r["h"] - r["l"], abs(r["h"] - last_c), abs(r["l"] - last_c))
            atr = span if atr is None else atr + (span - atr) / 14
            last_c = r["c"]
            r["atr"], r["vwap"] = atr, None
            s = spy_by_time.get(r["t"])
            if s and s["v"]:
                pv += (s["h"] + s["l"] + s["c"]) / 3 * s["v"]
                vol += s["v"]
                r["vwap"] = pv / vol * r["c"] / s["c"]   # تحويل VWAP من SPY إلى نقاط SPX
        before = [c for d, c in vix_close if d < day]
        if prev and before:
            out.append({"day": day, "bars": bars, "pdh": prev[0], "pdl": prev[1], "pdc": prev[2],
                        "em": prev[2] * before[-1] / 100 / 252 ** 0.5})
        prev = (max(r["h"] for r in bars), min(r["l"] for r in bars), bars[-1]["c"])
    return out


def signal(day, i):
    """يرجع (الاتجاه، المستوى، اسم المنطقة، نوع التأكيد) على شمعة مقفلة أو None."""
    bars = day["bars"]
    r, before = bars[i], bars[i - 1]
    size = r["h"] - r["l"]
    if size <= 0:
        return None
    levels = [("قمة أمس", day["pdh"]), ("قاع أمس", day["pdl"]),
              ("قمة أول 15د", max(x["h"] for x in bars[:3])),
              ("قاع أول 15د", min(x["l"] for x in bars[:3]))]
    if r["vwap"]:
        levels.append(("VWAP", r["vwap"]))
    body = abs(r["c"] - r["o"]) / size
    low_wick = (min(r["o"], r["c"]) - r["l"]) / size
    top_wick = (r["h"] - max(r["o"], r["c"])) / size
    found = []
    for name, x in levels:
        if body >= BODY and before["c"] <= x < r["c"]:
            found.append((1, x, name, "اختراق"))
        elif body >= BODY and before["c"] >= x > r["c"]:
            found.append((-1, x, name, "اختراق"))
        elif before["c"] > x and r["l"] <= x < r["c"] and low_wick >= WICK:
            found.append((1, x, name, "رفض"))
        elif before["c"] < x and r["h"] >= x > r["c"] and top_wick >= WICK:
            found.append((-1, x, name, "رفض"))
    if not found or len({f[0] for f in found}) > 1:   # تعارض الاتجاهين = لا دخول
        return None
    return found[0]


def walk(bars, j, d, entry, stop, target):
    """من شمعة الدخول حتى الخروج. لو لمس الوقف والهدف بنفس الشمعة نحسبها وقف."""
    for k in range(j, len(bars)):
        r = bars[k]
        if (r["l"] <= stop) if d == 1 else (r["h"] >= stop):
            gap = min(r["o"], stop) if d == 1 else max(r["o"], stop)
            return k, gap, "وقف"
        if (r["h"] >= target) if d == 1 else (r["l"] <= target):
            return k, target, "هدف"
    return len(bars) - 1, bars[-1]["c"], "إغلاق اليوم"


def backtest(days):
    trades, skipped = [], 0
    for day in days:
        bars, free = day["bars"], 0
        for i in range(3, len(bars) - 1):
            if i < free or not FIRST <= minute(bars[i]["t"]) + 5 <= LAST:
                continue
            s = signal(day, i)
            if not s:
                continue
            d, level, zone, kind = s
            atr = bars[i]["atr"]
            entry = bars[i + 1]["o"]          # الدخول على فتح الشمعة التالية
            risk = (entry - (level - d * STOP_ATR * atr)) * d
            if risk <= 0:
                continue                      # السعر رجع خلف المستوى قبل الدخول
            risk = max(risk, MIN_RISK * atr)
            stop, target = entry - d * risk, entry + d * RR * risk
            if abs(target - day["pdc"]) > day["em"]:
                skipped += 1                  # الهدف أبعد من الحركة المتوقعة
                continue
            k, price, why = walk(bars, i + 1, d, entry, stop, target)
            points = (price - entry) * d - COST
            trades.append({"day": day["day"], "time": f"{bars[i + 1]['t']:%H:%M}", "i": i + 1,
                           "side": "CALL" if d == 1 else "PUT", "zone": zone, "kind": kind,
                           "entry": entry, "stop": stop, "target": target, "exit": price,
                           "why": why, "points": points, "r": points / risk, "risk": risk})
            free = k + 1
    return trades, skipped


def random_baseline(days, trades):
    """نفس الأيام ومسافات الوقف، لكن وقت واتجاه عشوائي. يرجع متوسط R لكل جولة."""
    by_day = {d["day"]: d["bars"] for d in days}
    rng, out = random.Random(1), []
    for _ in range(RANDOM_RUNS):
        total = 0.0
        for t in trades:
            bars = by_day[t["day"]]
            options = [j for j in range(3, len(bars)) if FIRST <= minute(bars[j]["t"]) <= LAST]
            j, d = rng.choice(options), rng.choice((1, -1))
            entry, risk = bars[j]["o"], t["risk"]
            _, price, _ = walk(bars, j, d, entry, entry - d * risk, entry + d * RR * risk)
            total += ((price - entry) * d - COST) / risk
        out.append(total / len(trades))
    return out


def line(name, x):
    if not x:
        return f"| {name} | 0 | - | - | - |"
    n = len(x)
    return (f"| {name} | {n} | {sum(t['points'] > 0 for t in x) / n:.0%} | "
            f"{sum(t['points'] for t in x) / n:+.2f} | {sum(t['r'] for t in x) / n:+.2f} |")


def report(days, trades, skipped):
    head = "| الجزء | صفقات | نجاح | متوسط النقاط | متوسط R |\n|---|---|---|---|---|"
    cut = days[len(days) * 2 // 3]["day"]
    out = ["# نتيجة اختبار النظام على SPX (شموع 5 دقايق)",
           f"الأيام: {len(days)} من {days[0]['day']} إلى {days[-1]['day']}",
           f"صفقات تُركت لأن الهدف خارج الحركة المتوقعة: {skipped}", "", head,
           line("الكل", trades),
           line("أول ثلثين", [t for t in trades if t["day"] < cut]),
           line("آخر ثلث", [t for t in trades if t["day"] >= cut])]
    for key in ("kind", "zone", "side"):
        for value in sorted({t[key] for t in trades}):
            out.append(line(value, [t for t in trades if t[key] == value]))
    if trades:
        base = random_baseline(days, trades)
        mine = sum(t["r"] for t in trades) / len(trades)
        out += ["", f"دخول عشوائي بنفس الأيام ومسافات الوقف: متوسط {sum(base) / len(base):+.2f}R",
                f"النظام {mine:+.2f}R، وتفوّق على {sum(mine > b for b in base) / len(base):.0%} من الجولات العشوائية"]
    return "\n".join(out) + "\n"


def main():
    days = prepare(yahoo("%5EGSPC", "5m", "60d"), yahoo("SPY", "5m", "60d"), yahoo("%5EVIX", "1d", "6mo"))
    if len(days) < 20:
        raise RuntimeError("البيانات من Yahoo غير كافية")
    trades, skipped = backtest(days)
    text = report(days, trades, skipped)
    print(text)
    with open("stats/system_backtest.md", "w", encoding="utf-8") as f:
        f.write(text)
    if trades:
        with open("stats/system_backtest_trades.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(trades[0]))
            w.writeheader()
            w.writerows(trades)


if __name__ == "__main__":
    main()
