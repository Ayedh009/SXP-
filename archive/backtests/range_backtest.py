# -*- coding: utf-8 -*-
"""يختبر أمر «مدى» على آخر 60 يوم من شموع 5 دقايق (SPX و ES) بنفس دوال البوت."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import madaa
import spx_bot as s

api = s.Yahoo()
L = ["# اختبار أمر «مدى»", "",
     "آخر 60 يوم، شموع 5 دقايق. «بعد» = كم دقيقة مضت من الشمعة وقت التوقع.", "",
     "| السوق | الشمعة | بعد | العدد | الاتجاه صح | المدى ±30% | خطأ الإغلاق | خطأ بدون توقع |",
     "|---|---|---|---|---|---|---|---|"]
for symbol, name in (("%5EGSPC", "SPX نهار"), ("ES=F", "ES ليل ونهار")):
    bars = [c for c in api._fetch(symbol, "5m", "60d") if int(c.t.timestamp()) % 300 == 0]
    index = {c.t: i for i, c in enumerate(bars)}
    for minutes, after in ((15, 5), (60, 5), (60, 20), (60, 40)):
        groups = madaa.group(bars, minutes)
        slots = {}
        for t, g in groups.items():
            slots.setdefault((t.hour, t.minute), {})[t] = g
        totals = {}
        for start, g in groups.items():
            k = after // 5
            if len(g) <= k:
                continue
            past = slots[(start.hour, start.minute)]
            i = index[g[k - 1].t]
            now = g[k - 1].t + s.timedelta(minutes=5)
            f = madaa.forecast(bars[max(i - 20, 0):i + 1], past, g[k - 1].c, g[k - 1].t, minutes)
            if not f:
                continue
            p = {x: f[x] for x in ("minutes", "price", "close", "side", "expected")} | {"start": start.isoformat()}
            end = start + s.timedelta(minutes=minutes, hours=1)
            _, done = madaa.score([p], {minutes: groups}, end.astimezone(s.NY))
            for r in done:
                madaa._add(totals, r)
        t = totals.get(str(minutes))
        if t:
            L.append(f"| {name} | {minutes}د | {after}د | {t['n']} | {t['hit'] / max(t['ways'], 1) * 100:.1f}% | "
                     f"{t['fit'] / t['n'] * 100:.0f}% | {t['err'] / t['n']:.2f} | {t['base'] / t['n']:.2f} |")
with open("stats/range_backtest.md", "w", encoding="utf-8") as fh:
    fh.write("\n".join(L) + "\n")
print("\n".join(L))
