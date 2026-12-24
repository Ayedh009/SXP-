"""سيناريو الافتتاح: بطاقة قبل الجرس بـ 10 دقايق (9:20 نيويورك = 8:20 CST) لأول ربع ساعة.

  بيانات ← collect()   قرار ← decide()   تقييم على 9:30–9:45 ← evaluate()   صورة ← render()
  البوت : spx_bot يستدعي tick() ويرسل البطاقة للتلقرام ويسجلها في state/opening.json
  الاختبار: python bots/opening.py backtest [--send-test]  (يشتغل من Actions)

الاختبار التاريخي ما فيه جاما ولا أخبار (ما لها سجل قديم)، والنتائج بنقاط SPX مو سعر العقد.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, time as dtime
from types import SimpleNamespace as N
from zoneinfo import ZoneInfo

import requests

NY, UTC = ZoneInfo("America/New_York"), ZoneInfo("UTC")
STATE_FILE = "state/opening.json"          # النسخة المحفوظة بالمستودع
LOCAL_FILE = "opening.json"                 # نسخة التشغيل الحالي (خارج git)
RESULT_FILE = "stats/opening_backtest.json"
REPORT_FILE = "stats/opening_backtest.md"
STOCKS = ("NVDA", "AAPL", "MSFT", "TSLA", "AMD")
SEND_FROM, SEND_TO = dtime(9, 20), dtime(9, 30)
EXIT_AT = dtime(9, 45)
GAP_STRONG = 0.30          # الفجوة "الواضحة" = 30% من ATR اليومي
NEAR_LEVEL = 0.06          # "مباشرة عند المستوى" = 6% من ATR اليومي
WORDS = {"سيناريو الافتتاح", "سيناريو افتتاح", "/opening"}
NAMES = {"trend": "استمرار الزخم", "sweep": "سحب سيولة وارتداد", "none": "تريث: لا صفقة عند الجرس"}


def is_command(text):
    return " ".join((text or "").strip(" .!؟?").split("@")[0].split()) in WORDS


# ───────────────────────── البيانات ─────────────────────────
def fetch(symbol, interval, rng, prepost=False):
    err = None
    for host in ("query1", "query2"):
        for _ in range(2):
            try:
                r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}",
                                 params={"interval": interval, "range": rng,
                                         "includePrePost": "true" if prepost else "false"},
                                 headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
                r.raise_for_status()
                res = r.json()["chart"]["result"][0]
                q = res["indicators"]["quote"][0]
                out = []
                for i, t in enumerate(res.get("timestamp") or []):
                    o, h, l, c = (q[k][i] for k in ("open", "high", "low", "close"))
                    if None not in (o, h, l, c):
                        out.append(N(t=datetime.fromtimestamp(t, UTC).astimezone(NY), o=o, h=h, l=l, c=c,
                                     v=float(q["volume"][i] or 0)))
                return out
            except Exception as e:
                err = e
                time.sleep(2)
    raise RuntimeError(f"Yahoo {symbol}: {err}")


def load_market(rng="60d"):
    m = {"es": fetch("ES=F", "5m", rng), "spx": fetch("^GSPC", "5m", rng),
         "daily": fetch("^GSPC", "1d", "6mo"), "hourly": fetch("ES=F", "60m", "6mo"), "stocks": {}}
    try:
        m["spy"] = fetch("SPY", "5m", rng, prepost=True)    # بديل لو انقطعت شموع ES
    except RuntimeError as e:
        print(e)
    for s in STOCKS:
        try:
            m["stocks"][s] = fetch(s, "5m", rng, prepost=True)
        except RuntimeError as e:
            print(e)
    return m


def atr(cs, n=14):
    trs = [max(b.h - b.l, abs(b.h - a.c), abs(b.l - a.c)) for a, b in zip(cs, cs[1:])][-n:]
    return sum(trs) / len(trs) if trs else 0.0


def pivots(cs, k=2):
    """قمم وقيعان متأرجحة مؤكدة: (أعلى، أدنى)."""
    hi, lo = [], []
    for i in range(k, len(cs) - k):
        part = cs[i - k:i + k + 1]
        if cs[i].h == max(x.h for x in part):
            hi.append((i, cs[i].h))
        if cs[i].l == min(x.l for x in part):
            lo.append((i, cs[i].l))
    return hi, lo


def structure(cs):
    """اتجاه آخر كسر هيكل (BOS/MSS): 1 صاعد، -1 هابط، 0 غير واضح."""
    hi, lo = pivots(cs)
    last = 0
    for i, c in enumerate(cs):
        h = [p for j, p in hi if j + 2 < i]
        l = [p for j, p in lo if j + 2 < i]
        if h and c.c > h[-1]:
            last = 1
        elif l and c.c < l[-1]:
            last = -1
    return last


def zone_levels(cs, a):
    """حدود مناطق Order Block و Inversion FVG (الفجوة اللي انكسرت وانقلبت)."""
    out = []
    for i in range(2, len(cs)):
        c0, c2 = cs[i - 2], cs[i]
        later = cs[i + 1:]
        if c2.l - c0.h >= 0.2 * a and any(x.c < c0.h for x in later):       # IFVG هابطة
            out += [(c0.h, "IFVG"), (c2.l, "IFVG")]
        if c0.l - c2.h >= 0.2 * a and any(x.c > c0.l for x in later):       # IFVG صاعدة
            out += [(c2.h, "IFVG"), (c0.l, "IFVG")]
        x, y = cs[i - 1], cs[i]
        if x.c < x.o and y.c - y.o >= 1.2 * a and y.c > x.h and not any(z.c < x.l for z in later):
            out.append((x.h, "Order Block"))
        if x.c > x.o and y.o - y.c >= 1.2 * a and y.c < x.l and not any(z.c > x.h for z in later):
            out.append((x.l, "Order Block"))
    return out[-12:]


def four_hours(cs):
    out = {}
    for c in cs:
        key = (c.t.date(), c.t.hour // 4)
        if key not in out:
            out[key] = N(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c, v=c.v)
        else:
            b = out[key]
            b.h, b.l, b.c, b.v = max(b.h, c.h), min(b.l, c.l), c.c, b.v + c.v
    return [out[k] for k in sorted(out)]


def rth(c):
    return dtime(9, 30) <= c.t.time() < dtime(16, 0)


def collect(m, day, gamma=None, news=None, why=None):
    """لقطة الساعة 9:20 ليوم معين. ما تستخدم أي شمعة تقفل بعد 9:20. يرجع None لو البيانات ناقصة، ويكتب السبب في why."""
    why = [] if why is None else why
    cut = datetime.combine(day, SEND_FROM, NY)
    cash = [c for c in m["spx"] if c.t.date() < day and rth(c)]
    es = [c for c in m["es"] if c.t + timedelta(minutes=5) <= cut]
    if not cash or not es:
        why.append(f"ما وصلت شموع (SPX {len(cash)} | ES {len(es)})")
        return None
    last_day = cash[-1].t.date()
    prev = [c for c in cash if c.t.date() == last_day]
    by_t = {c.t: c.c for c in prev}
    diffs = sorted(c.c - by_t[c.t] for c in es if c.t in by_t)[-78:]
    if not diffs:
        why.append("ما تطابقت شموع ES مع SPX لحساب الفرق")
        return None
    basis = diffs[len(diffs) // 2]
    morning = sum(1 for c in es if c.t.date() == day and c.t.time() >= dtime(4, 0))
    source = "ES"
    if morning < 12 or cut - es[-1].t > timedelta(minutes=45):
        # ياهو أحياناً ما يعطي شموع ES لليل (صار 24 ديسمبر)، فنستخدم SPY محولاً لمقياس SPX
        spy = [c for c in m.get("spy", []) if c.t + timedelta(minutes=5) <= cut]
        ratios = sorted(by_t[c.t] / c.c for c in spy if c.t in by_t)
        if not ratios or cut - spy[-1].t > timedelta(minutes=45):
            why.append(f"بيانات ES ناقصة (آخر شمعة {es[-1].t:%m-%d %H:%M}) و SPY ما يغني عنها")
            return None
        k = ratios[len(ratios) // 2]
        es = [N(t=c.t, o=c.o * k + basis, h=c.h * k + basis, l=c.l * k + basis, c=c.c * k + basis, v=c.v)
              for c in spy]
        source = "SPY"

    def shift(c):
        return N(t=c.t, o=c.o - basis, h=c.h - basis, l=c.l - basis, c=c.c - basis, v=c.v)

    pre = [shift(c) for c in es if c.t.date() == day and c.t.time() >= dtime(4, 0)]
    since = datetime.combine(day - timedelta(days=1), dtime(18, 0), NY)
    if day.weekday() == 0:
        since -= timedelta(days=1)
    globex = [shift(c) for c in es if c.t >= since]
    hourly = [shift(c) for c in m["hourly"] if c.t + timedelta(hours=1) <= cut]
    daily = [c for c in m["daily"] if c.t.date() < day]
    if len(pre) < 12 or len(hourly) < 40 or len(daily) < 15:
        why.append(f"بيانات ناقصة (قبل الافتتاح {len(pre)}/12 | ساعة {len(hourly)}/40 | يومي {len(daily)}/15)")
        return None
    price = pre[-1].c
    vol = sum(c.v for c in globex)
    if vol:
        vwap = sum((c.h + c.l + c.c) / 3 * c.v for c in globex) / vol
    else:       # SPY خارج الدوام بدون أحجام: متوسط السعر
        vwap = sum((c.h + c.l + c.c) / 3 for c in globex) / len(globex) if globex else price
    h1, h4 = hourly[-160:], four_hours(hourly)[-80:]
    a1, ad = atr(h1), atr(daily)
    moves = {}
    for name, cs in m["stocks"].items():
        before = [c for c in cs if c.t.date() < day and rth(c)]
        today = [c for c in cs if c.t.date() == day and c.t + timedelta(minutes=5) <= cut]
        if before and today:
            moves[name] = round((today[-1].c / before[-1].c - 1) * 100, 2)
    return {"source": source, "day": day.isoformat(), "basis": round(basis, 2), "price": round(price, 2), "prev_close": round(prev[-1].c, 2),
            "prev_high": round(max(c.h for c in prev), 2), "prev_low": round(min(c.l for c in prev), 2),
            "pm_high": round(max(c.h for c in pre), 2), "pm_low": round(min(c.l for c in pre), 2),
            "vwap": round(vwap, 2), "atr_h1": round(a1, 2), "atr_h4": round(atr(h4), 2), "atr_d": round(ad, 2),
            "bos": structure(h1),
            "zones": [(round(p, 2), n) for p, n in zone_levels(h1, a1) + zone_levels(h4, atr(h4))],
            "stocks": moves, "gamma": gamma, "news": news or [],
            "recent": [(c.o, c.h, c.l, c.c) for c in pre[-6:]]}


# ───────────────────────── القرار ─────────────────────────
def chop(d):
    bars = d["recent"]
    width = max(b[1] for b in bars) - min(b[2] for b in bars)
    body = sum(abs(b[3] - b[0]) / max(b[1] - b[2], 0.01) for b in bars) / len(bars)
    return width < 0.12 * d["atr_d"] and body < 0.35


def levels_of(d):
    out = list(d["zones"]) + [(d["prev_high"], "قمة أمس"), (d["prev_low"], "قاع أمس"),
                              (d["pm_high"], "قمة ما قبل الافتتاح"), (d["pm_low"], "قاع ما قبل الافتتاح")]
    g = d.get("gamma") or {}
    out += [(g[k], n) for k, n in (("call_wall", "جدار الكول"), ("put_wall", "جدار البوت"),
                                   ("zg", "صفر الجاما")) if g.get(k)]
    return out


def plan(d, side, price):
    """الأهداف والإبطال: أقرب مستوى ضمن نسبة من ATR الساعة، وإلا النسبة نفسها."""
    s = 1 if side == "CALL" else -1
    a = d["atr_h1"]
    ahead = sorted((p - price) * s for p, _ in levels_of(d))
    behind = sorted((price - p) * s for p, _ in levels_of(d))
    t1 = next((x for x in ahead if 0.25 * a <= x <= 0.6 * a), 0.4 * a)
    t2 = next((x for x in ahead if t1 + 0.15 * a <= x <= 1.0 * a), t1 + 0.3 * a)
    sl = next((x for x in behind if 0.25 * a <= x <= 0.6 * a), 0.4 * a)
    return {"tp1": round(price + s * t1, 2), "tp2": round(price + s * t2, 2), "stop": round(price - s * sl, 2)}


def strike(price, side):
    k = math.floor(price / 5) * 5 + 5 if side == "CALL" else math.ceil(price / 5) * 5 - 5
    return int(k)


def decide(d):
    price, ad = d["price"], d["atr_d"]
    gap = price - d["prev_close"]
    up = sum(v > 0 for v in d["stocks"].values())
    down = sum(v < 0 for v in d["stocks"].values())
    g = d.get("gamma") or {}
    out = dict(day=d["day"], price=price, basis=d.get("basis", 0), gap=round(gap, 2), gap_pct=round(abs(gap) / ad * 100) if ad else 0,
               up=up, down=down, bos=d["bos"], vwap=d["vwap"], news=d["news"],
               gamma=("فوق Zero Gamma" if price >= g["zg"] else "تحت Zero Gamma") if g.get("zg") else "غير متاحة",
               scenario="none", side=None, why="", level=None)
    late = [n for n in d["news"] if "09:30" <= n["time"] <= "10:00"]
    if late:
        out["why"] = f"خبر عالي التأثير {late[0]['time']} نيويورك: {late[0]['title']}"
        return out
    near = NEAR_LEVEL * ad
    highs = [("قمة أمس", d["prev_high"]), ("جدار الكول", g.get("call_wall"))]
    lows = [("قاع أمس", d["prev_low"]), ("جدار البوت", g.get("put_wall"))]
    if abs(gap) < GAP_STRONG * ad:
        for side, group in (("PUT", highs), ("CALL", lows)):
            hit = next(((n, v) for n, v in group if v and abs(price - v) <= near), None)
            if hit:
                out.update(scenario="sweep", side=side, level=hit[1],
                           why=f"الافتتاح عند {hit[0]} {hit[1]:,.0f} وفجوة ضعيفة: ننتظر كسر وهمي ورجوع")
                break
    else:
        s = 1 if gap > 0 else -1
        side = "CALL" if s > 0 else "PUT"
        wall = g.get("call_wall" if s > 0 else "put_wall")
        fails = []
        if (price - d["vwap"]) * s <= 0:
            fails.append("السعر في الجهة المعاكسة من VWAP")
        if d["bos"] != s:
            fails.append("هيكل الساعة ما يدعم الفجوة")
        if (up if s > 0 else down) < 3:
            fails.append("الأسهم القيادية ما تؤكد")
        if wall and 0 <= (wall - price) * s <= near:
            fails.append("السعر ملاصق لجدار الجاما")
        if fails:
            out["why"] = "فجوة واضحة لكن " + "، ".join(fails)
        else:
            out.update(scenario="trend", side=side, why="فجوة مدعومة بالهيكل و VWAP والأسهم القيادية")
    if chop(d):
        out.update(scenario="none", side=None, why="تذبذب ضيق مليان ذيول قبل الافتتاح")
    if out["side"]:
        out.update(plan(d, out["side"], price))
        out["strike"] = strike(price, out["side"])
    elif not out["why"]:
        out["why"] = "لا شرط مكتمل: فجوة ضعيفة والسعر بعيد عن المستويات"
    return out


# ───────────────────────── التقييم ─────────────────────────
def window(es, day, basis=0.0):
    """شموع 9:30–9:45 من العقود الآجلة محولة لسعر SPX. شمعة SPX الأولى تفتح على إغلاق أمس فما تصلح."""
    return [N(t=c.t, o=c.o - basis, h=c.h - basis, l=c.l - basis, c=c.c - basis, v=c.v)
            for c in es if c.t.date() == day and dtime(9, 30) <= c.t.time() < EXIT_AT]


def evaluate(card, bars):
    """نتيجة أول ربع ساعة بنقاط SPX. نفس الشمعة لو ضربت الهدف وأقفلت خلف الوقف تنحسب وقف."""
    if len(bars) < 3:
        return None
    move = round(bars[-1].c - bars[0].o, 2)
    res = {"move": move, "traded": False, "points": 0.0, "outcome": "لا صفقة", "mistakes": []}
    side = card.get("side")
    if not side:
        if abs(move) >= 10:
            res["mistakes"].append("فاتت حركة 10 نقاط أو أكثر")
        return res
    s = 1 if side == "CALL" else -1
    entry, start = bars[0].o, 0
    if card["scenario"] == "sweep":
        lv, b = card["level"], bars[0]
        fake = (b.h > lv and b.c < lv) if s < 0 else (b.l < lv and b.c > lv)
        if not fake:
            res["outcome"] = "ما صار الكسر الوهمي"
            return res
        entry, start = b.c, 1
    tp1, tp2, stop = card["tp1"], card["tp2"], card["stop"]
    if (entry - tp1) * s >= 0:
        res["outcome"] = "فتح بعد الهدف الأول"
        res["mistakes"].append("السعر فتح متعدي الهدف")
        return res
    if (entry - stop) * s <= 0:
        res["outcome"] = "فتح خلف الإبطال"
        res["mistakes"].append("السعر فتح خلف مستوى الإبطال")
        return res
    hit1, exit_, outcome = False, None, ""
    for b in bars[start:]:
        best = b.h if s > 0 else b.l
        if (b.c - stop) * s < 0:
            exit_, outcome = b.c, "وقف بعد الهدف الأول" if hit1 else "ضرب الوقف"
            break
        hit1 = hit1 or (best - tp1) * s >= 0
        if (best - tp2) * s >= 0:
            exit_, outcome = tp2, "وصل الهدف الثاني"
            break
    if exit_ is None:
        exit_, outcome = bars[-1].c, "وصل الهدف الأول" if hit1 else "خروج 8:45 بدون هدف"
    pts = (exit_ - entry) * s
    if hit1:
        pts = 0.5 * (tp1 - entry) * s + 0.5 * pts
    used = bars[start:] or bars
    mfe = max((b.h - entry) if s > 0 else (entry - b.l) for b in used)
    mae = max((entry - b.l) if s > 0 else (b.h - entry) for b in used)
    res.update(traded=True, entry=round(entry, 2), exit=round(exit_, 2), points=round(pts, 1), outcome=outcome,
               mfe=round(mfe, 1), mae=round(mae, 1))
    wrong = move * s < 0
    if pts <= 0:
        if wrong and mfe < 3:
            res["mistakes"].append("الاتجاه غلط من أول شمعة")
        elif wrong:
            res["mistakes"].append("تحرك معنا ثم انعكس")
        elif "وقف" in outcome:
            res["mistakes"].append("الوقف ضيق: ضرب ثم رجع لاتجاهنا")
        else:
            res["mistakes"].append("الاتجاه صح لكن الدخول متأخر أو الحركة ضعيفة")
    if not hit1 and not wrong and abs(tp1 - entry) > mfe:
        res["mistakes"].append("الهدف الأول أبعد من حركة ربع ساعة")
    return res


def summary(rows):
    trades = [r for r in rows if r["result"]["traded"]]
    pts = [r["result"]["points"] for r in trades]
    mistakes = {}
    for r in rows:
        for x in r["result"]["mistakes"]:
            mistakes[x] = mistakes.get(x, 0) + 1
    group = {}
    for r in trades:
        for key in (NAMES[r["card"]["scenario"]], "كول" if r["card"]["side"] == "CALL" else "بوت"):
            g = group.setdefault(key, [0, 0, 0.0])
            g[0] += 1
            g[1] += r["result"]["points"] > 0
            g[2] = round(g[2] + r["result"]["points"], 1)
    return {"days": len(rows), "trades": len(trades), "wins": sum(p > 0 for p in pts),
            "points": round(sum(pts), 1), "avg": round(sum(pts) / len(pts), 1) if pts else 0,
            "tp1": sum("الهدف" in r["result"]["outcome"] and r["result"]["outcome"] != "خروج 8:45 بدون هدف"
                       for r in trades),
            "stops": sum(r["result"]["outcome"] == "ضرب الوقف" for r in trades),
            "right_dir": sum(r["result"]["move"] * (1 if r["card"]["side"] == "CALL" else -1) > 0 for r in trades),
            "groups": group, "mistakes": sorted(mistakes.items(), key=lambda x: -x[1])}


def backtest(m, today):
    rows = []
    for day in sorted({c.t.date() for c in m["spx"] if c.t.date() < today}):
        d = collect(m, day)
        if not d:
            continue
        card = decide(d)
        res = evaluate(card, window(m["es"], day, d["basis"]))
        if res:
            rows.append({"day": day.isoformat(), "card": card, "result": res})
    base = [(1 if r["card"]["gap"] > 0 else -1) * r["result"]["move"] for r in rows]
    return {"updated": int(time.time()), "two_weeks": summary(rows[-10:]), "month": summary(rows[-21:]),
            "all": summary(rows),
            "follow_gap": {"days": len(base), "points": round(sum(base), 1), "wins": sum(x > 0 for x in base)},
            "rows": rows[-21:]}


def report(r):
    lines = ["# اختبار سيناريو الافتتاح", "",
             "بدون جاما وأخبار (ما لها سجل قديم). القياس على ES محول لنقاط SPX (مو سعر العقد)، والوقف على إغلاق 5د.", ""]
    for key, name in (("two_weeks", "آخر أسبوعين"), ("month", "آخر شهر"), ("all", "كل البيانات")):
        s = r[key]
        lines += [f"## {name}", f"- أيام: {s['days']} | صفقات: {s['trades']} | رابحة: {s['wins']}",
                  f"- المجموع: {s['points']:+} نقطة | المتوسط: {s['avg']:+}",
                  f"- وصل هدف: {s['tp1']} | ضرب وقف: {s['stops']} | اتجاه صح: {s['right_dir']}"]
        lines += [f"- {k}: {v[0]} صفقة، {v[1]} رابحة، {v[2]:+}" for k, v in s["groups"].items()]
        lines += [f"- خطأ: {k} ({n})" for k, n in s["mistakes"]] + [""]
    f = r["follow_gap"]
    lines += [f"للمقارنة، اتباع اتجاه الفجوة كل يوم بدون شروط: {f['points']:+} نقطة، {f['wins']} من {f['days']}."]
    return "\n".join(lines) + "\n"


# ───────────────────────── البطاقة (صورة) ─────────────────────────
def card_html(c, test=False):
    side = c.get("side")
    color = "#22c997" if side == "CALL" else "#f06a6a" if side == "PUT" else "#f5b942"
    verdict = {"CALL": "صعود", "PUT": "هبوط"}.get(side, "") + (" / " if side else "") + NAMES[c["scenario"]]
    num = lambda v: f"<bdi dir='ltr'>{v:,.2f}</bdi>"

    def row(k, v):
        return f"<div class='r'><span>{k}</span><b>{v}</b></div>"

    news = "، ".join(f"{n['title']} {n['time']}" for n in c["news"][:2]) or "لا توجد أخبار عالية التأثير"
    if c.get("no_news"):
        news = "الأخبار غير متاحة"
    market = (row("السعر الحالي لـ SPX", num(c["price"])) + row("الفجوة", f"<bdi dir='ltr'>{c['gap']:+,.1f}</bdi> ({c['gap_pct']}% من ATR)")
              + row("الجاما", f"<bdi>{c['gamma']}</bdi>") + row("الأخبار", f"<small>{news}</small>")
              + row("السيناريو المرجح", f"<em>{verdict}</em>"))
    if side:
        body = (f"<section class='pick'><h2>العقد المرشح</h2><div class='big' dir='ltr'>SPX 0DTE {c['strike']} "
                f"{'Call' if side == 'CALL' else 'Put'}</div></section>"
                "<section><h2>المستويات والأهداف</h2>" + row("الهدف الأول (TP1)", num(c["tp1"]))
                + row("الهدف الثاني (TP2)", num(c["tp2"]))
                + row("الإبطال", f"<i>{'كسر' if side == 'CALL' else 'اختراق'} {num(c['stop'])} بإغلاق 3 دقايق</i>")
                + "</section><section><h2>التنفيذ</h2><p>أمر <bdi>Limit</bdi> عند منتصف السبريد في أول دقيقة • "
                "<bdi>Trailing Stop</bdi> بعد <bdi dir='ltr'>+15%</bdi> • الخروج بحد أقصى <bdi dir='ltr'>8:45 CST</bdi></p></section>")
    else:
        body = ("<section class='pick'><h2>القرار</h2><div class='big'>تريث: لا صفقة عند الجرس</div>"
                "<p>انتظر إغلاق أول شمعة 5 دقايق</p></section>")
    mark = "<div class='test'>تجربة — بيانات يوم سابق، مو إشارة</div>" if test else ""
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:860px;height:1080px;overflow:hidden;background:#0e1524;color:#eef2f8;padding:36px 48px;
font-family:'Noto Sans Arabic','Noto Naskh Arabic','DejaVu Sans',sans-serif}}
header{{text-align:center;margin-bottom:18px}} h1{{font-size:36px}} header p{{color:#9aa6bd;font-size:21px;margin-top:4px}}
.test{{background:#f5b942;color:#111;text-align:center;font-weight:700;font-size:22px;border-radius:10px;padding:6px;margin-bottom:12px}}
section{{background:#1a2335;border:2px solid #2c3850;border-radius:18px;padding:18px 26px;margin-bottom:16px}}
h2{{font-size:25px;margin-bottom:8px}} .r{{display:flex;justify-content:space-between;align-items:center;gap:16px;font-size:23px;padding:5px 0}}
.r span{{color:#9aa6bd;white-space:nowrap}} .r b{{text-align:left}} small{{font-size:19px}}
em{{font-style:normal;color:{color};border:2px solid {color};border-radius:8px;padding:2px 12px}}
i{{font-style:normal;color:#f06a6a}} .pick{{border-color:{color}}} .big{{font-size:40px;font-weight:700;text-align:center;color:{color}}}
p{{font-size:20px;line-height:1.7;text-align:center}} footer{{color:#7f8aa3;font-size:18px;text-align:center;line-height:1.7}}
</style></head><body>{mark}<header><h1>بطاقة إشارة افتتاح SPX (0DTE)</h1>
<p>تحليل ما قبل الافتتاح • أول 15 دقيقة • <bdi dir="ltr">{c['day']}</bdi></p></header>
<section><h2>بيانات السوق الحالية</h2>{market}</section>{body}
<footer>{c['why']}<br>تحت التجربة، مو توصية مالية</footer></body></html>"""


def render(card, path, test=False):
    chrome = next((p for p in ("google-chrome", "chromium", "chromium-browser") if shutil.which(p)), None)
    if not chrome:
        return False
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "card.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(card_html(card, test))
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        f"--user-data-dir={d}/profile", "--window-size=860,1080",
                        f"--screenshot={os.path.abspath(path)}", "file://" + page],
                       check=False, timeout=60, capture_output=True)
    return os.path.exists(path) and os.path.getsize(path) > 5000


def caption(c):
    head = "🧭 سيناريو الافتتاح" + (f" | {NAMES[c['scenario']]}")
    if not c.get("side"):
        return f"{head}\n{c['why']}"
    return (f"{head}\nSPX 0DTE {c['strike']} {c['side']}\nTP1 {c['tp1']:,.1f} | TP2 {c['tp2']:,.1f} | "
            f"إبطال {c['stop']:,.1f}\n{c['why']}\n⚠️ تحت التجربة")


def send(card, token, chats, test=False):
    """يرسل الصورة، ولو تعذرت يرسل النص."""
    text = ("🧪 تجربة شكل البطاقة (مو إشارة)\n" if test else "") + caption(card)
    ok = False
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "opening.png")
        drawn = render(card, path, test)
        for chat in chats:
            try:
                if drawn:
                    with open(path, "rb") as fh:
                        r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                                          data={"chat_id": chat, "caption": text},
                                          files={"photo": ("opening.png", fh, "image/png")}, timeout=40)
                if not drawn or not r.ok:
                    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                      data={"chat_id": chat, "text": text}, timeout=20)
                ok = ok or r.ok
                if not r.ok:
                    print("opening send:", r.status_code, r.text[:200], flush=True)
            except Exception as e:
                print("opening send:", type(e).__name__)
    return ok


# ───────────────────────── التشغيل الحي ─────────────────────────
def load_state():
    for path in (LOCAL_FILE, STATE_FILE):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            pass
    return {"card": None, "rows": []}


def save_state(state):
    with open(LOCAL_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def publish(state):
    """يحفظ السجل في المستودع (داخل Actions) ويحدث اللوحة."""
    import base64
    tok, repo = os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY")
    if not tok or not repo:
        return
    try:
        ref = os.getenv("GITHUB_REF_NAME") or "main"
        head = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        url = f"https://api.github.com/repos/{repo}/contents/{STATE_FILE}"
        r = requests.get(url, headers=head, params={"ref": ref}, timeout=20)
        body = {"message": "opening scenario update", "branch": ref,
                "content": base64.b64encode(json.dumps(state, ensure_ascii=False).encode("utf-8")).decode()}
        if r.ok:
            body["sha"] = r.json()["sha"]
        requests.put(url, headers=head, json=body, timeout=30).raise_for_status()
        requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/dashboard.yml/dispatches",
                      headers=head, json={"ref": ref}, timeout=20)
    except Exception as e:
        print("opening publish:", type(e).__name__, e)


def live_extras(today):
    gamma, news, no_news = None, [], False
    try:
        import gex
        c = gex.get()
        if c:
            gamma = {k: c.get(k) for k in ("call_wall", "put_wall", "zg")}
    except Exception as e:
        print("opening gamma:", type(e).__name__)
    try:
        import news_bot
        events, _ = news_bot.fetch_events()
        news = [{"time": e["t"].strftime("%H:%M"), "title": e["title"]} for e in events
                if e["t"].date() == today and e["impact"] == "High"]
    except Exception as e:
        print("opening news:", type(e).__name__)
        no_news = True
    return gamma, news, no_news


def tick(now, token, chats):
    """من spx_bot كل دورة: يرسل البطاقة 9:20، ويحسب نتيجتها بعد 9:46."""
    import sweep
    if now.weekday() >= 5 or now.date().isoformat() in sweep.HOLIDAYS:
        return
    today = now.date().isoformat()
    state = load_state()
    card = state.get("card")
    if SEND_FROM <= now.time() < SEND_TO and (not card or card["day"] != today):
        gamma, news, no_news = live_extras(now.date())
        why = []
        d = collect(load_market("5d"), now.date(), gamma, news, why)
        if not d:
            print("opening:", "; ".join(why), flush=True)
            if now.time() >= dtime(9, 25) and state.get("warned") != today:
                for chat in chats:
                    requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                  data={"chat_id": chat, "text": "⚠️ سيناريو الافتتاح ما انبنى اليوم: " + "; ".join(why)},
                                  timeout=20)
                state["warned"] = today
                save_state(state)
            return
        card = decide(d)
        card["no_news"] = no_news
        if d["source"] == "SPY":
            card["why"] += " (أسعار ما قبل الافتتاح من SPY)"
        if send(card, token, chats):
            state["card"] = card
            save_state(state)
            publish(state)
    elif (card and card["day"] == today and now.time() >= dtime(9, 50)
          and not any(r["day"] == today for r in state["rows"])):
        res = evaluate(card, window(fetch("ES=F", "5m", "1d"), now.date(), card.get("basis", 0)))
        if not res:
            return
        state["rows"] = (state["rows"] + [{"day": today, "card": card, "result": res}])[-60:]
        save_state(state)
        publish(state)
        text = (f"🧭 نتيجة سيناريو الافتتاح: {res['outcome']}"
                + (f"\nالنتيجة {res['points']:+} نقطة" if res["traded"] else "")
                + f"\nحركة أول ربع ساعة {res['move']:+} نقطة"
                + "".join(f"\n• {m}" for m in res["mistakes"]))
        for chat in chats:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=20)


def answer():
    """رد أمر «سيناريو الافتتاح»."""
    state = load_state()
    if not state.get("card"):
        return "🧭 سيناريو الافتتاح يوصلك كل يوم تداول 8:20 CST (9:20 نيويورك)."
    s = summary(state["rows"])
    return (f"{caption(state['card'])}\nتاريخه {state['card']['day']}\n\n"
            f"السجل الحي: {s['trades']} صفقة، {s['wins']} رابحة، {s['points']:+} نقطة")


def diagnose():
    """يعيد بناء بطاقة اليوم كأنها 9:20، ويرسلها معلّمة إنها متأخرة."""
    today = datetime.now(NY).date()
    gamma, news, no_news = live_extras(today)
    why = []
    d = collect(load_market("5d"), today, gamma, news, why)
    print("diag:", "; ".join(why) or "ok", flush=True)
    token = os.environ["TELEGRAM_TOKEN"]
    chats = [c.strip() for c in os.environ["TELEGRAM_CHAT_ID"].split(",") if c.strip()]
    if not d:
        return
    card = dict(decide(d), no_news=no_news)
    if d["source"] == "SPY":
        card["why"] += " (أسعار ما قبل الافتتاح من SPY)"
    card["why"] = "⏰ متأخرة، للاطلاع فقط والسوق مقفل. " + card["why"]
    print(caption(card), flush=True)
    print("sent", send(card, token, chats), flush=True)


def main(argv):
    if "diag" in argv:
        return diagnose()
    now = datetime.now(NY)
    today = now.date() + timedelta(days=1) if now.time() >= dtime(16, 0) else now.date()
    result = backtest(load_market("60d"), today)
    os.makedirs("stats", exist_ok=True)
    with open(RESULT_FILE, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False)
    with open(REPORT_FILE, "w", encoding="utf-8") as fh:
        fh.write(report(result))
    print(report(result))
    for r in result["rows"]:
        c, x = r["card"], r["result"]
        print(r["day"], c["scenario"], c["side"], c["gap"], x["outcome"], x["points"], x["move"])
    if "--send-test" in argv and result["rows"]:
        token = os.environ["TELEGRAM_TOKEN"]
        chats = [c.strip() for c in os.environ["TELEGRAM_CHAT_ID"].split(",") if c.strip()]
        shown = next((r for r in reversed(result["rows"]) if r["card"]["side"]), result["rows"][-1])
        card = dict(shown["card"], no_news=True)
        render(card, "opening_test.png", test=True)
        print("sent", send(card, token, chats, test=True))


if __name__ == "__main__":
    main(sys.argv[1:])
