import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as N

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import opening as o


def data(**kw):
    d = {"day": "2026-12-21", "price": 7440.0, "prev_close": 7400.0, "prev_high": 7480.0, "prev_low": 7360.0,
         "pm_high": 7445.0, "pm_low": 7395.0, "vwap": 7420.0, "atr_h1": 20.0, "atr_h4": 40.0, "atr_d": 80.0,
         "bos": 1, "zones": [], "stocks": {"NVDA": 1, "AAPL": 1, "MSFT": 1, "TSLA": -1, "AMD": 1},
         "gamma": None, "news": [], "recent": [(7420, 7440, 7415, 7438)] * 6}
    d.update(kw)
    return d


def bars(*rows):
    start = datetime(2026, 12, 21, 9, 30, tzinfo=o.NY)
    return [N(t=start + timedelta(minutes=5 * i), o=a, h=b, l=c, c=d) for i, (a, b, c, d) in enumerate(rows)]


class OpeningTest(unittest.TestCase):
    def test_trend_card(self):
        c = o.decide(data())
        self.assertEqual((c["scenario"], c["side"], c["strike"]), ("trend", "CALL", 7445))
        self.assertEqual((c["tp1"], c["tp2"], c["stop"]), (7445.0, 7451.0, 7432.0))

    def test_no_trade_without_confirmation(self):
        self.assertIsNone(o.decide(data(bos=-1))["side"])
        late = o.decide(data(news=[{"time": "10:00", "title": "ISM"}]))
        self.assertIsNone(late["side"])
        self.assertIn("ISM", late["why"])

    def test_sweep_at_previous_high_needs_fake_break(self):
        c = o.decide(data(price=7478.0, prev_close=7470.0))
        self.assertEqual((c["scenario"], c["side"]), ("sweep", "PUT"))
        none = o.evaluate(c, bars((7478, 7479, 7470, 7472), (7472, 7473, 7468, 7470), (7470, 7471, 7465, 7466)))
        self.assertFalse(none["traded"])
        hit = o.evaluate(c, bars((7478, 7483, 7474, 7476), (7476, 7477, 7455, 7460), (7460, 7462, 7458, 7459)))
        self.assertTrue(hit["traded"] and hit["points"] > 0)

    def test_stop_and_mistake(self):
        c = o.decide(data())
        r = o.evaluate(c, bars((7440, 7441, 7425, 7428), (7428, 7430, 7420, 7422), (7422, 7425, 7418, 7420)))
        self.assertEqual((r["outcome"], r["points"]), ("ضرب الوقف", -12.0))
        self.assertIn("الاتجاه غلط من أول شمعة", r["mistakes"])
        s = o.summary([{"card": c, "result": r}])
        self.assertEqual((s["trades"], s["wins"], s["stops"]), (1, 0, 1))

    def test_targets(self):
        c = o.decide(data())
        r = o.evaluate(c, bars((7440, 7450, 7438, 7449), (7449, 7456, 7447, 7455), (7455, 7458, 7450, 7452)))
        self.assertEqual((r["outcome"], r["points"]), ("وصل الهدف الثاني", 8.0))

    def test_collect_ignores_bars_after_cut(self):
        def c(t, price):
            return N(t=t, o=price, h=price + 1, l=price - 1, c=price, v=100.0)

        day = datetime(2026, 12, 21, tzinfo=o.NY)
        prev = day - timedelta(days=3)
        cash = [c(prev.replace(hour=9, minute=30) + timedelta(minutes=5 * i), 7400) for i in range(78)]
        es = [c(x.t, 7410) for x in cash]
        es += [c(day.replace(hour=4) + timedelta(minutes=5 * i), 7430) for i in range(64)]
        es += [c(day.replace(hour=9, minute=20), 9999)]
        m = {"spx": cash, "es": es, "stocks": {},
             "hourly": [c(day - timedelta(hours=80 - i), 7410) for i in range(75)],
             "daily": [c(day - timedelta(days=30 - i), 7400) for i in range(25)]}
        d = o.collect(m, day.date())
        self.assertEqual((d["price"], d["prev_close"]), (7420.0, 7400))


if __name__ == "__main__":
    unittest.main()
