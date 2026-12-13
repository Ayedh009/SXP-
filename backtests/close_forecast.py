"""اختبار توقع الإغلاق: المعادلة الحالية مقابل بدائل، آخر 60 يوم. ما يرسل رسائل."""
import math
import os
import sys
from datetime import time as dtime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s  # noqa: E402

NAMES = ["الحالية", "يقفل على سعره الحين", "زخم فقط", "رجوع للمتوسط فقط", "عكس الزخم",
         "الحالية وتوقف عند المستويات", "الحالية مع جذب لأقرب 25"]


def predictions(price, slope, steps, vwap, atr, levels):
    lim = 1.5 * atr * math.sqrt(steps)
    clip = lambda p: max(price - lim, min(price + lim, p))
    mom, rev = slope * steps * 0.5, 0.15 * (vwap - price)
    cur = clip(price + mom + rev)
    capped = cur
    for lv in levels:          # إذا فيه مستوى بين السعر والتوقع نوقف عنده
        if price < lv < capped or capped < lv < price:
            capped = lv
    magnet = clip(cur + 0.2 * (round(price / 25) * 25 - price))
    return [cur, price, clip(price + mom), price + rev, clip(price - 0.5 * mom), capped, magnet]


def main():
    five = [c for c in s.Yahoo()._fetch("^GSPC", "5m", "60d") if s.OPEN <= c.t.time() < s.CLOSE]
    days = {}
    for c in five:
        days.setdefault(c.t.date(), []).append(c)
    keys = [d for d in sorted(days) if days[d][-1].t.time() >= dtime(15, 55)]
    rows = []      # (اليوم، الدقائق، السعر، الإغلاق، حد القرار، التوقعات)
    for i, d in enumerate(keys[1:], 1):
        bars, prev = days[d], days[keys[i - 1]]
        high, low, close = max(c.h for c in prev), min(c.l for c in prev), prev[-1].c
        pivot = (high + low + close) / 3
        for minutes in (30, 20, 15, 10):
            cut = 16 * 60 - minutes
            seen = [c for c in bars if c.t.hour * 60 + c.t.minute + 5 <= cut]
            history = [c for c in five if c.t <= seen[-1].t][-60:]
            price, atr = seen[-1].c, s.atr(history)
            _, vwap = s.control_series(seen)
            levels = [high, low, close, pivot, 2 * pivot - low, 2 * pivot - high,
                      max(c.h for c in seen), min(c.l for c in seen)]
            preds = predictions(price, s.slope([c.c for c in seen][-6:]), minutes / 5, vwap, atr, levels)
            rows.append((d, minutes, price, bars[-1].c, s.CLOSE_THR[minutes] * atr, preds))
    cut_day = keys[len(keys) * 2 // 3]
    out = ["# اختبار توقع الإغلاق", "", f"{len(keys) - 1} يوم. الخطأ = وسيط الفرق عن الإغلاق الفعلي (أقل أحسن).",
           "الاتجاه = نسبة صحة CALL/PUT لما يكون الفرق المتوقع فوق حد البوت.", ""]
    for title, keep in [("كل الأيام", lambda d: True), ("أول ثلثين", lambda d: d < cut_day),
                        ("آخر ثلث", lambda d: d >= cut_day)]:
        for minutes in (30, 20, 15, 10):
            part = [r for r in rows if r[1] == minutes and keep(r[0])]
            out += [f"## {title} — باقي {minutes} دقيقة", "",
                    "| الطريقة | وسيط الخطأ | متوسط الخطأ | إشارات | الاتجاه صح |", "|---|---|---|---|---|"]
            for k, name in enumerate(NAMES):
                err = sorted(abs(r[3] - r[5][k]) for r in part)
                sig = [(r[3] - r[2]) * (1 if r[5][k] > r[2] else -1) for r in part if abs(r[5][k] - r[2]) > r[4]]
                hit = f"{100 * sum(x > 0 for x in sig) / len(sig):.0f}%" if sig else "-"
                out.append(f"| {name} | {err[len(err) // 2]:.2f} | {sum(err) / len(err):.2f} | {len(sig)} | {hit} |")
            out.append("")
    with open("stats/close_forecast.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
