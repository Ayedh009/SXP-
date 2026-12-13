"""اختبار "هيرو زيرو": عقد SPX بعيد عن السعر آخر السوق ينتهي اليوم نفسه. ما يرسل رسائل.

ما عندنا أسعار عقود تاريخية، فنحسب قيمة العقد عند الإغلاق. متوسطها = أعلى سعر
ما تخسر معه على المدى الطويل (قبل فرق البيع والشراء).
الحركات محولة لمستوى SPX الحالي. القواعد ثابتة قبل الاختبار.
"""
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")
OTM = [5, 10, 20, 30]          # بُعد السترايك عن السعر وقت الشراء (نقاط)


def yahoo(symbol, interval, span):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"interval": interval, "range": span},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return [(datetime.fromtimestamp(t, NY), o, h, l, c)
            for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])
            if None not in (o, h, l, c)]


def by_day(rows):
    days = {}
    for r in rows:
        if dtime(9, 30) <= r[0].time() < dtime(16, 0):
            days.setdefault(r[0].date(), []).append(r)
    # الأيام الكاملة فقط (نتجاهل الإغلاق المبكر)
    return {d: b for d, b in days.items() if b[-1][0].time() >= dtime(15, 30)}


def sign(x):
    return 1 if x > 0 else -1


def samples(days, at, vix, ref, breakout):
    """لكل يوم: (اليوم، حركة من الدخول للإغلاق بالنقاط، الشروط)."""
    prev_vix, out = None, []
    for d, bars in sorted(days.items()):
        before = [b for b in bars if b[0].time() < at]
        after = [b for b in bars if b[0].time() >= at]
        if before and after:
            entry, close, opened = after[0][1], bars[-1][4], bars[0][1]
            scale = ref / entry
            row = {"day": d, "move": (close - entry) * scale, "trend": sign(entry - opened),
                   "strong": abs(entry / opened - 1) >= 0.005, "vix": prev_vix, "break": None}
            if breakout:          # أول إغلاق 5د يكسر قمة أو قاع اليوم بعد هالوقت
                for i, b in enumerate(bars):
                    if b[0].time() < at or b[0].time() >= dtime(15, 50):
                        continue
                    high, low = max(x[2] for x in bars[:i]), min(x[3] for x in bars[:i])
                    if b[4] > high or b[4] < low:
                        side = 1 if b[4] > high else -1
                        row["break"] = (side, (close - b[4]) * ref / b[4])
                        break
            out.append(row)
        prev_vix = vix.get(d, prev_vix)
    return out


def line(name, moves):
    """moves: حركة الإغلاق في اتجاه العقد (موجبة = لصالحك)."""
    if len(moves) < 10:
        return []
    out = []
    for k in OTM:
        pay = [max(m - k, 0) for m in moves]
        zero = 100 * sum(p == 0 for p in pay) / len(pay)
        out.append(f"| {name} | {k} | {len(pay)} | {zero:.0f}% | {sum(pay) / len(pay):.2f} | "
                   f"{100 * sum(p >= 10 for p in pay) / len(pay):.0f}% |")
    return out


def table(rows, breakout):
    out = ["| الشرط | بعد السترايك | أيام | ينتهي صفر | أعلى سعر عادل | يسوى 10 أو أكثر |", "|" + "---|" * 6]
    either = [s * r["move"] for r in rows for s in (1, -1)]
    groups = [("أي يوم (جهة عشوائية)", either),
              ("مع اتجاه اليوم", [r["move"] * r["trend"] for r in rows]),
              ("عكس اتجاه اليوم", [-r["move"] * r["trend"] for r in rows]),
              ("يوم قوي (0.5%+) مع اتجاهه", [r["move"] * r["trend"] for r in rows if r["strong"]]),
              ("VIX أمس 20 أو أعلى", [s * r["move"] for r in rows if (r["vix"] or 0) >= 20 for s in (1, -1)])]
    if breakout:
        groups.append(("مع كسر قمة/قاع اليوم", [r["break"][0] * r["break"][1] for r in rows if r["break"]]))
    for name, moves in groups:
        out += line(name, moves)
    return out


def main():
    vix = {r[0].date(): r[4] for r in yahoo("^VIX", "1d", "3y")}
    hourly, five = by_day(yahoo("^GSPC", "60m", "730d")), by_day(yahoo("^GSPC", "5m", "60d"))
    ref = five[max(five)][-1][4]
    out = ["# اختبار هيرو زيرو على SPX", "", f"الحركات محسوبة على مستوى {ref:,.0f}.",
           "الأوقات بتوقيت نيويورك. «أعلى سعر عادل» بالنقاط، وهو نفسه سعر العقد بالدولار (×100).", ""]
    for title, days, at, brk in [
            ("سنتين: الشراء 2:30 الظهر", hourly, dtime(14, 30), False),
            ("سنتين: الشراء 3:30 (آخر نص ساعة)", hourly, dtime(15, 30), False),
            ("60 يوم: الشراء 3:00 (آخر ساعة)", five, dtime(15, 0), True),
            ("60 يوم: الشراء 3:30", five, dtime(15, 30), True)]:
        rows = samples(days, at, vix, ref, brk)
        out += [f"## {title}", ""] + table(rows, brk) + [""]
        # هل النتيجة ثابتة؟ آخر ثلث من الأيام لحاله
        if not brk:
            out += ["آخر ثلث من الفترة:", ""] + table(rows[len(rows) * 2 // 3:], brk) + [""]
    with open("stats/hero_zero.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
