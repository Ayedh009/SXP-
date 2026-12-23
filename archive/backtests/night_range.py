"""اختبار سياسة الليل: الارتداد من أطراف المدى (سيولة قليلة وحركة صغيرة).

ES خمس دقايق لآخر 60 يوم، من 6 مساءً إلى 8:30 الصبح بتوقيت نيويورك.
القواعد ثابتة قبل الاختبار. يكتب stats/night_range.md وما يرسل شي على تلقرام.
"""
import os
import random
import statistics as st
import sys
from datetime import time as dtime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s  # noqa: E402

COST = 0.75            # سبريد وانزلاق للصفقة كاملة (نقاط ES)
HOLD = 24              # أقصى مدة: ساعتين
LOOK = 24              # المدى = آخر ساعتين
RANDOM_RUNS = 500
BLOCKS = [("6م–9م", 18, 21), ("9م–2ص", 21, 2), ("2ص–8:30ص", 2, 9)]


def nights_of(candles):
    out = {}
    for c in candles:
        t = c.t.time()
        if int(c.t.timestamp()) % 300 or not (t >= dtime(18, 0) or t < dtime(8, 30)):
            continue
        day = c.t.date() + timedelta(days=1 if t >= dtime(18, 0) else 0)
        out.setdefault(day, []).append(c)
    return {d: b for d, b in sorted(out.items()) if len(b) >= 60}


def indicators(bars):
    atr, vwap, pv, vol, prev = [], [], 0.0, 0.0, None
    a = None
    for c in bars:
        tr = c.h - c.l if prev is None else max(c.h - c.l, abs(c.h - prev), abs(c.l - prev))
        a = tr if a is None else a + (tr - a) / 14
        prev = c.c
        pv += (c.h + c.l + c.c) / 3 * c.v
        vol += c.v
        atr.append(max(a, 0.5))
        vwap.append(pv / vol if vol else c.c)
    return atr, vwap


def range_fade(bars, i, atr, vwap):
    """اخترق طرف مدى آخر ساعتين ورجع قفل داخله. الهدف: منتصف المدى."""
    if i < LOOK:
        return None
    c, prior = bars[i], bars[i - LOOK:i]
    high, low = max(x.h for x in prior), min(x.l for x in prior)
    mid = (high + low) / 2
    if c.h > high and c.c < high and c.c < c.o:
        return -1, c.h + 0.25 * atr[i], mid
    if c.l < low and c.c > low and c.c > c.o:
        return 1, c.l - 0.25 * atr[i], mid
    return None


def vwap_fade(bars, i, atr, vwap):
    """ابتعد عن VWAP الليل 2.5 ATR وطلعت شمعة عكسية. الهدف: VWAP."""
    if i < 12:
        return None
    c, p = bars[i], bars[i - 1]
    if p.c - vwap[i - 1] > 2.5 * atr[i] and c.c < c.o and c.c < p.l:
        return -1, max(c.h, p.h) + 0.25 * atr[i], vwap[i]
    if vwap[i - 1] - p.c > 2.5 * atr[i] and c.c > c.o and c.c > p.h:
        return 1, min(c.l, p.l) - 0.25 * atr[i], vwap[i]
    return None


def asia_sweep(bars, i, atr, vwap):
    """بعد 2 الفجر: سحب قمة أو قاع آسيا والرجوع داخلها. الهدف: منتصف مدى آسيا."""
    c = bars[i]
    if not 2 <= c.t.hour < 9:
        return None
    asia = [x for x in bars[:i] if x.t.hour >= 18 or x.t.hour < 2]
    if len(asia) < 48:
        return None
    high, low = max(x.h for x in asia), min(x.l for x in asia)
    p = bars[i - 1]
    if max(c.h, p.h) > high and c.c < high <= max(p.c, c.h) and c.c < c.o:
        return -1, max(c.h, p.h) + 0.25 * atr[i], (high + low) / 2
    if min(c.l, p.l) < low and c.c > low >= min(p.c, c.l) and c.c > c.o:
        return 1, min(c.l, p.l) - 0.25 * atr[i], (high + low) / 2
    return None


def walk(bars, i, side, risk, reward):
    """دخول على افتتاح الشمعة التالية. إذا لمس الوقف والهدف بنفس الشمعة = وقف."""
    entry = bars[i + 1].o
    stop, target = entry - side * risk, entry + side * reward
    last = min(i + HOLD, len(bars) - 1)
    for j in range(i + 1, last + 1):
        c = bars[j]
        if (c.l <= stop) if side > 0 else (c.h >= stop):
            return -risk - COST, j
        if (c.h >= target) if side > 0 else (c.l <= target):
            return reward - COST, j
    return side * (bars[last].c - entry) - COST, last


def run(nights, rule):
    trades = []
    for day, bars in nights.items():
        atr, vwap = indicators(bars)
        free = 0
        for i in range(len(bars) - 1):
            if i < free:
                continue
            sig = rule(bars, i, atr, vwap)
            if not sig:
                continue
            side, stop, target = sig
            entry = bars[i + 1].o
            risk, reward = side * (entry - stop), side * (target - entry)
            # نتجاهل الوقف البعيد أو الهدف اللي ما يغطي التكلفة
            if not (atr[i] * 0.5 <= risk <= atr[i] * 4) or reward < max(4 * COST, 0.8 * risk):
                continue
            pts, end = walk(bars, i, side, risk, reward)
            trades.append({"day": day, "i": i, "side": side, "risk": risk, "reward": reward,
                           "pts": pts, "hour": bars[i].t.hour})
            free = end + 1
    return trades


def random_base(nights, trades):
    """نفس الاتجاه والمسافات، لكن بليلة ووقت دخول عشوائيين.

    لازم الليلة عشوائية أيضاً: الدخول بوقت ثاني من نفس ليلة الإشارة ينحاز ضد العشوائي.
    """
    rng, means, days = random.Random(7), [], list(nights)
    for _ in range(RANDOM_RUNS):
        total = 0.0
        for t in trades:
            bars = nights[rng.choice(days)]
            i = rng.randrange(12, len(bars) - 2)
            total += walk(bars, i, t["side"], t["risk"], t["reward"])[0]
        means.append(total / len(trades))
    return sorted(means)


def line(name, trades):
    if not trades:
        return f"| {name} | 0 | - | - | - |"
    pts = [t["pts"] for t in trades]
    return (f"| {name} | {len(pts)} | {100 * sum(p > 0 for p in pts) / len(pts):.0f}% | "
            f"{st.mean(pts):+.2f} | {sum(pts):+.0f} |")


def report(nights):
    days = list(nights)
    cut = days[len(days) * 2 // 3]
    head = ["| | صفقات | رابحة | متوسط النقاط | المجموع |", "|---|---|---|---|---|"]
    out = ["# اختبار سياسة الليل (الارتداد من أطراف المدى)", "",
           f"ES خمس دقايق، {len(days)} ليلة من {days[0]} إلى {days[-1]}. التكلفة {COST} نقطة للصفقة.",
           f"مدى الليلة المعتاد: {st.median(max(c.h for c in b) - min(c.l for c in b) for b in nights.values()):.0f} نقطة.", ""]
    for title, rule in (("مدى آخر ساعتين", range_fade), ("الرجوع إلى VWAP", vwap_fade),
                        ("سحب مدى آسيا", asia_sweep)):
        trades = run(nights, rule)
        first = [t for t in trades if t["day"] < cut]
        last = [t for t in trades if t["day"] >= cut]
        out += [f"## {title}", ""] + head + [line("الكل", trades), line("أول ثلثين", first),
                                             line("آخر ثلث", last)]
        out += [line(n, [t for t in trades if (a <= t["hour"] < b if a < b else t["hour"] >= a or t["hour"] < b)])
                for n, a, b in BLOCKS]
        ok = False
        if len(trades) >= 30:
            base = random_base(nights, trades)
            p95, mean = base[int(0.95 * len(base))], st.mean(t["pts"] for t in trades)
            out += ["", f"الدخول العشوائي: متوسط {st.mean(base):+.2f}، وأفضل 5% فوق {p95:+.2f}."]
            ok = mean > p95 and all(part and st.mean(t["pts"] for t in part) > 0 for part in (first, last))
        out += ["", "الحكم: " + ("✅ نجح" if ok else "❌ ما نجح"), ""]
    return "\n".join(out)


if __name__ == "__main__":
    candles = s.Yahoo()._fetch("ES=F", "5m", "60d")
    text = report(nights_of(candles))
    os.makedirs("stats", exist_ok=True)
    with open("stats/night_range.md", "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)
