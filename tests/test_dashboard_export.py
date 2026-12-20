# -*- coding: utf-8 -*-
"""اختبار مصدّر لوحة الويب ببيانات اصطناعية: python -m unittest discover -s tests -v"""
import json
import math
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "bots"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("WAVES_HTF", "off")
import export_dashboard as X   # noqa: E402
import spx_bot                 # noqa: E402

NY = ZoneInfo("America/New_York")
BASIS = 71.7


def price(t):
    m = t.timestamp() / 60
    return 7000 + 120 * math.sin(m / 9000) + 60 * math.sin(m / 1300) + 20 * math.sin(m / 230)


def candle(t, mins, add=0.0):
    pts = [price(t + timedelta(minutes=k)) + add for k in range(0, mins + 1, max(mins // 5, 1))]
    return spx_bot.Candle(t, pts[0], max(pts) + 0.4, min(pts) - 0.4, pts[-1], 1000.0)


class FakeApi:
    """يقلد Yahoo: SPX في الجلسة فقط، ES شبه 24 ساعة بأساس ثابت."""
    def __init__(self, now):
        self.now = now

    def _fetch(self, symbol, interval, rng):
        mins = {"5m": 5, "15m": 15, "60m": 60, "1d": 1440}[interval]
        days = {"1mo": 30, "60d": 60, "6mo": 120, "2y": 400}[rng]
        out = []
        d0 = (self.now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        if mins == 1440:
            d = d0
            while d <= self.now:
                if d.weekday() < 5:
                    t = d.replace(hour=9, minute=30)
                    cs = [price(t + timedelta(hours=h)) for h in range(7)]
                    out.append(spx_bot.Candle(t, cs[0], max(cs) + 1, min(cs) - 1, cs[-1], 5e9))
                d += timedelta(days=1)
            return out
        es = symbol == "ES=F"
        t = d0 + timedelta(hours=18 if es else 9, minutes=0 if es else 30)
        t = d0.replace(hour=9, minute=30) if not es else d0.replace(hour=0)
        while t < self.now:
            wd = t.weekday()
            hm = t.hour * 60 + t.minute
            if es:
                ok = wd < 5 and not (17 * 60 <= hm < 18 * 60) and not (wd == 4 and hm >= 17 * 60)
            else:
                ok = wd < 5 and 9 * 60 + 30 <= hm < 16 * 60
            if ok and (mins != 60 or es or (hm - 570) % 60 == 0):
                out.append(candle(t, mins, BASIS if es else 0.0))
            t += timedelta(minutes=mins)
        return out


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = datetime(2026, 12, 19, 14, 0, tzinfo=NY)           # السبت
        cls.out = tempfile.mkdtemp()
        cls.meta, cls.levels = X.export(FakeApi(cls.now), out=cls.out, now=cls.now)

    def load(self, name):
        with open(os.path.join(self.out, name), encoding="utf-8") as fh:
            return json.load(fh)

    def test_files_and_counts(self):
        for tf in ("5m", "15m", "1h", "4h", "1d"):
            d = self.load(f"candles_{tf}.json")
            self.assertGreater(len(d["bars"]), 50, tf)
            ts = [b[0] for b in d["bars"]]
            self.assertEqual(ts, sorted(set(ts)), f"{tf}: الأوقات لازم مرتبة وبدون تكرار")
            for t, o, h, l, c, v in d["bars"]:
                self.assertTrue(l <= min(o, c) + 1e-6 and h >= max(o, c) - 1e-6, f"{tf}: شمعة غير منطقية")

    def test_no_jump_between_session_and_night(self):
        """بعد طرح الأساس ما يصير فرق كبير بين آخر شمعة جلسة وأول شمعة ليل."""
        bars = self.load("candles_5m.json")["bars"]
        jumps = 0
        for a, b in zip(bars, bars[1:]):
            ta = datetime.fromtimestamp(a[0], NY)
            tb = datetime.fromtimestamp(b[0], NY)
            if ta.time().hour == 15 and ta.minute >= 55 and tb.hour >= 18 and (tb - ta) < timedelta(hours=4):
                jumps += abs(b[1] - a[4]) > 15
        self.assertEqual(jumps, 0)

    def test_4h_buckets(self):
        bars = self.load("candles_4h.json")["bars"]
        starts = {(datetime.fromtimestamp(b[0], NY).hour, datetime.fromtimestamp(b[0], NY).minute) for b in bars}
        self.assertTrue(starts <= {(2, 0), (6, 0), (9, 30), (13, 30), (16, 0), (18, 0), (22, 0)}, starts)

    def test_levels_structure(self):
        lv = self.levels
        self.assertGreater(lv["price"], 6000)
        self.assertIn(lv["trend"]["label"].split()[0], ("صاعد", "هابط", "متذبذب", "غير"))
        self.assertTrue(lv["keys"])
        for w in lv["waves"]:
            self.assertTrue(w["pts"])
            self.assertIn(w["kind"], ("W3", "W5", "C"))
            ids = [l["id"] for l in lv["levels"]]
            self.assertIn("STOP", ids)
            for s in w["ladder"]:
                self.assertGreater(s["price"] * w["side"], w["level"] * w["side"])
        for z in lv["zones"]:
            self.assertLess(z["lo"], z["hi"])

    def test_bot_support_resistance_and_zones(self):
        sr = {x["id"] for x in self.levels["sr"]}
        self.assertTrue({"CTRL", "VWAP", "PP", "PDH", "PDL"} <= sr, sr)
        bot = [z for z in self.levels["zones"] if z.get("bot")]
        self.assertTrue(bot, "منطقة Call/Put من البوت لازم تتصدّر")
        self.assertTrue(all(z["lo"] < z["hi"] for z in bot))
        self.assertTrue({z["kind"] for z in bot} <= {"demand", "supply"})

    def test_weekend_previous_week(self):
        """الأحد: الأسبوع الماضي = الأسبوع المنتهي للتو (الإثنين–الجمعة)، وأمس = الجمعة."""
        from types import SimpleNamespace as N
        days = []
        d = datetime(2026, 11, 30, 9, 30, tzinfo=NY)           # إثنين
        while d < datetime(2026, 12, 19, tzinfo=NY):
            if d.weekday() < 5:
                days.append(N(t=d, o=7000, h=7100 + d.day, l=6900 - d.day, c=7050))
            d += timedelta(days=1)
        sunday = datetime(2026, 12, 20, 10, 40, tzinfo=NY)
        k = {x["id"]: x["price"] for x in X.key_levels(days, sunday)}
        self.assertEqual(k["PDH"], 7100 + 18)                   # الجمعة 18
        self.assertEqual(k["PWH"], 7100 + 18)                   # أعلى الأسبوع 14–18
        self.assertEqual(k["PWL"], 6900 - 18)
        wed = datetime(2026, 12, 16, 11, 0, tzinfo=NY)
        k = {x["id"]: x["price"] for x in X.key_levels(days, wed)}
        self.assertEqual(k["PDH"], 7100 + 15)                   # أمس = الثلاثاء 15
        self.assertEqual(k["PWH"], 7100 + 11)                   # الأسبوع 7–11

    def test_scenarios(self):
        sc = self.levels["scen"]
        self.assertIsNotNone(sc)
        for side in ("call", "put"):
            p = sc["plans"][side]
            self.assertTrue(p["stop"] != p["level"] and p["t1"] != p["t2"])
        self.assertGreater(sc["plans"]["call"]["t2"], sc["plans"]["call"]["level"])
        self.assertLess(sc["plans"]["put"]["t2"], sc["plans"]["put"]["level"])

    def test_meta(self):
        self.assertEqual(self.meta["counts"]["1d"], len(self.load("candles_1d.json")["bars"]))
        self.assertAlmostEqual(self.meta["basis"], BASIS, delta=1.0)


if __name__ == "__main__":
    unittest.main()
