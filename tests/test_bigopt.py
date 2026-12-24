import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import bigopt as b


def row(name, volume, price=10.0, bid=9.0, ask=10.0):
    return {"option": name, "volume": volume, "last_trade_price": price, "bid": bid, "ask": ask}


class BigOptTest(unittest.TestCase):
    def test_only_new_volume_that_looks_bought(self):
        first = [row("SPXW261224C07400000", 1000), row("SPXW261224P07300000", 0)]
        second = [row("SPXW261224C07400000", 1700), row("SPXW261224P07300000", 900, price=9.1),
                  row("SPXW261224P07200000", 499)]
        state, now = {}, datetime(2026, 12, 24, 10, 0, tzinfo=b.NY)
        data = {"_SPX": first}
        self.assertEqual(b.scan(state, now, lambda s: data.get(s, [])), ([], []))
        data["_SPX"] = second
        spx, stocks = b.scan(state, now + timedelta(minutes=15), lambda s: data.get(s, []))
        self.assertEqual([(x["strike"], x["added"], x["right"], x["exp"]) for x in spx],
                         [(7400, 700, "كول", "2026-12-24")])
        self.assertIn("700 عقد × 10.00 = 700 ألف$", b.message(spx, stocks, now))

    def test_group_registration_only_by_owner(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(b, "CHAT_FILE", os.path.join(d, "c.json")):
            msg = {"text": "/options@spx_bot", "chat": {"id": -100, "type": "supergroup"}, "from": {"id": 5}}
            self.assertIsNone(b.register(msg, ["9"]))
            self.assertIsNone(b.group())
            self.assertEqual(b.register(msg, ["5"]), "-100")
            self.assertEqual(b.group(), "-100")


if __name__ == "__main__":
    unittest.main()
