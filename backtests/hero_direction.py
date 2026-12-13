"""هل قرار CALL/PUT في أمر "هيرو" يصيب؟ على آخر 60 يوم بشموع 5 دقايق. ما يرسل رسائل."""
import os
import sys
from datetime import time as dtime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import hero          # noqa: E402
import spx_bot as s  # noqa: E402


def main():
    api = s.Yahoo()
    five = [c for c in api._fetch("^GSPC", "5m", "60d") if s.OPEN <= c.t.time() < s.CLOSE]
    hours = api._fetch("^GSPC", "60m", "730d")
    days = {}
    for c in five:
        days.setdefault(c.t.date(), []).append(c)
    days = {d: b for d, b in days.items() if b[-1].t.time() >= dtime(15, 55)}
    out = ["# اختبار قرار هيرو (CALL / PUT)", "",
           f"{len(days)} يوم. «صح» = الإغلاق تحرك باتجاه القرار. 50% = مثل رمي العملة.", "",
           "| وقت القرار (نيويورك) | أيام فيها قرار | صح | متوسط الحركة مع القرار (نقطة) | أقرب عقد XSP: متوسط قيمته |",
           "|---|---|---|---|---|"]
    for at in (dtime(14, 0), dtime(14, 30), dtime(15, 0), dtime(15, 30)):
        results, values = [], []
        for d, bars in sorted(days.items()):
            before = [c for c in bars if c.t.time() < at]
            now = before[-1].t + timedelta(minutes=5)
            ctrl, vwap = s.control_series(before)
            ns = SimpleNamespace(price=before[-1].c, vwap=vwap, control=ctrl[-1], day=d,
                                 atr5=s.atr([c for c in five if c.t < now][-60:]), closed=before,
                                 bias1h=s.htf_bias([c for c in hours if c.t + timedelta(hours=1) <= now][-150:]))
            side = hero.direction(ns)[0]
            if side:
                sg = 1 if side == "CALL" else -1
                move = sg * (bars[-1].c - ns.price)
                results.append(move)
                strike = int(ns.price / 10 + 0.5) * 10
                values.append(max(sg * (bars[-1].c - strike), 0))
        if results:
            n = len(results)
            out.append(f"| {at:%H:%M} | {n} | {100 * sum(m > 0 for m in results) / n:.0f}% | "
                       f"{sum(results) / n:+.1f} | {sum(values) / n * 10:,.0f}$ |")
    with open("stats/hero_direction.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
