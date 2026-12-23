"""اختبار توقع الإغلاق: المعادلة الحالية مقابل بدائل، آخر 60 يوم. ما يرسل رسائل."""
import math
import os
import sys
from datetime import time as dtime, timedelta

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


# ───── يوم الاتجاه القوي: هل نسكت بدل ما نوصي عكسه؟ ─────
def strong_day_test(five):
    api = s.Yahoo()
    hours = api._fetch("^GSPC", "60m", "6mo")
    daily = api._fetch("^GSPC", "1d", "2y")
    days = {}
    for c in five:
        days.setdefault(c.t.date(), []).append(c)
    keys = [d for d in sorted(days) if days[d][-1].t.time() >= dtime(15, 55)]
    rows = []
    for i, d in enumerate(keys[1:], 1):
        bars, prev_close = days[d], days[keys[i - 1]][-1].c
        for minutes in (30, 20, 15, 10):
            seen = [c for c in bars if c.t.hour * 60 + c.t.minute + 5 <= 960 - minutes]
            price = seen[-1].c
            atr = s.atr([c for c in five if c.t <= seen[-1].t][-60:])
            _, vwap = s.control_series(seen)
            pred = predictions(price, s.slope([c.c for c in seen][-6:]), minutes / 5, vwap, atr, [])[0]
            if minutes == 30:                       # مثل البوت: بدون زخم
                pred = price + 0.15 * (vwap - price)
                lim = 1.5 * atr * math.sqrt(6)
                pred = max(price - lim, min(price + lim, pred))
            if abs(pred - price) <= s.CLOSE_THR[minutes] * atr:
                continue                            # البوت ما يعطي توصية
            now = seen[-1].t + timedelta(minutes=5)
            tr = s.main_trend([c for c in hours if c.t < now], daily, now)
            rows.append({"d": d, "m": minutes, "side": 1 if pred > price else -1,
                         "move": bars[-1].c - price, "dist": (price - vwap) / atr,
                         "day": (price / prev_close - 1) * 100, "trend": tr["dir"] if tr else 0,
                         "price": price, "close": bars[-1].c})

    def against_far(r, k):                          # السعر بعيد عن المتوسط والتوصية ترجّعه له
        return abs(r["dist"]) > k and r["side"] * r["dist"] < 0

    rules = [("الحالية (بدون تغيير)", lambda r: r["side"])]
    for k in (2, 4, 6):
        rules.append((f"يسكت إذا السعر أبعد من {k} ATR", lambda r, k=k: 0 if against_far(r, k) else r["side"]))
        rules.append((f"يعكس التوصية إذا أبعد من {k} ATR", lambda r, k=k: -r["side"] if against_far(r, k) else r["side"]))
        rules.append((f"يسكت إذا أبعد من {k} ATR ومع المسار الرئيسي",
                      lambda r, k=k: 0 if against_far(r, k) and r["trend"] * r["dist"] > 0 else r["side"]))
    for x in (0.5, 1.0):
        rules.append((f"يسكت إذا التوصية عكس يوم تحرك {x}%+",
                      lambda r, x=x: 0 if abs(r["day"]) >= x and r["side"] * r["day"] < 0 else r["side"]))
    rules.append(("يسكت إذا التوصية عكس المسار الرئيسي", lambda r: 0 if r["side"] * r["trend"] < 0 else r["side"]))

    def stat(part, rule):
        got = [rule(r) * r["move"] for r in part if rule(r)]
        if not got:
            return "0 | - | -"
        return f"{len(got)} | {100 * sum(x > 0 for x in got) / len(got):.0f}% | {sum(got) / len(got):+.1f}"

    cut = keys[len(keys) * 2 // 3]
    groups = [("كل التنبيهات", rows), ("أول ثلثين", [r for r in rows if r["d"] < cut]),
              ("آخر ثلث", [r for r in rows if r["d"] >= cut])]
    groups += [(f"باقي {m} دقيقة", [r for r in rows if r["m"] == m]) for m in (30, 20, 15, 10)]
    out = ["# توقع الإغلاق في يوم الاتجاه القوي", "",
           f"{len(keys) - 1} يوم، {keys[1]} إلى {keys[-1]}. «النقاط» = متوسط حركة السعر للإغلاق باتجاه التوصية.", ""]
    for title, part in groups:
        out += [f"## {title}", "", "| القاعدة | توصيات | صح | النقاط |", "|---|---|---|---|"]
        out += [f"| {n} | {stat(part, rule)} |" for n, rule in rules]
        out.append("")
    out += ["## آخر يوم", "", "| باقي | السعر | الإغلاق | التوصية | البعد عن المتوسط ATR | المسار |", "|---|---|---|---|---|---|"]
    for r in rows:
        if r["d"] == keys[-1]:
            out.append(f"| {r['m']} | {r['price']:.0f} | {r['close']:.0f} | {'CALL' if r['side'] > 0 else 'PUT'} | "
                       f"{r['dist']:+.1f} | {r['trend']:+d} |")
    # ── شرط: ما يمر يوم بدون توصية ──
    block = rules[[n for n, _ in rules].index("يسكت إذا أبعد من 4 ATR ومع المسار الرئيسي")][1]
    silent = [d for d in keys[1:] if not any(r["d"] == d and block(r) for r in rows)]
    none_now = [d for d in keys[1:] if not any(r["d"] == d for r in rows)]
    back = [r for r in rows if r["d"] in silent and r["m"] == min(x["m"] for x in rows if x["d"] == r["d"])]
    out += ["## أيام بدون توصية", "", f"بدون القاعدة: {len(none_now)} | مع القاعدة: {len(silent)}", "",
            "| البديل في اليوم الساكت (آخر تنبيه) | توصيات | صح | النقاط |", "|---|---|---|---|",
            f"| مع اتجاه اليوم | {stat(back, lambda r: -r['side'])} |",
            f"| التوصية الأصلية | {stat(back, lambda r: r['side'])} |", ""]
    with open("stats/close_forecast_trend.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")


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
    strong_day_test(five)


if __name__ == "__main__":
    main()
