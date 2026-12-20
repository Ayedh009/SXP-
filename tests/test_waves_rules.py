# -*- coding: utf-8 -*-
"""اختبارات قواعد الموجات الدافعة: python -m unittest discover -s tests -v  (من جذر المستودع)"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as N

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
os.environ.setdefault("WAVES_HTF", "off")
import waves          # noqa: E402
import waves_rules as R   # noqa: E402


def pivots(prices, first="low"):
    """قمم وقيعان متناوبة من قائمة أسعار. first=low يعني أول نقطة قاع."""
    out, s = [], -1 if first == "low" else 1
    for n, p in enumerate(prices):
        out.append(N(i=n * 10, p=p, s=s, at=n * 10 + 3))
        s = -s
    return out


def bars_from(points, step=1.0, start=None):
    """شموع تمشي بخط مستقيم بين النقاط (كل شمعة خطوة 1)، مع ATR ثابت."""
    t = start or datetime(2026, 1, 5, 9, 30)
    out, price = [], points[0]
    for target in points[1:]:
        d = 1 if target > price else -1
        while (target - price) * d > 0:
            nxt = price + d * min(step, abs(target - price))
            up = d > 0           # فتيل بس عند طرف الحركة، عشان الشمعة بعد القاع/القمة ما تلمس نفس المستوى
            out.append(N(t=t, o=price, h=nxt + 0.1 if up else price, l=price if up else nxt - 0.1, c=nxt))
            price, t = nxt, t + timedelta(minutes=5)
    return out


class Strict(unittest.TestCase):
    def test_valid_impulse(self):
        self.assertEqual(R.impulse_reason([0, 10, 5, 20, 12, 30]), (None, None))

    def test_wave2_beyond_start(self):
        self.assertEqual(R.impulse_reason([0, 10, -1])[0], 2)
        self.assertEqual(R.impulse_reason([0, 10, 0])[0], 2)             # لمس البداية = تجاوز

    def test_wave3_shorter_than_wave1(self):
        n, why = R.impulse_reason([0, 10, 5, 12])
        self.assertEqual(n, 3)
        self.assertIn("أقصر", why)

    def test_wave3_must_pass_wave1_end(self):
        self.assertEqual(R.impulse_reason([0, 10, 2, 9])[0], 3)

    def test_wave3_shortest_among_135(self):
        n, why = R.impulse_reason([0, 10, 5, 17, 14, 24])               # 1=10، 3=12، 5=10
        self.assertIsNone(n)
        self.assertEqual(R.impulse_reason([0, 10, 5, 14, 11, 13])[0], None)   # 5 هي الأقصر، 3 مقبولة
        n, why = R.impulse_reason([0, 10, 5, 13, 11, 26])               # 3=8 أقصر من 1=10 و5=15
        self.assertEqual(n, 3)
        self.assertIn("الأقصر", why)

    def test_wave4_overlap(self):
        n, why = R.impulse_reason([0, 10, 4, 25, 9])
        self.assertEqual(n, 4)
        self.assertIn("تداخل", why)
        self.assertEqual(R.impulse_reason([0, 10, 4, 25, 10])[0], 4)     # لمس نهاية 1 = دخول

    def test_downtrend_is_mirrored(self):
        d = R.diagnose(pivots([100, 90, 95, 80, 88], first="high"))
        w5 = [x for x in d if x["kind"] == "W5"][0]
        self.assertTrue(w5["ok"])
        self.assertEqual(w5["side"], -1)
        bad = R.diagnose(pivots([100, 90, 95, 80, 91], first="high"))
        w5 = [x for x in bad if x["kind"] == "W5"][0]
        self.assertFalse(w5["ok"])
        self.assertIn("الموجة 4", w5["cancel"])

    def test_diagnose_cancel_reasons(self):
        d = R.diagnose(pivots([0, 10, -2]))
        self.assertEqual(d[0]["kind"], "W3")
        self.assertFalse(d[0]["ok"])
        self.assertEqual(d[0]["cancel_wave"], 2)
        self.assertIn("بداية الموجة 1", d[0]["cancel"])

    def test_diagnose_picks_longest_good(self):
        p = pivots([0, 10, 5, 20, 12])
        c = R.best_count(p)
        self.assertEqual(c["kind"], "W5")
        self.assertTrue(c["ok"])
        self.assertEqual(c["invalid"], 0)          # إبطال العد = بداية الموجة 1
        self.assertEqual(c["stop_zone"], 10)       # نطاق الإبطال الصارم = نهاية الموجة 1

    def test_abc_rules(self):
        base = [0, 10, 5, 20, 12, 30]
        ok = R.best_count(pivots(base + [18, 24]))
        self.assertEqual((ok["kind"], ok["ok"], ok["side"]), ("C", True, -1))
        b_too_high = R.diagnose(pivots(base + [18, 31]))[0]
        self.assertFalse(b_too_high["ok"])
        self.assertIn("B تجاوزت", b_too_high["cancel"])
        b_shallow = R.diagnose(pivots(base + [18, 19]))[0]
        self.assertIn("38%", b_shallow["cancel"])
        trunc = R.diagnose(pivots([0, 10, 5, 20, 12, 19, 14, 17]))[0]
        self.assertFalse(trunc["ok"])
        self.assertIn("منقطعة", trunc["cancel"])


class Degrees(unittest.TestCase):
    def setUp(self):
        self.imp = [0, 10, 5, 20, 12, 30]

    def test_complete_is_major_wave1(self):
        self.assertEqual(R.degree_state(pivots(self.imp))["stage"], "1")

    def test_major_wave2_in_progress(self):
        self.assertEqual(R.degree_state(pivots(self.imp + [18]))["stage"], "2")

    def test_major_wave3_after_exceeding_high(self):
        self.assertEqual(R.degree_state(pivots(self.imp + [18, 35]))["stage"], "3")

    def test_deep_retrace_becomes_abc(self):
        st = R.degree_state(pivots(self.imp + [-1]))
        self.assertEqual(st["stage"], "ABC")
        self.assertEqual(st["invalid"], 0)

    def test_none_without_impulse(self):
        self.assertIsNone(R.degree_state(pivots([0, 10, 5])))

    def test_live_break(self):
        self.assertIn("الموجة 4", R.broke_live("W5", 1, 12.0, 11.5, 20))
        self.assertIsNone(R.broke_live("W5", 1, 12.0, 13, 20))
        self.assertIn("بداية الموجة 1", R.broke_live("W3", 1, 5.0, 6, 9, start=6.5))


class Internal(unittest.TestCase):
    def leg(self, pts):
        bars = bars_from(pts)
        atr = [2.0] * len(bars)
        a = N(i=0, p=pts[0], s=-1, at=1)
        b = N(i=len(bars) - 1, p=pts[-1], s=1, at=len(bars) - 1)
        return bars, atr, a, b

    def test_motive_five_legs(self):
        bars, atr, a, b = self.leg([0, 10, 6, 20, 14, 30])
        r = R.internal(bars, atr, a, b, True, waves.zigzag, 1.0)
        self.assertEqual((r["status"], r["legs"]), ("ok", 5))

    def test_motive_three_legs_fails(self):
        bars, atr, a, b = self.leg([0, 20, 12, 30])
        r = R.internal(bars, atr, a, b, True, waves.zigzag, 1.0)
        self.assertEqual(r["status"], "fail")

    def test_motive_inner_overlap_fails(self):
        bars, atr, a, b = self.leg([0, 10, 6, 20, 8, 30])          # 4 دخلت نطاق 1
        r = R.internal(bars, atr, a, b, True, waves.zigzag, 1.0)
        self.assertEqual(r["status"], "fail")
        self.assertIn("تداخلت", r["text"])

    def test_corrective_three_legs(self):
        bars, atr, a, b = self.leg([30, 20, 25, 10])
        a.s, b.s = 1, -1
        r = R.internal(bars, atr, a, b, False, waves.zigzag, 1.0)
        self.assertEqual((r["status"], r["legs"]), ("ok", 3))

    def test_corrective_single_leg_fails(self):
        bars = bars_from([30, 10])
        atr = [2.0] * len(bars)
        a = N(i=0, p=30, s=1, at=1)
        b = N(i=len(bars) - 1, p=10, s=-1, at=len(bars) - 1)
        r = R.internal(bars, atr, a, b, False, waves.zigzag, 1.0)
        self.assertEqual(r["status"], "fail")

    def test_too_short_is_unclear(self):
        bars, atr, a, b = self.leg([0, 2, 1, 3])
        self.assertEqual(R.internal(bars, atr, a, b, True, waves.zigzag, 1.0)["status"], "unclear")


class Engine(unittest.TestCase):
    """التكامل: السلسلة الاصطناعية تعطي نموذج، والقاعدة المكسورة تلغيه."""
    def series(self, pts):
        warm = bars_from([100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101,
                          100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100])
        last = warm[-1]
        body = bars_from([100] + pts, start=last.t + timedelta(minutes=5))
        return warm + body

    def test_w3_found_when_rules_hold(self):
        b = self.series([130, 115, 140])           # 1: 100→130، 2: ترجع 115 (50%)، ثم كسر 130
        b = b + bars_from([140, 150], start=b[-1].t + timedelta(minutes=5))
        trades, armed = waves.scan(b, 15, False)
        kinds = [t["kind"] for t in trades] + [a["kind"] for a in armed]
        self.assertIn("W3", kinds)
        t = [t for t in trades if t["kind"] == "W3"]
        if t:
            self.assertIn("count", t[0])
            self.assertIn(t[0]["internal"], ("ok", "fail", "unclear"))

    def test_w3_rejected_when_wave2_breaks_start(self):
        b = self.series([130, 95, 140])            # الموجة 2 نزلت تحت بداية 1
        b = b + bars_from([140, 150], start=b[-1].t + timedelta(minutes=5))
        trades, armed = waves.scan(b, 15, False)
        self.assertFalse([t for t in trades + armed if t["kind"] == "W3" and t["piv"][0].p == 100 and t["piv"][2].p < 100])

    def test_w5_target_is_wave1_length(self):
        p = pivots([0, 10, 5, 20, 12])
        c = waves._w5(p)
        waves.W5_TARGET = "w1"
        c = waves._w5(p)
        self.assertEqual(c["target"], 12 + 10)
        self.assertEqual(c["ext_target"], 12 + 16.18)
        waves.W5_TARGET = "fib"
        self.assertAlmostEqual(waves._w5(p)["target"], 12 + 0.618 * 20)
        waves.W5_TARGET = "w1"

    def test_htf_denies_without_higher_frame(self):
        c = waves._w5(pivots([0, 10, 5, 20, 12]))
        self.assertEqual(waves.htf_status(None, c, datetime(2026, 1, 5)), (None, "بيانات الفريم الأعلى قليلة"))
        self.assertIsNone(waves.htf_status(None, dict(c, kind="C"), datetime(2026, 1, 5))[0])

    def test_alert_text_has_wave_info(self):
        p = pivots([0, 10, 5, 20, 12])
        c = waves._w5(p)
        it = dict(c, frame=15, count=R.best_count(p), internal="fail",
                  internal_waves=[(4, dict(status="fail", text="2 موجات داخلية"))], htf=True, htf_text="الفريم الأعلى يؤكد")
        txt = waves._wave_lines(it)
        for needle in ("إبطال العد", "نطاق الإبطال الصارم", "التركيب الداخلي يخالف", "الفريم الأعلى", "طول الموجة 1"):
            self.assertIn(needle, txt)

    def test_nested_w3_inside_w5(self):
        """موجة 3 تبدأ من قاع الموجة 4 = موجة 3 فرعية داخل 5، والهدف الممتد ما يختلط مع هدف الوسيط."""
        p = pivots([0, 10, 5, 20, 12, 22, 19])          # 0..4 ثم 5 جارية: القاع 12 هو نهاية الموجة 4
        cnt = R.best_count(p[:5])
        c3 = waves._w3(p[4:7])
        a = dict(c3, frame=15, stop=18.0, rr=3.0, count=cnt, degree=None)
        self.assertIsNotNone(waves.parent_note(a))
        txt = waves._wave_lines(a)
        self.assertIn("موجة 3 فرعية داخل الموجة 5", txt)
        self.assertIn("هدف الموجة 5", txt)
        import waves_plan
        waves_plan.set_cal({"W3": dict(n=100, r=[0.5, 0.73, 1.2], t=[1, 1, 1])})
        try:
            med = waves.median_target(a)
            self.assertAlmostEqual(med, 19 + 0.73 * 10, places=6)
            line = waves._target_line(dict(a, level=22.0))
            self.assertIn("وسيط التاريخ", line)
            self.assertIn("هدف ممتد", line)
        finally:
            waves_plan.set_cal(None)

    def test_weekend_footer(self):
        import clock
        self.assertTrue(clock.weekend_closed(datetime(2026, 12, 19, 15, 5, tzinfo=clock.NY).timestamp()))
        self.assertFalse(clock.weekend_closed(datetime(2026, 12, 21, 10, 0, tzinfo=clock.NY).timestamp()))


if __name__ == "__main__":
    unittest.main()
