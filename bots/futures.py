"""تحليل شارت العقود الآجلة ES كشارت مستقل، وانحراف SMT بين SPX و ES و NQ.

المستويات كلها تنعرض بأرقام سباكس (نطرح فرق العقد).
تحليل ES يكمل آخر الدقايق المتأخرة من Hyperliquid (تقريبي).
الانحراف يعتمد على بيانات ES و NQ الحقيقية فقط (متأخرة حوالي 10 دقايق)، لأن السعر
التقريبي ممكن يطلع انحراف كاذب. وهو ملاحظة تجريبية، ما يغير أي إشارة ثانية.
"""
import csv
import logging
import os
import statistics
import time
from datetime import datetime, timedelta, time as dtime

import requests

import spx_bot as s

log = logging.getLogger(__name__)
FIVE = timedelta(minutes=5)
COMMANDS = ("فيوتشر", "الفيوتشر", "فيوتشرز", "es")
CSV_PATH = os.path.join(os.getenv("STATS_DIR", "stats"), "smt.csv")
HEADER = ["date", "candle_ny", "alert_ny", "kind", "side", "broke", "held", "price", "price_30m", "points"]
CHECK_AFTER = 30      # دقيقة: نقيس حركة سباكس بعد التنبيه
MAX_AGE = 25          # دقيقة: أقدم كسر نرسله (البيانات متأخرة 10 دقايق)


def is_command(text):
    return (text or "").strip().lower() in COMMANDS


# ───────────── السعر ─────────────
def live_candles(interval="5m", seconds=86400):
    """عقد S&P 500 في Hyperliquid: شغال 24 ساعة وبدون تأخير."""
    now = int(time.time())
    r = requests.post("https://api.hyperliquid.xyz/info", timeout=15, json={
        "type": "candleSnapshot",
        "req": {"coin": "xyz:SP500", "interval": interval, "startTime": (now - seconds) * 1000,
                "endTime": now * 1000}})
    r.raise_for_status()
    return [s.Candle(datetime.fromtimestamp(x["t"] // 1000, s.NY), float(x["o"]), float(x["h"]),
                     float(x["l"]), float(x["c"]), float(x["v"])) for x in r.json()]


def merge_live(es, live, now):
    """يكمل آخر دقايق ES المتأخرة من المصدر اللحظي. يرجع None إذا المصدر ما ينفع."""
    es = [c for c in es if int(c.t.timestamp()) % 300 == 0]     # نشيل صف السعر غير المكتمل
    if len(es) < 20 or not live or now - live[-1].t > timedelta(minutes=10):
        return None
    cut = es[-3].t              # آخر شمعتين من ES ممكن تكون ناقصة
    by_t = {c.t: c for c in live}
    both = [(by_t[c.t], c) for c in es if c.t <= cut and c.t in by_t][-12:]
    if len(both) < 6:
        return None
    off = statistics.median(a.c - b.c for a, b in both)
    # بعد تبديل عقد ES يصير الفرق 60 إلى 70 نقطة وهذا طبيعي، المهم يكون ثابت
    if abs(off) > 150 or statistics.median(abs(a.c - b.c - off) for a, b in both) > 6:
        return None
    # فوليوم المصدر اللحظي صغير، نكبره لمقياس ES
    scale = sum(b.v for _, b in both) / (sum(a.v for a, _ in both) or 1)
    tail = [s.Candle(c.t, c.o - off, c.h - off, c.l - off, c.c - off, c.v * scale)
            for c in live if c.t > cut]
    return [c for c in es if c.t <= cut] + tail


def in_rth(t):
    return dtime(9, 30) <= t.time() < dtime(16, 0)


def on_grid(cs):
    return [c for c in cs if int(c.t.timestamp()) % 300 == 0]


def basis_of(es, spx):
    cash = {c.t: c.c for c in spx}
    diff = [c.c - cash[c.t] for c in es if c.t in cash][-12:]
    return statistics.median(diff) if diff else None


# ───────────── الهيكل ─────────────
def swings(cs, k=2):
    """قمم وقيعان مؤكدة: (الأرقام، الأرقام)."""
    highs, lows = [], []
    for i in range(k, len(cs) - k):
        win = cs[i - k:i + k + 1]
        if cs[i].h >= max(c.h for c in win):
            highs.append(i)
        if cs[i].l <= min(c.l for c in win):
            lows.append(i)
    return highs, lows


def structure(cs):
    hi, lo = swings(cs)
    if len(hi) < 2 or len(lo) < 2:
        return "غير واضح ⚪"
    price, last_hi, last_lo = cs[-1].c, cs[hi[-1]].h, cs[lo[-1]].l
    if price > last_hi:
        return f"كسر هيكل لفوق {s.f(last_hi)} 🟢"
    if price < last_lo:
        return f"كسر هيكل لتحت {s.f(last_lo)} 🔴"
    up_hi, up_lo = last_hi > cs[hi[-2]].h, last_lo > cs[lo[-2]].l
    if up_hi and up_lo:
        return "قمم وقيعان صاعدة 🟢"
    if not up_hi and not up_lo:
        return "قمم وقيعان هابطة 🔴"
    return "تذبذب ⚪"


def group_15m(cs):
    out, key = [], None
    for c in cs:
        k = int(c.t.timestamp()) // 900
        if k != key:
            out.append(s.Candle(c.t, c.o, c.h, c.l, c.c, c.v))
            key = k
        else:
            b = out[-1]
            b.h, b.l, b.c, b.v = max(b.h, c.h), min(b.l, c.l), c.c, b.v + c.v
    return out


def recent_sweep(cs, n=6):
    """ذيل تعدى قمة/قاع سابق ورجع أغلق داخله، في آخر n شموع."""
    hi, lo = swings(cs)
    for i in range(len(cs) - 1, max(len(cs) - n, 0) - 1, -1):
        for j in reversed([j for j in lo if j < i - 2][-4:]):
            if cs[i].l < cs[j].l < cs[i].c and all(c.l >= cs[j].l for c in cs[j + 1:i]):
                return f"سحب سيولة تحت القاع {s.f(cs[j].l)} ورجع فوقه 🟢"
        for j in reversed([j for j in hi if j < i - 2][-4:]):
            if cs[i].h > cs[j].h > cs[i].c and all(c.h <= cs[j].h for c in cs[j + 1:i]):
                return f"سحب سيولة فوق القمة {s.f(cs[j].h)} ورجع تحتها 🔴"
    return "ما فيه سحب سيولة قريب"


def analyze(api, now=None):
    """نص تحليل ES بأرقام سباكس."""
    now = now or datetime.now(s.NY)
    spx = [c for c in api.candles("^GSPC", "MINUTE_5", 1000) if in_rth(c.t)]
    raw = on_grid(api.candles("ES=F", "MINUTE_5", 2000))
    hours = api._fetch("ES=F", "60m", "3mo")
    basis = basis_of(raw, spx)
    if len(raw) < 60 or basis is None:
        return "⏸️ ما وصلت بيانات العقود الحين، أعد المحاولة بعد دقيقة."
    try:
        merged = merge_live(raw, live_candles(), now)
    except Exception as e:
        log.warning("المصدر اللحظي: %s", type(e).__name__)
        merged = None

    def shift(c):
        return s.Candle(c.t, c.o - basis, c.h - basis, c.l - basis, c.c - basis, c.v)

    es, hours = [shift(c) for c in (merged or raw)], [shift(c) for c in hours]
    closed = [c for c in es if c.t + FIVE <= now]
    price, a = es[-1].c, s.atr(closed[-60:]) or 0.5
    start = closed[-1].t.replace(hour=18, minute=0)        # بداية جلسة العقود
    if start > closed[-1].t:
        start -= timedelta(days=1)
    session = [c for c in closed if c.t >= start] or closed[-1:]
    vol = sum(c.v for c in session)
    vwap = sum((c.h + c.l + c.c) / 3 * c.v for c in session) / vol if vol else None
    high, low = max(c.h for c in session), min(c.l for c in session)
    day = spx[-1].t.date()
    ref = [c for c in spx if c.t.date() == day]
    levels = [high, low, max(c.h for c in ref), min(c.l for c in ref)]
    for bars in (closed[-200:], group_15m(closed[-600:])):
        hi, lo = swings(bars)
        levels += [bars[i].h for i in hi[-6:]] + [bars[i].l for i in lo[-6:]]
    def apart(values):          # نشيل المستويات المتلاصقة
        out = []
        for x in values:
            if not out or abs(x - out[-1]) >= a:
                out.append(x)
        return out

    above = apart(sorted(x for x in levels if x > price + 0.5 * a))
    below = apart(sorted((x for x in levels if x < price - 0.5 * a), reverse=True))

    out = ["📈 تحليل الفيوتشر ES (بأرقام سباكس)", f"السعر: {s.f(price)}",
           "", "الهيكل",
           f"5 د: {structure(closed[-200:])}",
           f"15 د: {structure(group_15m(closed[-600:]))}",
           f"ساعة: {s.bias_text(s.htf_bias(hours))} | 4 ساعات: {s.bias_text(s.htf_bias(s.group_4h(hours)))}",
           "", f"💧 {recent_sweep(closed[-200:])}"]
    if vwap:
        out.append(f"VWAP: {s.f(vwap)} — السعر {'فوقه 🟢' if price > vwap else 'تحته 🔴'}")
    out.append(f"مدى الجلسة: {s.f(low)} – {s.f(high)}")
    zones = s.find_obs(closed[-300:], a) + s.find_fvgs(closed[-300:], a)
    for title, near in (("منطقة فوق", sorted((z for z in zones if z.lo > price), key=lambda z: z.lo)),
                        ("منطقة تحت", sorted((z for z in zones if z.hi < price), key=lambda z: -z.hi))):
        if near:
            out.append(f"{title}: {near[0].name} {s.f(near[0].lo)}–{s.f(near[0].hi)}")
    out += ["", "السيناريو"]
    if above:
        out.append(f"🟢 إغلاق 5 د فوق {s.f(above[0])} ← "
                   + (f"هدف {s.f(above[1])}" if len(above) > 1 else "قمة جديدة"))
    if below:
        out.append(f"🔴 إغلاق 5 د تحت {s.f(below[0])} ← "
                   + (f"هدف {s.f(below[1])}" if len(below) > 1 else "قاع جديد"))
    out.append("")
    out.append(f"فرق العقد عن سباكس: {basis:+.1f}")
    out.append("⚠️ آخر دقايق من Hyperliquid (تقريبي)" if merged else "⚠️ بيانات ES متأخرة حوالي 10 دقايق")
    return "\n".join(out)


def answer(api):
    try:
        return analyze(api)
    except Exception as e:
        log.warning("تحليل الفيوتشر: %s", e)
        return "⏸️ تعذر تحليل الفيوتشر الحين، أعد المحاولة بعد دقيقة."


# ───────────── انحراف SMT ─────────────
def divergence(series):
    """series: {"SPX": شموع، "ES": .., "NQ": ..} مغلقة من جلسة اليوم.

    نأخذ قمم وقيعان سباكس المؤكدة، ونقارن نفس الوقت في كل شارت. الانحراف: واحد أو أكثر
    كسر مستواه أول مرة في الشمعة قبل الأخيرة، والباقي ما كسر حتى بعد إغلاق الأخيرة.
    """
    by = {n: {c.t: c for c in cs} for n, cs in series.items()}
    times = sorted(set.intersection(*(set(v) for v in by.values())))
    if len(times) < 8:
        return []
    bars = {n: [v[t] for t in times] for n, v in by.items()}
    hi, lo = swings(bars["SPX"])
    out, brk = [], len(times) - 2
    for kind, pivots in (("low", lo), ("high", hi)):
        for p in reversed([p for p in pivots if p + 3 <= brk][-3:]):
            first, held = [], []
            for name, cs in bars.items():
                win = cs[max(p - 1, 0):p + 2]
                level = min(c.l for c in win) if kind == "low" else max(c.h for c in win)
                crossed = [i for i in range(p + 2, len(cs))
                           if (cs[i].l < level if kind == "low" else cs[i].h > level)]
                if not crossed:
                    held.append(name)
                elif crossed[0] == brk:
                    first.append(name)
            if first and held:
                out.append({"kind": kind, "side": "CALL" if kind == "low" else "PUT",
                            "broke": first, "held": held, "t": times[brk], "pivot": times[p]})
                break
    return out


def message(d, price, now):
    what = "قاع" if d["kind"] == "low" else "قمة"
    age = (now - d["t"] - FIVE).total_seconds() / 60
    return (f"🔀 انحراف SMT (تجريبي)\n"
            f"{' و '.join(d['broke'])} كسر {what} {d['pivot']:%H:%M}، و {' و '.join(d['held'])} ما أكد.\n"
            f"الاحتمال: كسر كاذب ← {d['side']}\n"
            f"{'لا تستعجل PUT' if d['side'] == 'CALL' else 'لا تستعجل CALL'}، انتظر تأكيد شمعة 5 د.\n"
            f"SPX الحين: {s.f(price)}\n"
            f"⏱ شمعة {d['t']:%H:%M} نيويورك، متأخر {age:.0f} د بسبب بيانات العقود")


def _write(rows):
    with open(CSV_PATH, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, HEADER)
        w.writeheader()
        w.writerows(rows)


def score(rows, spx, now):
    """يسجل حركة سباكس بعد 30 دقيقة من كل تنبيه. الموجب = مع اتجاه التنبيه."""
    changed = False
    for r in rows:
        if r["price_30m"]:
            continue
        at = datetime.strptime(f"{r['date']} {r['alert_ny']}", "%Y-%m-%d %H:%M").replace(tzinfo=s.NY)
        due = at + timedelta(minutes=CHECK_AFTER)
        later = [c for c in spx if c.t.date() == at.date() and due - FIVE <= c.t < due]
        if later and now >= due:
            end = later[-1].c
            move = end - float(r["price"])
            r["price_30m"], r["points"] = f"{end:.2f}", f"{move if r['side'] == 'CALL' else -move:+.2f}"
            changed = True
    return changed


def tick(api, ns, send, memo, now=None):
    """يشتغل وقت السوق من بوت النهار. memo يحفظ آخر شمعة انفحصت."""
    now = now or ns.now
    if ns.stale or not in_rth(now) or time.time() - memo.get("checked", 0) < 120:
        return
    memo["checked"] = time.time()

    def today(cs):
        return [c for c in on_grid(cs) if c.t.date() == now.date() and in_rth(c.t) and c.t + FIVE <= now]

    series = {"SPX": today(ns.closed),
              "ES": today(api.candles("ES=F", "MINUTE_5", 200)),
              "NQ": today(api.candles("NQ=F", "MINUTE_5", 200))}
    rows = s.csv_read(CSV_PATH)
    if score(rows, [c for c in ns.closed if in_rth(c.t)], now):
        _write(rows)
    for d in divergence(series):
        if now - d["t"] - FIVE > timedelta(minutes=MAX_AGE):
            continue
        key = (f"{d['t']:%Y-%m-%d}", f"{d['t']:%H:%M}", d["kind"])
        if any((r["date"], r["candle_ny"], r["kind"]) == key for r in rows):
            continue
        send(message(d, ns.price, now))
        s.csv_append(CSV_PATH, HEADER, [key[0], key[1], f"{now:%H:%M}", d["kind"], d["side"],
                                        "+".join(d["broke"]), "+".join(d["held"]), f"{ns.price:.2f}", "", ""])
