"""يقيس تأخر أسعار Yahoo و Hyperliquid الحين ويضيف النتيجة في stats/feed_delay.md."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

NY = ZoneInfo("America/New_York")
UA = {"User-Agent": "Mozilla/5.0"}


def yahoo(sym):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                     params={"interval": "1m", "range": "1d"}, headers=UA, timeout=20)
    r.raise_for_status()
    m = r.json()["chart"]["result"][0]["meta"]
    return m["regularMarketPrice"], m["regularMarketTime"]


def hyper():
    now = int(time.time())
    r = requests.post("https://api.hyperliquid.xyz/info", timeout=15, json={
        "type": "candleSnapshot", "req": {"coin": "xyz:SP500", "interval": "1m",
                                          "startTime": (now - 1800) * 1000, "endTime": now * 1000}})
    r.raise_for_status()
    x = r.json()[-1]
    return float(x["c"]), min(x["T"] / 1000, time.time())


lines = [f"\n## {datetime.now(NY):%Y-%m-%d %H:%M} نيويورك", "",
         "| المصدر | السعر | آخر تحديث | التأخير (ثانية) |", "|---|---|---|---|"]
for name, fn in (("SPX", lambda: yahoo("%5EGSPC")), ("ES", lambda: yahoo("ES=F")),
                 ("NQ", lambda: yahoo("NQ=F")), ("Hyperliquid", hyper)):
    try:
        price, t = fn()
        lines.append(f"| {name} | {price:,.2f} | {datetime.fromtimestamp(t, NY):%m-%d %H:%M:%S} | {max(time.time() - t, 0):.0f} |")
    except Exception as e:
        lines.append(f"| {name} | فشل: {type(e).__name__} | | |")
text = "\n".join(lines) + "\n"
print(text)
with open("stats/feed_delay.md", "a", encoding="utf-8") as fh:
    fh.write(text)
