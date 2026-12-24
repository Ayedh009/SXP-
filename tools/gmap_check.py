"""يفتح اللوحة في متصفح حقيقي بمكتبة الشارت الأصلية ويتأكد أن شارت الجاما يشتغل. يفشل برسالة واضحة."""
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time

from playwright.sync_api import sync_playwright

LIB = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fail(msg):
    print(f"::error::{msg}")
    sys.exit(1)


site = os.path.join(tempfile.mkdtemp(), "site")
shutil.copytree(os.path.join(ROOT, "docs"), site)
os.makedirs(os.path.join(site, "data"), exist_ok=True)
os.makedirs(os.path.join(site, "vendor"), exist_ok=True)
shutil.copy(LIB, os.path.join(site, "vendor", "lightweight-charts.standalone.production.js"))
now = int(time.time()) // 300 * 300
for tf, sec in (("5m", 300), ("15m", 900), ("1h", 3600), ("4h", 14400), ("1d", 86400)):
    start = now // sec * sec - 199 * sec
    bars = [[start + i * sec, 7340, 7346 + i % 5, 7336, 7342, 1] for i in range(200)]
    with open(os.path.join(site, "data", f"candles_{tf}.json"), "w") as fh:
        json.dump({"tf": tf, "bars": bars}, fh)
gamma = {"updated": now, "call_wall": 7350, "put_wall": 7300, "zg": 7306, "magnet": 7350,
         "top_c": [[7350, 6e8], [7375, 3e8], [7400, 3e8], [7325, 2e8], [7300, 2e8]],
         "top_p": [[7300, -3e8], [7260, -2e8], [7210, -1e8], [7275, -1e8], [7200, -1e8]],
         "history": [{"t": now - 20000, "cw": 7340, "pw": 7275}, {"t": now - 6000, "cw": 7350, "pw": 7300}]}
with open(os.path.join(site, "data", "gamma.json"), "w") as fh:
    json.dump(gamma, fh)

trade = {"updated": now, "since": now - 300, "status": "open", "side": "PUT", "wall": 7350, "gamma": "+",
         "entry": 7342, "mss": 7338, "confirmed": False, "stop": 7351, "stopped": False, "result": "", "points": None,
         "targets": [{"price": 7338.5, "name": "قاع صغير", "hit": False}, {"price": 7300, "name": "الجدار المقابل", "hit": False}]}
with open(os.path.join(site, "data", "gamma_trade.json"), "w") as fh:
    json.dump(trade, fh)

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=site)
handler.func.log_message = lambda *a: None
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=server.serve_forever, daemon=True).start()

with sync_playwright() as p:
    browser = p.webkit.launch()                    # نفس محرك سفاري في الآيفون
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    feed = {"end": now}                            # Hyperliquid وهمي: نفس الأسعار، ويتقدم الوقت بعد «الرجوع»

    def hl(route):
        req = route.request.post_data_json["req"]
        step = {"3m": 180, "5m": 300}[req["interval"]]
        t = int(req["startTime"] / 1000) // step * step
        rows = []
        while t <= feed["end"]:
            rows.append({"t": t * 1000, "o": "7340", "h": "7345", "l": "7336", "c": "7342", "v": "1"})
            t += step
        route.fulfill(status=200, content_type="application/json", body=json.dumps(rows),
                      headers={"access-control-allow-origin": "*"})
    page.route_web_socket("**/*hyperliquid*/**", lambda ws: None)
    page.route("**/*hyperliquid*/info", hl)
    page.route("**/*workers.dev/**", lambda r: r.abort())
    page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html")
    page.wait_for_timeout(4000)
    state = "() => { const s = window.__gmap; return s ? {bars: s.bars.length, lines: s.lines.length, "\
            "walls: s.cw.data().length, y: s.candle.priceToCoordinate(7350), " \
            "range: s.chart.timeScale().getVisibleLogicalRange()} : null; }"
    a = page.evaluate(state)
    if errors:
        fail("page errors: " + " | ".join(errors[:4]))
    if not a or a["bars"] != 200 or a["lines"] < 9 or not a["walls"] or a["y"] is None:
        fail(f"chart not drawn: {a}")
    chips = page.locator("#gmChips .lc").count()
    if chips < 9:
        fail(f"level chips missing: {chips}")
    page.evaluate("t => window.dispatchEvent(new CustomEvent('live5', {detail: {time: t, open: 7342, high: 7349, low: 7338, close: 7348}}))", now + 300)
    page.wait_for_timeout(1500)
    if page.evaluate(state)["bars"] < 201 or "لحظي" not in page.inner_text("#gmLive"):
        fail("live update did not reach the gamma chart")
    opening = page.inner_text("#openCard")
    if "سيناريو الافتتاح" not in opening:
        fail("opening card wrong: " + opening)
    brain = page.inner_text("#brainCard")
    if "عقل كلاود" not in brain or "قواعدي" not in brain:
        fail("brain card wrong: " + brain)
    card = page.inner_text("#tradeCard")                       # الشمعة الحية (قاع 7338) وصلت الهدف الأول
    if "PUT" not in card or card.count("✅") != 1 or "الوقف" not in card:
        fail("trade card wrong: " + card)
    box = page.locator("#gmChart").bounding_box()
    page.locator("#gmChart").scroll_into_view_if_needed()
    page.click("#gmOut")
    page.wait_for_timeout(500)
    if page.evaluate(state)["range"]["from"] >= a["range"]["from"]:
        fail("zoom button does nothing")
    for tf in ("15m", "1h", "1d", "5m"):
        page.click(f"#gmTfs button[data-tf='{tf}']")
        page.wait_for_timeout(700)
        if page.evaluate(state)["bars"] < 200:
            fail(f"timeframe {tf} did not load")
    for button in ("gmBars", "gmBars", "gmWalls", "gmWalls", "gmAll", "gmFit", "gmFull", "gmFull"):
        page.click("#" + button)
    bars = "() => ({main: window.__dash.bars.map(b => b.time), gm: window.__gmap.bars.map(b => b.time)})"
    feed["end"] = now + 3600
    page.wait_for_timeout(3500)
    page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(5000)
    got = page.evaluate(bars)
    for name, times in got.items():
        step = 900 if name == "main" else 300       # الرئيسي يفتح على 15 دقيقة
        if not 0 <= now + 3600 - times[-1] < step or any(b - a != step for a, b in zip(times, times[1:])):
            fail(f"gap not filled on {name}: last {times[-1] - now}s, {len(times)} bars")
    target = str(round(float(page.inner_text('#px').replace(',', '')) + 2, 2))   # يُقرأ قبل فتح النافذة
    page.once("dialog", lambda d: d.accept(target))
    if page.evaluate("() => window.__dash.want") == "hl":
        page.click("#calBtn")
        page.wait_for_timeout(3000)
        if "معايرتك: +2" not in page.inner_text("#basis"):
            fail("calibration not applied: " + page.inner_text("#basis"))
    if errors:
        fail("page errors: " + " | ".join(errors[:4]))
    print("gamma chart ok", a, box)
    browser.close()
