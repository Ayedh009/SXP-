"""فحص مؤقت: أي طلب من ياهو يرجع شموع ES الحديثة."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")


def probe(label, symbol, **params):
    for host in ("query1", "query2"):
        try:
            r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}", params=params,
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
            res = r.json()["chart"]["result"][0]
            ts = res.get("timestamp") or []
            close = res["indicators"]["quote"][0].get("close") or []
            good = [t for t, c in zip(ts, close) if c is not None]
            fmt = lambda t: datetime.fromtimestamp(t, NY).strftime("%m-%d %H:%M")
            today = [t for t in good if datetime.fromtimestamp(t, NY).date() == datetime.now(NY).date()]
            print(label, symbol, host, len(good), "last", fmt(good[-1]) if good else None,
                  "today", len(today), fmt(today[0]) if today else "", flush=True)
        except Exception as e:
            print(label, symbol, host, type(e).__name__, str(e)[:100], flush=True)


now = int(time.time())
for sym in ("ES=F", "ESH27.CME"):
    probe("5d", sym, interval="5m", range="5d", includePrePost="false")
    probe("5d-pre", sym, interval="5m", range="5d", includePrePost="true")
    probe("period", sym, interval="5m", period1=now - 5 * 86400, period2=now, includePrePost="true")
    probe("1d", sym, interval="5m", range="1d", includePrePost="false")
    probe("1m", sym, interval="1m", range="1d", includePrePost="true")
probe("60m", "ES=F", interval="60m", range="1mo")


def days(sym, **params):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params=params,
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    res = r.json()["chart"]["result"][0]
    close = res["indicators"]["quote"][0]["close"]
    out = {}
    for t, c in zip(res["timestamp"], close):
        d = datetime.fromtimestamp(t, NY)
        if c is not None and d.hour * 60 + d.minute < 570 and d.hour >= 4:
            out[d.strftime("%m-%d")] = out.get(d.strftime("%m-%d"), 0) + 1
    print("premarket-bars", sym, out, flush=True)


days("ES=F", interval="5m", range="1mo")
days("SPY", interval="5m", range="5d", includePrePost="true")
r = requests.post("https://api.hyperliquid.xyz/info", timeout=25, json={"type": "candleSnapshot", "req": {
    "coin": "xyz:SP500", "interval": "5m", "startTime": (now - 36 * 3600) * 1000, "endTime": now * 1000}})
j = r.json()
print("hl", r.status_code, len(j), j[0] if j else None, j[-1] if j else None, flush=True)
