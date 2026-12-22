import datetime
import os
import sys
import unittest
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "bots")]
import gex  # noqa: E402
import ladder  # noqa: E402


class LadderTest(unittest.TestCase):
    def test_build(self):
        now = datetime.datetime(2026, 12, 21, 12, 0, tzinfo=ZoneInfo("America/New_York"))
        rows = [dict(option=f"SPXW261221{r}{k * 1000:08d}", bid=5, ask=6, volume=100, open_interest=1000,
                     iv=0.15, gamma=0.001, last_trade_price=5) for k in range(7250, 7400, 5) for r in "CP"]
        d = ladder.build(rows, 7318, now, gex)
        self.assertEqual(d["exp"], "2026-12-21")
        first = d["tabs"]["liq"][0]
        self.assertEqual(first[0], 7380)
        self.assertEqual(first[3], first[1] + first[2])
        self.assertNotIn("premium", str(d))
        self.assertIn("hz", d)
        self.assertEqual(d["call_pct"] + d["put_pct"], 100)

    def test_indicators(self):
        c = [7000 + i * 0.5 + (i % 3) for i in range(120)]
        self.assertGreater(ladder.rsi(c), 50)
        self.assertEqual(ladder.chips({"M5": c})["M5"][0], "CALL")


if __name__ == "__main__":
    unittest.main()
