"""اختبار إشارات ✈ CALL / PUT من مؤشر 5M Suite على بيانات سابقة. لا يرسل رسائل."""
import random
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
SYMBOLS = {"SPX": "%5EGSPC", "SPY": "SPY", "QQQ": "QQQ", "TSLA": "TSLA", "NVDA": "NVDA", "QCOM": "QCOM"}
FAST = 0.3          # fastConfirmMult
COST = 0.0001       # تكلفة وانزلاق: 0.01% من السعر
RUNS = 500
WARMUP = 250


def yahoo(symbol):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"interval": "5m", "range": "60d"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        d = datetime.fromtimestamp(t, NY)
        if None not in (o, h, l, c) and 570 <= d.hour * 60 + d.minute < 960:
            out.append({"t": t, "day": d.date(), "min": d.hour * 60 + d.minute, "o": o, "h": h, "l": l, "c": c})
    return out


def ema(values, n):
    out, e = [], None
    for v in values:
        e = v if e is None else e + (v - e) * 2 / (n + 1)
        out.append(e)
    return out


def rma(values, n):
    out, e = [], None
    for i, v in enumerate(values):
        if i < n:
            e = sum(values[:i + 1]) / (i + 1)
        else:
            e += (v - e) / n
        out.append(e)
    return out


def htf(bars):
    """مثل request.security("15", x[1]): قيمة شمعة 15 دقيقة السابقة لآخر شمعة مكتملة."""
    keys, closes, ends = [], [], []
    for r in bars:
        k = (r["day"], (r["min"] - 570) // 15)
        if not keys or keys[-1] != k:
            keys.append(k)
            closes.append(r["c"])
            ends.append(r["t"] - ((r["min"] - 570) % 15) * 60 + 900)
        else:
            closes[-1] = r["c"]
    e20 = ema(closes, 20)
    out, j = [], -1
    for r in bars:
        while j + 1 < len(ends) and ends[j + 1] <= r["t"] + 300:
            j += 1
        out.append((closes[j - 1], e20[j - 1]) if j >= 1 else (None, None))
    return out


def signals(b):
    """يرجع [(رقم الشمعة, الاتجاه, الوقف, atr)] بنفس منطق المؤشر."""
    c = [x["c"] for x in b]
    e20, e200 = ema(c, 20), ema(c, 200)
    atr = rma([x["h"] - x["l"] if i == 0 else
               max(x["h"] - x["l"], abs(x["h"] - c[i - 1]), abs(x["l"] - c[i - 1])) for i, x in enumerate(b)], 14)
    up = rma([0 if i == 0 else max(c[i] - c[i - 1], 0) for i in range(len(c))], 14)
    dn = rma([0 if i == 0 else max(c[i - 1] - c[i], 0) for i in range(len(c))], 14)
    rsi = [100 if d == 0 else 100 - 100 / (1 + u / d) for u, d in zip(up, dn)]
    high = htf(b)
    out = []
    last = pend = 0
    start = mid = s_hi = s_lo = sweep_lo = sweep_hi = None
    for i in range(12, len(b)):
        h, l, cl = b[i]["h"], b[i]["l"], b[i]["c"]
        bull_fvg = l > b[i - 2]["h"] and c[i - 1] > b[i - 2]["h"]
        bear_fvg = h < b[i - 2]["l"] and c[i - 1] < b[i - 2]["l"]
        over_sold = l <= min(x["l"] for x in b[i - 10:i]) and cl > l and rsi[i] <= 38
        over_bought = h >= max(x["h"] for x in b[i - 10:i]) and cl < h and rsi[i] >= 62
        bull = bear = 0
        if h > b[i - 1]["h"] and l > b[i - 1]["l"]:
            bull += 1
        elif h < b[i - 1]["h"] and l < b[i - 1]["l"]:
            bear += 1
        if cl > e20[i] and cl > e200[i]:
            bull += 1
        elif cl < e20[i] and cl < e200[i]:
            bear += 1
        hc, he = high[i]
        if hc is not None:
            if hc > he:
                bull += 1
            elif hc < he:
                bear += 1
        if rsi[i] >= 52:
            bull += 1
        elif rsi[i] <= 48:
            bear += 1
        raw_call = (over_sold or bull_fvg) and cl > e20[i] and rsi[i] > 45 and bear < 3
        raw_put = (over_bought or bear_fvg) and cl < e20[i] and rsi[i] < 55 and bull < 3

        if raw_put and last != -1 and pend != -1:
            pend, start, s_hi, s_lo, mid, sweep_hi = -1, i, h, l, (h + l) / 2, h
        elif raw_call and last != 1 and pend != 1:
            pend, start, s_hi, s_lo, mid, sweep_lo = 1, i, h, l, (h + l) / 2, l

        if pend == 1 and i > start:
            sweep_lo = min(sweep_lo, l)
            if (((l <= mid or l <= e20[i]) and cl > mid and cl > e20[i]) or cl > s_hi
                    or (cl > e20[i] + atr[i] * FAST and cl > mid)):
                out.append((i, 1, min(sweep_lo, l), atr[i]))
                pend, last = 0, 1
            elif cl < s_lo and last == -1:
                pend = 0
        elif pend == -1 and i > start:
            sweep_hi = max(sweep_hi, h)
            if (((h >= mid or h >= e20[i]) and cl < mid and cl < e20[i]) or cl < s_lo
                    or (cl < e20[i] - atr[i] * FAST and cl < mid)):
                out.append((i, -1, max(sweep_hi, h), atr[i]))
                pend, last = 0, -1
            elif cl > s_hi and last == 1:
                pend = 0
    return out


def dashboard(b, sigs):
    """نسبة النجاح كما يحسبها جدول المؤشر نفسه."""
    at = {s[0]: s for s in sigs}
    wins = losses = skipped = 0
    d = 0
    entry = stop = risk = breach = None
    for i, r in enumerate(b):
        if i in at:
            if d:
                skipped += 1
            _, d, stop, _ = at[i]
            entry, breach = r["c"], None
            risk = abs(entry - stop)
        if not d:
            continue
        if (r["h"] >= entry + risk) if d == 1 else (r["l"] <= entry - risk):
            wins, d, breach = wins + 1, 0, None
            continue
        hit = r["l"] <= stop if d == 1 else r["h"] >= stop
        back = r["c"] > stop if d == 1 else r["c"] < stop
        if breach is None:
            if hit:
                breach = r["t"]
        elif back:
            breach = None
        elif r["t"] - breach >= 300:
            losses, d, breach = losses + 1, 0, None
    return wins, losses, skipped


def walk(b, j, d, entry, risk, rr):
    """الدخول عند فتح الشمعة j، والخروج بوقف أو هدف أو نهاية اليوم. يرجع (R قبل التكلفة، R بعدها)."""
    stop, target = entry - d * risk, entry + d * rr * risk
    price = None
    k = j
    while True:
        r = b[k]
        if (r["l"] <= stop) if d == 1 else (r["h"] >= stop):
            price = min(r["o"], stop) if d == 1 else max(r["o"], stop)
        elif (r["h"] >= target) if d == 1 else (r["l"] <= target):
            price = target
        elif k + 1 == len(b) or b[k + 1]["day"] != r["day"]:
            price = r["c"]
        if price is not None:
            gross = (price - entry) * d / risk
            return gross, gross - entry * COST / risk
        k += 1


def trades_for(name, b, sigs, rr):
    out = []
    for i, d, stop, atr in sigs:
        if i < WARMUP or i + 1 >= len(b) or b[i + 1]["day"] != b[i]["day"]:
            continue
        entry = b[i + 1]["o"]
        risk = (entry - stop) * d
        if risk <= 0:
            continue
        risk = max(risk, 0.1 * atr)
        gross, net = walk(b, i + 1, d, entry, risk, rr)
        out.append({"sym": name, "day": b[i]["day"], "side": d, "i": i + 1, "risk": risk,
                    "gross": gross, "r": net})
    return out


def random_runs(data, trades, rr):
    rng = random.Random(1)
    index = {}
    for name, b in data.items():
        for j in range(WARMUP, len(b)):
            index.setdefault((name, b[j]["day"]), []).append(j)
    runs = []
    for _ in range(RUNS):
        res = {}
        for t in trades:
            j = rng.choice(index[(t["sym"], t["day"])])
            b = data[t["sym"]]
            res.setdefault(t["sym"], []).append(
                walk(b, j, rng.choice((1, -1)), b[j]["o"], t["risk"], rr)[1])
        runs.append(res)
    return runs


def mean(x):
    return sum(x) / len(x) if x else 0.0


def row(name, x, extra=""):
    if not x:
        return f"| {name} | 0 | - | - | - |{extra}"
    return (f"| {name} | {len(x)} | {sum(t['gross'] > 0 for t in x) / len(x):.0%} | "
            f"{mean([t['gross'] for t in x]):+.2f} | {mean([t['r'] for t in x]):+.2f} |{extra}")


def report(data):
    sigs = {n: signals(b) for n, b in data.items()}
    head = "| الجزء | صفقات | نجاح | R قبل التكلفة | R بعدها |"
    line = "|---|---|---|---|---|"
    days = sorted({x["day"] for b in data.values() for x in b[WARMUP:]})
    cut = days[len(days) * 2 // 3]
    out = ["# اختبار إشارات ✈ CALL / PUT (شموع 5 دقايق)", f"من {days[0]} إلى {days[-1]} ({len(days)} يوم)"]
    for rr in (1, 1.5, 2):
        all_t = [t for n, b in data.items() for t in trades_for(n, b, sigs[n], rr)]
        runs = random_runs(data, all_t, rr)
        base = [mean([v for x in run.values() for v in x]) for run in runs]
        mine = mean([t["r"] for t in all_t])
        out += ["", f"## الهدف {rr}R", head, line, row("الكل", all_t),
                row("أول ثلثين", [t for t in all_t if t["day"] < cut]),
                row("آخر ثلث", [t for t in all_t if t["day"] >= cut]),
                row("CALL", [t for t in all_t if t["side"] == 1]),
                row("PUT", [t for t in all_t if t["side"] == -1]),
                "", f"العشوائي: {mean(base):+.2f}R | الإشارة تفوقت على {sum(mine > x for x in base) / RUNS:.0%} من الجولات",
                "", head + " العشوائي | تفوقت على |", line + "---|---|"]
        for n in data:
            mt = [t for t in all_t if t["sym"] == n]
            rb = [mean(run.get(n, [])) for run in runs]
            m = mean([t["r"] for t in mt])
            out.append(row(n, mt, f" {mean(rb):+.2f} | {sum(m > x for x in rb) / RUNS:.0%} |"))
    w = l = s = 0
    for n, b in data.items():
        a, c, d = dashboard(b, [x for x in sigs[n] if x[0] >= WARMUP])
        w, l, s = w + a, l + c, s + d
    out += ["", "## كما يحسبها جدول المؤشر",
            f"ناجحة {w} | خاسرة {l} | متجاوزة {s} | نسبة النجاح المعروضة {w / max(w + l, 1):.0%}"]
    return "\n".join(out) + "\n"


def main():
    data = {}
    for name, symbol in SYMBOLS.items():
        bars = yahoo(symbol)
        if len(bars) < 1000:
            raise RuntimeError(f"بيانات {name} غير كافية")
        data[name] = bars
    text = report(data)
    print(text)
    with open("stats/flyer_backtest.md", "w", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    main()
