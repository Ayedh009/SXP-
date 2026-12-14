import json, os, time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests

import clock

clock.PRIMARY = "BTC"

URL = "https://api.exchange.coinbase.com/products/BTC-USD/candles"
STATE_FILE = "state/btc_state.json"
TZ = ZoneInfo("America/Chicago")
# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
SYSTEM_TAG = "🟤 نظام تجربة البتكوين"
COST_PCT = 0.10      # تكلفة الدخول والخروج المفترضة %
MIN_RR = 1.5
MIN_BODY = 0.60
MAX_WAIT = 6         # شموع انتظار التأكيد
MAX_HOLD = 48        # أقصى مدة للصفقة (4 ساعات)
NAMES = {"A": "سحب + تحول (الأساسي)", "B": "سحب + تحول بدون شرط الجسم", "C": "اختراق قمة/قاع أمس"}


def fetch(start, end):
    rows, t = {}, int(start)
    while t < end:
        t2 = min(t + 299 * 300, int(end))
        iso = lambda x: datetime.fromtimestamp(x, timezone.utc).isoformat()
        r = requests.get(URL, params={"granularity": 300, "start": iso(t), "end": iso(t2)},
                         headers={"User-Agent": "btc-test"}, timeout=30)
        r.raise_for_status()
        for ts, low, high, op, close, _ in r.json():
            if ts + 300 <= end:  # الشموع المغلقة فقط
                rows[ts] = (ts, op, high, low, close)
        t = t2 + 300
        time.sleep(0.2)
    out = [rows[k] for k in sorted(rows)]
    if out:
        clock.note("BTC", out[-1][0])
    return out


def build_levels(c):
    days, hours = {}, {}
    for t, o, h, l, cl in c:
        d = t // 86400
        hi, lo = days.get(d, (h, l))
        days[d] = (max(hi, h), min(lo, l))
        k = t // 3600
        hi, lo = hours.get(k, (h, l))
        hours[k] = (max(hi, h), min(lo, l))
    keys = sorted(hours)
    pivots = []  # (وقت التأكد، النوع، السعر)
    for i in range(2, len(keys) - 2):
        win = [hours[keys[j]] for j in range(i - 2, i + 3)]
        known = (keys[i + 2] + 1) * 3600
        if win[2][0] == max(w[0] for w in win):
            pivots.append((known, "H", win[2][0]))
        if win[2][1] == min(w[1] for w in win):
            pivots.append((known, "L", win[2][1]))
    out = []
    for t, *_ in c:
        highs, lows = [], []
        prev = days.get(t // 86400 - 1)
        if prev:
            highs.append(prev[0])
            lows.append(prev[1])
        for kind, arr in (("H", highs), ("L", lows)):
            p = [x for x in pivots if x[1] == kind and t - 172800 <= x[0] <= t]
            if p:
                arr.append(p[-1][2])
        out.append((highs, lows, prev))
    return out


def run(c, levels, strat):
    events, trades, trade, setup = [], [], None, None
    for i in range(12, len(c)):
        t, o, h, l, cl = c[i]
        highs, lows, prev = levels[i]
        close_t, pc = t + 300, c[i - 1][4]

        if trade:
            d = trade["dir"]
            hit_stop = l <= trade["stop"] if d == 1 else h >= trade["stop"]
            hit_tp = h >= trade["target"] if d == 1 else l <= trade["target"]
            price, why = None, None
            if hit_stop:  # لو لمس الاثنين بنفس الشمعة نحسبها وقف
                price, why = trade["stop"], "ضرب الوقف"
            elif hit_tp:
                price, why = trade["target"], "وصل الهدف"
            elif i - trade["i"] >= MAX_HOLD:
                price, why = cl, "انتهى الوقت"
            if price is not None:
                pnl = (price - trade["entry"]) * d - trade["entry"] * COST_PCT / 100
                trade.update(exit=price, why=why, pnl=pnl, r=pnl / trade["risk"])
                trades.append(trade)
                events.append(("exit", close_t, trade))
                trade = None
            continue

        new = None
        if strat == "C":
            if prev:
                for d, lvl, stop in ((1, prev[0], l), (-1, prev[1], h)):
                    risk = (cl - stop) * d
                    if (cl - lvl) * d > 0 and (pc - lvl) * d <= 0 and risk > 0:
                        new = (d, stop, cl + d * MIN_RR * risk)
        else:
            if setup:
                d = setup["dir"]
                setup["ext"] = min(setup["ext"], l) if d == 1 else max(setup["ext"], h)
                body = abs(cl - o) / (h - l) if h > l else 0
                if i - setup["i"] > MAX_WAIT:
                    setup = None
                elif (cl - setup["brk"]) * d > 0 and (cl - o) * d > 0 and (strat == "B" or body >= MIN_BODY):
                    risk = (cl - setup["ext"]) * d
                    ahead = [x for x in (highs if d == 1 else lows) if (x - cl) * d > 0]
                    if risk > 0 and ahead:
                        target = min(ahead) if d == 1 else max(ahead)
                        if (target - cl) * d / risk >= MIN_RR:
                            new = (d, setup["ext"], target)
                    setup = None
            if not setup and not new:
                recent = c[i - 5:i + 1]
                for d, lvls in ((1, lows), (-1, highs)):
                    for lvl in lvls:
                        swept = (l < lvl < cl and pc > lvl) if d == 1 else (h > lvl > cl and pc < lvl)
                        if swept and not setup:
                            brk = max(x[2] for x in recent) if d == 1 else min(x[3] for x in recent)
                            setup = {"dir": d, "i": i, "level": lvl, "brk": brk, "ext": l if d == 1 else h}
                            events.append(("ready", close_t, dict(setup)))

        if new:
            d, stop, target = new
            trade = {"dir": d, "i": i, "time": close_t, "entry": cl, "stop": stop,
                     "target": target, "risk": abs(cl - stop)}
            events.append(("entry", close_t, dict(trade)))
    return events, trades


def stats(trades, since):
    x = [t for t in trades if t["time"] >= since]
    if not x:
        return "لا توجد صفقات"
    wins = sum(t["pnl"] > 0 for t in x)
    total = sum(t["pnl"] for t in x)
    r = sum(t["r"] for t in x)
    best = max(t["pnl"] for t in x)
    return (f"{len(x)} صفقة | رابحة {wins} ({wins / len(x):.0%})\n"
            f"الصافي {total:+,.0f}$ لكل 1 BTC | {r:+.1f}R\n"
            f"بدون أفضل صفقة {total - best:+,.0f}$")


def report(c, levels, since, title):
    parts = [f"📊 {title}"]
    for key, name in NAMES.items():
        parts.append(f"\n{key}) {name}\n{stats(run(c, levels, key)[1], since)}")
    parts.append("\nتجربة ورقية، مو ضمان ربح.")
    return "\n".join(parts)


def fmt(kind, t, d):
    side = "CALL 🟢" if d["dir"] == 1 else "PUT 🔴"
    if kind == "ready":
        msg = f"⏳ استعد {side}\nسحب سيولة عند {d['level']:,.0f}\nالتأكيد: إغلاق يتجاوز {d['brk']:,.0f}"
    elif kind == "entry":
        msg = (f"✅ دخول ورقي {side}\nالدخول {d['entry']:,.0f}\n"
               f"الوقف {d['stop']:,.0f}\nالهدف {d['target']:,.0f}")
    else:
        msg = f"🏁 {d['why']} ({side})\nالخروج {d['exit']:,.0f}\nالصافي {d['pnl']:+,.0f}$ ({d['r']:+.1f}R)"
    stamp = datetime.fromtimestamp(t, TZ).strftime("%m-%d %H:%M")
    late = int((time.time() - t) / 60)
    return f"₿ BTC\n{msg}\n\n🕒 إغلاق الشمعة {stamp} شيكاغو | التأخير {late} د"


def send(text):
    token = os.environ["BOT_TOKEN"]
    for chat in os.environ["CHAT_ID"].split(","):
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat.strip(), "text": clock.stamped(f"{SYSTEM_TAG}\n{text}")}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Telegram error {r.status_code}")


def save(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def main():
    now = int(time.time())
    if not os.path.exists(STATE_FILE):
        c = fetch(now - 33 * 86400, now)
        lv = build_levels(c)
        send(report(c, lv, now - 30 * 86400, "اختبار على آخر 30 يوم"))
        send(report(c, lv, now - 7 * 86400, "اختبار على آخر 7 أيام"))
        send("🚀 بدأت التجربة الحية على البتكوين لمدة أسبوع.")
        save({"start": now, "last": c[-1][0] + 300, "done": False, "day": now // 86400})
        return

    with open(STATE_FILE) as f:
        state = json.load(f)
    if state["done"]:
        return
    start = state["start"]
    end = min(now, start + 7 * 86400)
    c = fetch(start - 3 * 86400, end)
    lv = build_levels(c)
    new = [(kind, t, d) for kind, t, d in run(c, lv, "A")[0]
           if t > state["last"] and t > start and d.get("time", t) > start]
    closed = {d["time"]: d for kind, _, d in new if kind == "exit"}
    missed = set()
    for kind, t, d in new:
        if kind == "entry" and d["time"] in closed:  # خلصت الصفقة قبل ما توصلك
            x = closed[d["time"]]
            missed.add(d["time"])
            side = "CALL 🟢" if d["dir"] == 1 else "PUT 🔴"
            send(f"⏭️ BTC | صفقة فاتت - لا تدخل ({side})\n{x['why']} قبل وصول الإشارة")
        elif not (kind == "exit" and d["time"] in missed):
            send(fmt(kind, t, d))
    state["last"] = max(state["last"], c[-1][0] + 300)

    if now >= start + 7 * 86400:
        send(report(c, lv, start, "التقرير النهائي للأسبوع"))
        state["done"] = True
    elif now // 86400 != state["day"]:
        send(report(c, lv, start, "ملخص التجربة حتى الآن"))
        state["day"] = now // 86400
    save(state)


if __name__ == "__main__":
    main()
