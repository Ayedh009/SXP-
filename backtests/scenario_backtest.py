# -*- coding: utf-8 -*-
"""يختبر «سيناريو اليوم» على آخر 60 يوم، كل يوم من الأيام اللي قبله فقط."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import dayplan as d
import spx_bot as s

days = [x for _, x in sorted(d.fetch(s.Yahoo()).items()) if len(x) >= d.BARS]
L = ["# اختبار سيناريو اليوم", "", f"أيام كاملة: {len(days)}", "",
     "| وقت السيناريو | أيام الاختبار | أعطى اتجاه | الاتجاه صح | داخل النطاق | خطأ المسار | خطأ بدون توقع |",
     "|---|---|---|---|---|---|---|"]
for n, name in ((0, "قبل الافتتاح"), (1, "9:45"), (6, "11:00")):
    rows = []
    for i in range(20, len(days)):
        today, past = days[i][:n], days[:i]
        gap = days[i][0].o / past[-1][-1].c - 1
        plan = d.build(past, today, gap, past[-1][-1].c / past[-2][-1].c - 1, days[i][0].o)
        if plan:
            rows.append(d.grade(plan, days[i]))
    if rows:
        sided = [r for r in rows if r["way"] is not None]
        avg = lambda k: sum(r[k] for r in rows) / len(rows)
        L.append(f"| {name} | {len(rows)} | {len(sided)} | {sum(r['way'] for r in sided)} | "
                 f"{avg('inside') * 100:.0f}% | {avg('error'):.1f} | {avg('flat_error'):.1f} |")
with open("stats/scenario_backtest.md", "w", encoding="utf-8") as fh:
    fh.write("\n".join(L) + "\n")
print("\n".join(L))
