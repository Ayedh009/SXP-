"""اختبار حساب الجاما على سلسلة أوبشن مصطنعة: python -m unittest tests/test_gex.py"""
import math
import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import gex  # noqa: E402

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=gex.NY)


def chain(call_peak=7300, put_peak=7250):
    rows = []
    for k in range(6900, 7700, 5):
        for r, peak in (("C", call_peak), ("P", put_peak)):
            oi = 4000 * math.exp(-((k - peak) / 80) ** 2)
            rows.append({"option": f"SPXW261221{r}{k * 1000:08d}", "open_interest": oi, "iv": 0.13, "gamma": 0.001})
    return gex.parse_rows(rows)


class GexTest(unittest.TestCase):
    def test_parse_symbol(self):
        o = gex.parse_rows([{"option": "SPXW261221P07250000", "open_interest": "10", "iv": "0.2"}])[0]
        self.assertEqual((o["right"], o["k"], str(o["exp"])), ("P", 7250.0, "2026-12-21"))

    def test_signs_and_walls(self):
        c = gex.compute(7301.0, None, chain(), NOW)
        self.assertTrue(all(v > 0 for _, v in c["top_c"]))
        self.assertTrue(all(v < 0 for _, v in c["top_p"]))
        self.assertAlmostEqual(c["net"], c["tc"] + c["tp"])
        self.assertGreaterEqual(c["call_wall"], 7301)
        self.assertLessEqual(c["put_wall"], 7301)

    def test_zero_gamma_between_peaks(self):
        c = gex.compute(7275.0, None, chain(), NOW)
        self.assertIsNotNone(c["zg"])
        self.assertTrue(7250 < c["zg"] < 7300)

    def test_message_format(self):
        c = gex.compute(7301.0, None, chain(), NOW)
        text = gex.main_block(c)
        for part in ("SPX Gamma Exposure Update (20261221)", "Top 5 Call Positions", "Top 5 Put Positions",
                     "Total Call Gamma", "Net Gamma", "Zero Gamma"):
            self.assertIn(part, text)


class WallAlertTest(unittest.TestCase):
    C = {"top_c": [(7350, 9.0)], "top_p": [(7300, -9.0)], "call_wall": 7350, "put_wall": 7300, "pos": True, "zg": 7320}

    def ns(self, price, o, h, l, c):
        from types import SimpleNamespace as N
        bar = N(t=datetime(2026, 12, 21, 9, 55, tzinfo=gex.NY), o=o, h=h, l=l, c=c)
        return N(price=price, now=datetime(2026, 12, 21, 10, 1, tzinfo=gex.NY), closed=[bar], stale=False)

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(gex.sweep, "LOG", os.path.join(d.name, "s.csv"))
        p.start()
        self.addCleanup(p.stop)

    def bar(self, minute, o, h, l, c):
        from types import SimpleNamespace as N
        return N(t=datetime(2026, 12, 21, 9, 55, tzinfo=gex.NY) + timedelta(minutes=minute), o=o, h=h, l=l, c=c)

    def later(self, ns, bar):
        ns.closed, ns.price, ns.now = ns.closed + [bar], bar.c, bar.t + timedelta(minutes=6)
        return ns

    def test_sweep_trade_full_path(self):
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        self.assertIn("دخول بوت", gex.wall_alerts(state, ns, self.C)[0])
        self.assertEqual(state["trade"]["targets"][-1], [7300, "الجدار المقابل"])
        out = gex.wall_alerts(state, self.later(ns, self.bar(5, 7345, 7346, 7341, 7342)), self.C)
        self.assertTrue(any("تأكيد" in m for m in out))
        out = gex.wall_alerts(state, self.later(ns, self.bar(10, 7342, 7343, 7319, 7321)), self.C)
        self.assertTrue(any("وصل TP1" in m for m in out))
        out = gex.wall_alerts(state, self.later(ns, self.bar(15, 7321, 7322, 7299, 7303)), self.C)
        self.assertTrue(any("آخر هدف TP2" in m for m in out))
        self.assertNotIn("trade", state)
        self.assertIn("1 صفقة", gex.sweep.stats_text())

    def test_targets_are_liquidity_in_the_way(self):
        def at(day, hour, low):
            from types import SimpleNamespace as N
            return N(t=datetime(2026, 12, day, hour, 0, tzinfo=gex.NY), o=low + 2, h=low + 4, l=low, c=low + 2)

        bars = [at(18, 11, 7322), at(20, 20, 7333), at(21, 9, 7334), at(21, 10, 7345)]
        c = {"top_c": [(7350, 9.0)], "top_p": [(7300, -9.0), (7310, -5.0)], "zg": 7320}
        got = gex.sweep.targets(bars, "PUT", 7345, 7351, c)
        self.assertEqual([p for p, _ in got], [7333, 7322, 7310, 7300])
        self.assertIn("قاع الليل", got[0][1])
        self.assertIn("قاع أمس", got[1][1])
        self.assertEqual(got[-1][1], "الجدار المقابل")

    def test_negative_gamma_waits_then_runs(self):
        c = {**self.C, "pos": False}
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        self.assertIn("لا تدخل الحين", gex.wall_alerts(state, ns, c)[0])
        self.assertTrue(state["trade"]["waiting"])
        out = gex.wall_alerts(state, self.later(ns, self.bar(5, 7345, 7346, 7341, 7342)), c)
        self.assertTrue(any("ادخل بوت" in m for m in out))
        out = gex.wall_alerts(state, self.later(ns, self.bar(10, 7342, 7343, 7299, 7303)), c)
        self.assertTrue(any("لا تقفل الباقي" in m for m in out))
        self.assertTrue(all(t["hit"] for t in gex.sweep.snapshot(state["trade"])["targets"]))
        out = gex.wall_alerts(state, self.later(ns, self.bar(15, 7303, 7323, 7302, 7322)), c)
        self.assertTrue(any("الملاحق" in m for m in out))
        self.assertNotIn("trade", state)

    def test_negative_gamma_cancels_without_confirmation(self):
        c = {**self.C, "pos": False}
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        gex.wall_alerts(state, ns, c)
        out = gex.wall_alerts(state, self.later(ns, self.bar(5, 7345, 7355, 7345, 7354)), c)
        self.assertTrue(any("ألغيت" in m for m in out))
        self.assertNotIn("trade", state)
        self.assertIn("ما فيه صفقات", gex.sweep.stats_text())

    def test_stop_needs_close_beyond_wick(self):
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        gex.wall_alerts(state, ns, self.C)
        gex.wall_alerts(state, self.later(ns, self.bar(5, 7345, 7353, 7345, 7350)), self.C)     # ذيل فقط
        self.assertIn("trade", state)
        out = gex.wall_alerts(state, self.later(ns, self.bar(10, 7350, 7355, 7349, 7354)), self.C)
        self.assertTrue(any("ضرب الوقف" in m and "-9.0" in m for m in out))
        self.assertNotIn("trade", state)

    def test_hard_stop_on_live_price(self):
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        gex.wall_alerts(state, ns, self.C)
        self.assertEqual(state["trade"]["stop"], 7353)
        ns.price = 7358.5
        self.assertTrue(any("الطوارئ" in m for m in gex.wall_alerts(state, ns, self.C)))
        self.assertNotIn("trade", state)

    def test_entry_filters(self):
        early = self.ns(7345, 7347, 7351, 7344, 7345)
        early.now = early.now.replace(hour=9, minute=40)
        early.closed[0].t = early.now.replace(minute=34)
        state = {}
        gex.wall_alerts(state, early, self.C)
        self.assertNotIn("trade", state)
        near_target = {**self.C, "zg": 7340}                       # هدف على 5 نقاط ووقف على 8
        gex.wall_alerts(state, self.ns(7345, 7347, 7351, 7344, 7345), near_target)
        self.assertNotIn("trade", state)
        weak = {**self.C, "call_wall": 7400}                       # 7350 مو الجدار الأساسي
        gex.wall_alerts(state, self.ns(7345, 7347, 7351, 7344, 7345), weak)
        self.assertNotIn("trade", state)

    def test_near_once(self):
        state, ns = {}, self.ns(7346, 7340, 7345, 7339, 7344)
        self.assertIn("قرب من جدار الكول", gex.wall_alerts(state, ns, self.C)[0])
        self.assertEqual(gex.wall_alerts(state, ns, self.C), [])

    def test_far_is_quiet(self):
        self.assertEqual(gex.wall_alerts({}, self.ns(7325, 7324, 7327, 7322, 7325), self.C), [])

    def test_call_wall_rejection_is_put(self):
        state, ns = {}, self.ns(7345, 7347, 7351, 7344, 7345)
        out = gex.wall_alerts(state, ns, self.C)
        self.assertIn("PUT", out[0])
        self.assertEqual(len(out), 1)
        self.assertEqual(gex.wall_alerts(state, ns, self.C), [])

    def test_put_wall_rejection_is_call(self):
        out = gex.wall_alerts({}, self.ns(7306, 7303, 7307, 7299, 7306), self.C)
        self.assertIn("CALL", out[0])

    def test_breakout_is_not_rejection(self):
        out = gex.wall_alerts({}, self.ns(7354, 7347, 7355, 7346, 7354), self.C)
        self.assertFalse(any("إشارة بوت (PUT)" in m for m in out))


class NightPriceTest(unittest.TestCase):
    MSG = ("SPX Gamma Exposure Update (20261222) Current Price: $7,349.16 Top 5 Call Positions - Strike: $7,350 | "
           "Gamma: 645 - Strike: $7,325 | Gamma: 307 Top 5 Put Positions - Strike: $7,300 | Gamma: -311 "
           "- Strike: $7,260 | Gamma: -258 Total Call Gamma: 952 Zero Gamma: $7,308.04")

    def reply(self, when, live):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(gex, "USER_FILE", os.path.join(d, "u.json")), \
                mock.patch.object(gex, "market_levels", lambda now: None), \
                mock.patch.object(gex, "publish_async", lambda *a: None):
            return gex.handle_user(self.MSG, when, live)

    def test_night_uses_live_price(self):
        out = self.reply(datetime(2026, 12, 22, 0, 30, tzinfo=gex.NY), 7306.0)
        self.assertIn("جدار الكول 7,350 (+44)", out)
        self.assertIn("سالبة", out)

    def test_day_keeps_message_price(self):
        out = self.reply(datetime(2026, 12, 22, 10, 30, tzinfo=gex.NY), 7306.0)
        self.assertIn("جدار الكول 7,350 (+1)", out)



class LevelChangeTest(unittest.TestCase):
    def test_change_must_hold_and_cboe_ignored(self):
        c = {"user": True, "price": 7340.0, "call_wall": 7350, "put_wall": 7300, "magnet": 7350, "zg": 7320.0}
        st = {}
        self.assertEqual(gex.level_changes(st, c, 0), [])
        moved = {**c, "call_wall": 7375, "zg": 7322.0}
        self.assertEqual(gex.level_changes(st, moved, 10), [])
        self.assertEqual(gex.level_changes(st, c, 100), [])              # رجع قبل ما يثبت
        self.assertEqual(gex.level_changes(st, moved, 200), [])
        out = gex.level_changes(st, moved, 400)
        self.assertIn("7,350 صار 7,375", out[0])
        self.assertNotIn("صفر", out[0])                                  # تحرك نقطتين فقط
        self.assertEqual(gex.level_changes(st, {**moved, "user": False, "put_wall": 7200}, 2000), [])


class GammaFeedTest(unittest.TestCase):
    def page(self, when):
        msg = NightPriceTest.MSG.replace("SPX Gamma", "📊 SPX Gamma").replace(" - ", "<br/>- ")
        return ('<div data-post="x/10"><div class="tgme_widget_message_text js-message_text" dir="auto">' + msg +
                '</div><time datetime="' + when + '" class="time">t</time></div>'
                '<div data-post="x/11"><div class="tgme_widget_message_text">hello</div><time datetime="' + when + '">t</time></div>')

    def test_reads_latest_fresh_message(self):
        import gamma_feed
        now = datetime.fromisoformat("2026-12-22T12:50:00+00:00").astimezone(gex.NY)
        mid, c = gamma_feed.read(self.page("2026-12-22T12:48:00+00:00"), now, 7340.0)
        self.assertEqual((mid, c["price"], c["call_wall"], c["put_wall"]), (10, 7340.0, 7350, 7300))
        self.assertIsNone(gamma_feed.read(self.page("2026-12-22T12:00:00+00:00"), now))

if __name__ == "__main__":
    unittest.main()
