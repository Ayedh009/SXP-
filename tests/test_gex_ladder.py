"""اختبار سلم الجاما ببيانات مصنوعة (بدون إنترنت)."""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import gex_ladder as g   # noqa: E402

now = datetime(2026, 12, 29, 10, 0, tzinfo=g.gex.NY)


def opt(k, right, oi, iv=0.12, volume=10):
    return {"k": float(k), "right": right, "oi": oi, "iv": iv, "volume": volume}


# 7400 أكبر مجموع (كول + بوت) و 7450 أكبر صافي: المغناطيس 7450
rows = [opt(7400, "C", 5000), opt(7400, "P", 3000, volume=900), opt(7450, "C", 9000),
        opt(7450, "P", 100, iv=0.0)]
d = g.build(rows, date(2026, 12, 29), 7425.0, now)
assert d["magnet"] == 7450 and d["interest"] == {"k": 7400, "side": "بوت"}, d
assert [x["k"] for x in d["rows"]] == [7450, 7400]
assert d["rows"][0]["p"] < 0 < d["rows"][0]["c"]          # IV خربان: أخذ من الكول
