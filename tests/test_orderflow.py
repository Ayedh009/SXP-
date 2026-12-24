import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import orderflow as f


def trade(t, side, sz, px=7300):
    return {"time": int(t * 1000), "side": side, "px": str(px), "sz": str(sz)}


class OrderflowTest(unittest.TestCase):
    def test_groups_fills_records_and_alerts_once(self):
        sent = []
        with tempfile.TemporaryDirectory() as d:
            flow = f.Flow("t", sent.append, d)
            t = 1_800_000_000
            flow.on_trades([trade(t - 100, "B", 500)], t)          # قديمة قبل الاتصال
            flow.on_trades([trade(t + 1, "B", 80), trade(t + 1, "B", 70), trade(t + 2, "A", 10)], t + 2)
            self.assertEqual(sent, [])
            flow.on_book({"levels": [[{"px": "7299", "sz": "5"}], [{"px": "7301", "sz": "9"}]]})
            flow.on_trades([], t + 5)
            self.assertEqual(len(sent), 1)                        # 150 عقد = 1.1 مليون
            self.assertIn("شراء كبير", sent[0])
            flow.on_trades([trade(t + 6, "B", 200)], t + 9)
            self.assertEqual(len(sent), 1)                        # خلال 5 دقايق
            flow.flush(t + 200)
            names = sorted(os.listdir(d))
            self.assertEqual(len(names), 2)
            with open(os.path.join(d, names[0]), encoding="utf-8") as fh:
                row = fh.read().splitlines()[1].split(",")
            self.assertEqual(row[2:6], ["2555000", "73000", "2482000", "3"])


if __name__ == "__main__":
    unittest.main()
