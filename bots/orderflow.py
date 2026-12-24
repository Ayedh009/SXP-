"""أوردرفلو من هايبرليكويد (xyz:SP500): تسجيل في الخلفية + تنبيه الصفقات الكبيرة.

تجربة: ما تدخل في أي إشارة أو قرار. السجل:
  stats/orderflow/<يوم>_<النظام>.csv        سطر لكل دقيقة: السعر، الشراء، البيع، الدلتا، أكبر جدارين
  stats/orderflow/<يوم>_<النظام>_big.csv    الصفقات من ربع مليون دولار وفوق
التقرير بعد أسبوعين: python tools/orderflow_report.py
"""
import csv
import json
import os
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
URL = "wss://api.hyperliquid.xyz/ws"
COIN = "xyz:SP500"
FOLDER = "stats/orderflow"
RECORD_USD = 250_000        # تنسجل
ALERT_USD = 1_000_000       # ترسل لك
COOLDOWN = 300              # رسالة وحدة لكل اتجاه كل 5 دقايق
MAX_LAG = 30                # صفقة أقدم من كذا ما ترسل


def _add(path, header, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(header)
        w.writerow(row)


class Flow:
    """يجمع الصفقات ودفتر الأوامر. بدون شبكة، عشان يتختبر."""

    def __init__(self, name, send=None, folder=FOLDER):
        self.name, self.send, self.folder = name, send, folder
        self.minute, self.book, self.sent = None, None, {}
        self.orders = {}            # (وقت، اتجاه) -> صفقة سوق وحدة ممكن تنقسم على عدة أوامر
        self.seen = None            # وقت أول اتصال: ما نحسب الصفقات القديمة

    def path(self, t, kind=""):
        return os.path.join(self.folder, f"{datetime.fromtimestamp(t, NY):%Y-%m-%d}_{self.name}{kind}.csv")

    def on_book(self, data):
        bids, asks = data["levels"]
        def wall(side):
            top = max(side, key=lambda x: float(x["sz"]))
            px = float(top["px"])
            return px, round(px * float(top["sz"]))
        if bids and asks:
            self.book = wall(bids) + wall(asks)

    def on_trades(self, trades, now):
        for x in trades:
            ms, side = x["time"], x["side"]          # B = المشتري هو المبادر، A = البائع
            if self.seen is None:
                self.seen = now
            if ms / 1000 < self.seen - 2:
                continue
            px, sz = float(x["px"]), float(x["sz"])
            o = self.orders.setdefault((ms, side), [0.0, px, px])
            o[0] += px * sz
            o[2] = px
        self.flush(now)

    def flush(self, now):
        """الصفقات اللي مر عليها ثانيتين مكتملة: تنضاف لدقيقتها."""
        for key in sorted(k for k in self.orders if k[0] / 1000 <= now - 2):
            usd, first, last = self.orders.pop(key)
            ms, side = key
            t = ms / 1000
            self._roll(t)
            m = self.minute
            m["buy" if side == "B" else "sell"] += usd
            m["n"] += 1
            m["last"] = last
            if usd >= RECORD_USD:
                self._big(t, side, usd, first, last, now)
        if self.minute and now >= self.minute["start"] + 65:
            self._close()

    def _roll(self, t):
        start = int(t // 60) * 60
        if self.minute and start > self.minute["start"]:
            self._close()
        if not self.minute:
            self.minute = {"start": start, "buy": 0.0, "sell": 0.0, "n": 0, "last": None}

    def _close(self):
        m, self.minute = self.minute, None
        book = self.book or ("", "", "", "")
        _add(self.path(m["start"]), ["t", "price", "buy_usd", "sell_usd", "delta_usd", "orders",
                                     "bid_wall", "bid_usd", "ask_wall", "ask_usd"],
             [m["start"], m["last"], round(m["buy"]), round(m["sell"]), round(m["buy"] - m["sell"]), m["n"], *book])

    def _big(self, t, side, usd, first, last, now):
        _add(self.path(t, "_big"), ["t", "side", "usd", "first", "last"], [round(t, 1), side, round(usd), first, last])
        if usd < ALERT_USD or not self.send or now - t > MAX_LAG or now - self.sent.get(side, 0) < COOLDOWN:
            return
        self.sent[side] = now
        kind = "🟢 شراء كبير" if side == "B" else "🔴 بيع كبير"
        self.send(f"🐋 {kind} (هايبرليكويد)\n"
                  f"القيمة: {usd / 1e6:,.1f} مليون دولار\nالسعر: {last:,.1f}\n"
                  f"الوقت: {datetime.fromtimestamp(t, NY):%H:%M:%S} نيويورك\n"
                  "⚠️ سوق هايبرليكويد مو SPX/ES، وتحت التجربة")


def run(flow, seconds=None):
    """اتصال مباشر، يعيد المحاولة لو انقطع."""
    import websocket                       # websocket-client
    end = time.time() + seconds if seconds else None
    while not end or time.time() < end:
        ws = None
        try:
            ws = websocket.create_connection(URL, timeout=10)
            for sub in ({"type": "trades", "coin": COIN}, {"type": "l2Book", "coin": COIN, "nSigFigs": 4}):
                ws.send(json.dumps({"method": "subscribe", "subscription": sub}))
            flow.seen, ping = time.time(), time.time()
            while not end or time.time() < end:
                try:
                    msg = json.loads(ws.recv())
                except websocket.WebSocketTimeoutException:
                    msg = {}
                now = time.time()
                if msg.get("channel") == "trades":
                    flow.on_trades(msg["data"], now)
                elif msg.get("channel") == "l2Book":
                    flow.on_book(msg["data"])
                flow.flush(now)
                if now - ping > 30:
                    ws.send(json.dumps({"method": "ping"}))
                    ping = now
        except Exception as e:
            print("orderflow:", type(e).__name__, e)
            time.sleep(10)
        finally:
            if ws:
                ws.close()


def start(name, send):
    threading.Thread(target=run, args=(Flow(name, send),), daemon=True, name="orderflow").start()


if __name__ == "__main__":                 # فحص: python bots/orderflow.py [ثواني]
    import sys
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 180
    flow = Flow("check", folder="/tmp/orderflow")
    run(flow, secs)
    flow.flush(time.time() + 90)
    for f in sorted(os.listdir("/tmp/orderflow")) if os.path.isdir("/tmp/orderflow") else []:
        print("==", f)
        print(open(os.path.join("/tmp/orderflow", f), encoding="utf-8").read())
    print("book", flow.book)
