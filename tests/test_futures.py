"""اختبار انحراف SMT وتحليل ES ببيانات مصنوعة (بدون إنترنت). التشغيل: python tests/test_futures.py"""
import math
import os
import sys
import tempfile
from datetime import datetime, timedelta
from types import SimpleNamespace

os.environ["STATS_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s          # noqa: E402
import futures               # noqa: E402

# لو spx_bot تحمّل قبلنا من اختبار ثاني، المسار يبقى على السجل الحقيقي، فنثبته على ملف مؤقت
futures.CSV_PATH = os.path.join(os.environ["STATS_DIR"], "smt.csv")

T0 = datetime(2026, 12, 28, 9, 30, tzinfo=s.NY)
BASE = [100, 99, 98, 95, 98, 99, 100, 101, 99, 97, 96]   # قاع مؤكد عند الشمعة 3


def bars(lows, off=0.0):
    return [s.Candle(T0 + i * futures.FIVE, v + off + 1, v + off + 2, v + off, v + off + 1, 10)
            for i, v in enumerate(lows)]


# سباكس يكسر القاع 95 والباقي ما يكسر
series = {"SPX": bars(BASE + [94, 96]), "ES": bars(BASE + [96, 96], 60), "NQ": bars(BASE + [96, 97], 900)}
d = futures.divergence(series)
assert len(d) == 1 and d[0]["side"] == "CALL" and d[0]["broke"] == ["SPX"] and d[0]["held"] == ["ES", "NQ"], d
# الكل كسر: ما فيه انحراف
assert not futures.divergence({"SPX": bars(BASE + [94, 96]), "ES": bars(BASE + [94, 96], 60),
                               "NQ": bars(BASE + [94, 96], 900)})
# الباقي كسر بالشمعة الأخيرة: ما فيه انحراف
assert not futures.divergence({"SPX": bars(BASE + [94, 96]), "ES": bars(BASE + [96, 94], 60),
                               "NQ": bars(BASE + [96, 94], 900)})


class Api:
    def candles(self, symbol, res, n):
        return series["ES" if symbol == "ES=F" else "NQ"]


# التنبيه يرسل مرة وحدة وتنسجل نتيجته بعد 30 دقيقة
sent = []
now = T0 + 13 * futures.FIVE + timedelta(minutes=1)
ns = SimpleNamespace(stale=False, now=now, closed=series["SPX"], price=96.0)
memo = {}
futures.tick(Api(), ns, sent.append, memo)
memo.clear()
futures.tick(Api(), ns, sent.append, memo)
assert len(sent) == 1 and "CALL" in sent[0], sent
later = SimpleNamespace(stale=False, now=now + timedelta(minutes=35), price=101.0,
                        closed=series["SPX"] + bars([100] * 25)[13:25])
memo.clear()
futures.tick(Api(), later, sent.append, memo)
row = s.csv_read(futures.CSV_PATH)[0]
assert row["points"] == "+5.00", row


# تحليل ES بأرقام سباكس
def wave(start, count, off):
    out = []
    for i in range(count):
        v = 7400 + 15 * math.sin(i / 7) + off
        out.append(s.Candle(start + i * futures.FIVE, v, v + 3, v - 3, v + 1, 100))
    return out


es = wave(T0 - timedelta(days=4), 1230, 60)


class Full:
    def candles(self, symbol, res, n):
        return es[-n:] if symbol == "ES=F" else [s.Candle(c.t, c.o - 60, c.h - 60, c.l - 60, c.c - 60, 0)
                                                 for c in es if futures.in_rth(c.t)]

    def _fetch(self, symbol, interval, rng):
        return es[::12]


futures.live_candles = lambda *a, **k: []
text = futures.analyze(Full(), es[-1].t + futures.FIVE)
assert "فرق العقد عن سباكس: +60.0" in text and "السيناريو" in text, text
print(text)
print("OK")

# المغناطيس = أقوى تجمع متقارب، مو أكبر سترايك لحاله
import gex                   # noqa: E402
rows = [(7450, 1694e6), (7425, 1471e6), (7430, 1165e6), (7420, 914e6), (7400, -358e6)]
assert gex.find_magnet(rows, 7430.93) == 7425 and gex.find_magnet(rows, 7404.7) == 7425
assert gex.find_magnet([(7450, 100), (7400, 90)], 7430) == 7450
print("magnet OK")
