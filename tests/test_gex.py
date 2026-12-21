"""اختبار حساب الجاما على سلسلة أوبشن مصطنعة: python -m unittest tests/test_gex.py"""
import math
import os
import sys
import unittest
from datetime import datetime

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


if __name__ == "__main__":
    unittest.main()
