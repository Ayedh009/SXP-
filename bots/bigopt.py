"""صفقات الأوبشن الكبيرة (500 عقد وأكثر) لـ SPX والشركات، من ياهو المجاني (ممكن يتأخر لين 15 دقيقة). أقرب 3 تواريخ انتهاء.

كل 15 دقيقة نقارن حجم كل عقد بالقراءة اللي قبلها. الزيادة ممكن تكون صفقة وحدة أو صفقات مجمعة.
«غالباً شراء» = آخر سعر أعلى من منتصف العرض والطلب (تقدير). السجل: stats/bigopt/<يوم>.csv
"""
import csv
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import sweep

NY = ZoneInfo("America/New_York")
EXPIRIES = 3
STOCKS = ("NVDA", "AAPL", "MSFT", "TSLA", "AMD", "AMZN", "META", "GOOGL")
OPT = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")
MIN_CONTRACTS = 500
TOP = 3                     # أكبر 3 لكل مجموعة كل ربع ساعة
EVERY = 15 * 60
FOLDER = "stats/bigopt"
CHAT_FILE = "bigopt_chat.json"          # قروب العقود (خارج git لأن المستودع عام)
REGISTER = ("/options", "هنا العقود")


def group():
    try:
        with open(CHAT_FILE, encoding="utf-8") as fh:
            return json.load(fh).get("chat")
    except (OSError, ValueError):
        return None


def register(message, owners):
    """/options داخل قروب من صاحب البوت: يحوّل رسايل العقود له. يرجع رقم القروب أو None."""
    text = " ".join((message.get("text") or "").split())
    chat = message.get("chat", {})
    if text.split("@")[0] not in REGISTER or chat.get("type") not in ("group", "supergroup"):
        return None
    if str(message.get("from", {}).get("id", "")) not in owners:
        return None
    with open(CHAT_FILE, "w", encoding="utf-8") as fh:
        json.dump({"chat": str(chat["id"])}, fh)
    return str(chat["id"])


def num(v):
    try:
        x = float(v)
        return x if x == x else 0.0          # NaN
    except (TypeError, ValueError):
        return 0.0


def chain(symbol, today=None):
    """أقرب 3 تواريخ انتهاء من ياهو."""
    import yfinance
    t = yfinance.Ticker("^SPX" if symbol == "_SPX" else symbol)
    today = (today or datetime.now(NY).date()).isoformat()
    rows = []
    for exp in [e for e in t.options if e >= today][:EXPIRIES]:
        c = t.option_chain(exp)
        for frame in (c.calls, c.puts):
            for r in frame.to_dict("records"):
                rows.append({"option": r.get("contractSymbol"), "volume": r.get("volume"),
                             "last_trade_price": r.get("lastPrice"), "bid": r.get("bid"), "ask": r.get("ask")})
    if not rows:
        raise ValueError("سلسلة فارغة")
    return rows


def volumes(rows):
    return {o["option"]: num(o.get("volume")) for o in rows if o.get("option")}


def big(symbol, rows, before):
    """العقود اللي زاد حجمها 500 أو أكثر وآخر سعرها يميل للشراء، مرتبة بالقيمة."""
    out = []
    for o in rows:
        m = OPT.match(str(o.get("option", "")))
        if not m:
            continue
        added = num(o.get("volume")) - before.get(o["option"], 0.0)
        price, bid, ask = num(o.get("last_trade_price")), num(o.get("bid")), num(o.get("ask"))
        if added < MIN_CONTRACTS or price <= 0 or ask <= 0 or price <= (bid + ask) / 2:
            continue
        out.append({"symbol": "SPX" if symbol == "_SPX" else symbol,
                    "exp": datetime.strptime(m.group(2), "%y%m%d").date().isoformat(),
                    "right": "كول" if m.group(3) == "C" else "بوت", "strike": int(m.group(4)) / 1000,
                    "added": int(added), "price": price, "value": added * price * 100})
    return sorted(out, key=lambda x: -x["value"])


def money(v):
    return f"{v / 1e6:,.1f} مليون$" if v >= 1e6 else f"{v / 1e3:,.0f} ألف$"


def message(spx, stocks, now):
    lines = [f"🐋 أوبشن كبير (500+ عقد) — {now:%H:%M} نيويورك"]
    for title, items in (("📈 SPX", spx[:TOP]), ("🏢 الشركات", stocks[:TOP])):
        if items:
            lines.append(f"\n{title}")
            lines += [f"{'🟢' if x['right'] == 'كول' else '🔴'} {x['symbol']} {x['strike']:g} {x['right']} | انتهاء {x['exp']}\n"
                      f"   {x['added']:,} عقد × {x['price']:,.2f} = {money(x['value'])}" for x in items]
    lines.append("\n⚠️ ممكن متأخر لين 15 دقيقة، وغالباً شراء (تقديري)، وقد تكون صفقات مجمعة")
    return "\n".join(lines)


def record(items, now, folder=FOLDER):
    if not items:
        return
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{now:%Y-%m-%d}.csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["time", "symbol", "exp", "right", "strike", "added", "price", "value"])
        if new:
            w.writeheader()
        for x in items:
            w.writerow({**x, "time": f"{now:%H:%M}", "value": round(x["value"])})


def market_time(now):
    """وقت وصول بيانات السوق (متأخرة ربع ساعة)."""
    return (now.weekday() < 5 and now.date().isoformat() not in sweep.HOLIDAYS
            and dtime(9, 45) <= now.time() <= dtime(16, 30))


def scan(state, now, fetch=chain):
    """قراءة وحدة. أول قراءة (أو بعد انقطاع) تأخذ الأساس فقط. يرجع (SPX، الشركات)."""
    spx, stocks = [], []
    for symbol in ("_SPX",) + STOCKS:
        try:
            rows = fetch(symbol)
        except Exception as e:
            print("bigopt:", symbol, type(e).__name__)
            continue
        last = state.get(symbol)
        state[symbol] = (now, volumes(rows))
        if last and now - last[0] <= timedelta(minutes=25) and last[0].date() == now.date():
            (spx if symbol == "_SPX" else stocks).extend(big(symbol, rows, last[1]))
    return sorted(spx, key=lambda x: -x["value"]), sorted(stocks, key=lambda x: -x["value"])


def run(send):
    state = {}
    while True:
        now = datetime.now(NY)
        if market_time(now):
            spx, stocks = scan(state, now)
            record(spx[:20] + stocks[:20], now)
            if spx or stocks:
                send(message(spx, stocks, now), group())     # القروب لو مسجل، وإلا الافتراضي
            time.sleep(EVERY)
        else:
            time.sleep(60)


def start(send):
    threading.Thread(target=run, args=(send,), daemon=True, name="bigopt").start()


if __name__ == "__main__":          # فحص: أكبر العقود من قراءة وحدة، بدون إرسال
    for symbol in ("_SPX", "NVDA"):
        rows = chain(symbol)
        busy = sorted(rows, key=lambda o: -num(o["volume"]))[:2]
        print(symbol, len(rows), busy)
        print(message(big(symbol, rows, {}), [], datetime.now(NY)))
