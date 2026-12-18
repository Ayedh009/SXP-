# -*- coding: utf-8 -*-
"""موجات إليوت (1-2-3-4-5 و ABC) بقواعد صارمة. يسجل نتائجه ويرسل تنبيهات (جاهز، دخول، نتيجة) لكل المحادثات بما فيها القروب.
إيقاف التنبيهات: WAVES_ALERTS=0 . إيقاف رسائل «جاهز» فقط: WAVES_ARMED=0

القمم والقيعان: زجزاج يثبّت القمة أو القاع بعد ما السعر ينعكس 2×ATR، ولا ينظر للمستقبل.
ثلاثة إعدادات، كل واحدة تنتظر إغلاق شمعة خلف مستوى:
  W3  موجة 3: بعد 0-1-2 صحيحة. دخول بإغلاق خلف نهاية الموجة 1، هدف 1.618 من الموجة 1
  W5  موجة 5: بعد 0-1-2-3-4 صحيحة. دخول بإغلاق خلف نهاية الموجة 3، هدف 0.618 من مسافة الموجات 1-3
  C   موجة C: بعد دفعة كاملة 5 موجات ثم A و B. دخول بإغلاق خلف نهاية A عكس الدفعة، هدف 1.618 من A
الأهداف ثابتة من البداية (مساواة C مع A تعطي عائد أقل من المخاطرة غالباً)، وما نغيرها حسب النتائج.

القواعد الصارمة (أي نموذج يكسر واحدة منها يُلغى):
  • الموجة 2 ما ترجع لبداية الموجة 1
  • الموجة 3 ما تكون الأقصر بين 1 و3 و5 (في W3 و W5 نشترط 3 ≥ 1)
  • الموجة 4 ما تدخل منطقة الموجة 1
  • في ABC: B ما تتجاوز نهاية الدفعة، وترجع 38%–89% من A
الإرشادات (فيبوناتشي) ما تلغي النموذج، تنحسب في «الجودة» عشان نشوف بعد شهر هل ترفع النجاح.

الأوامر: موجات — موجات نتائج
"""
import csv
import json
import os
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import clock

ZZ_ATR = 2.0                 # انعكاس القمة أو القاع بوحدة ATR
ATR_N = 14
STOP_ATR = 0.25              # الوقف خلف نقطة الإبطال بمقدار 0.25 ATR
MIN_RR = 1.0                 # أقل عائد/مخاطرة لقبول الإعداد
MAX_WAIT = {5: 36, 15: 24, 60: 12}     # أقصى شموع بين تأكيد آخر قمة/قاع وكسر المستوى
MAX_HOLD = {5: 36, 15: 24, 60: 12}     # أقصى شموع بعد الدخول، بعدها يخرج بسعر الإغلاق
LIVE_FRAMES = (15, 60)
LABEL_FRAME = {5: "5د", 15: "ربع ساعة", 60: "ساعة"}
LABEL_EN = {5: "5m", 15: "15m", 60: "1H"}
KINDS = {"W3": "موجة 3", "W5": "موجة 5", "C": "موجة C"}
SYMBOLS = {"SPX": "%5EGSPC", "ES": "ES=F"}
STATS_DIR = os.getenv("STATS_DIR", "stats")
FIELDS = ["key", "symbol", "frame", "kind", "side", "quality", "trigger", "entry", "stop", "target",
          "exit", "reason", "bars", "R", "pts", "mirror_R", "month"]
INTERVAL = 600               # أقل فاصل بين فحصين (ثانية)
LOCK = threading.RLock()
_LAST = {"t": 0.0}
_CACHE = {}                  # الرمز -> (وقت الجلب، الشموع)


# ───────────────────────── البيانات ─────────────────────────
def resample(bars, minutes):
    """يجمع شموع الخمس دقايق. كل يوم يبدأ من أول شمعة فيه، فشمعة الساعة تبدأ 9:30 لا 9:00."""
    if minutes == 5:
        return [SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c) for c in bars]
    out, key, first = [], None, {}
    for c in bars:
        d = c.t.date()
        anchor = first.setdefault(d, c.t)
        k = (d, int((c.t - anchor).total_seconds() // 60) // minutes)
        if k != key:
            out.append(SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c))
            key = k
        else:
            b = out[-1]
            b.h, b.l, b.c = max(b.h, c.h), min(b.l, c.l), c.c
    return out


def closed_only(series, minutes, now):
    """نشيل الشمعة الأخيرة إذا ما أغلقت."""
    if series and series[-1].t + timedelta(minutes=minutes) > now:
        return series[:-1]
    return series


def atr_series(bars, n=ATR_N):
    """متوسط المدى. فجوة الافتتاح ما تدخل في الحساب حتى ما تضخم الرقم."""
    out, trs, prev = [], [], None
    for c in bars:
        if prev is None or prev.t.date() != c.t.date():
            tr = c.h - c.l
        else:
            tr = max(c.h - c.l, abs(c.h - prev.c), abs(c.l - prev.c))
        trs.append(tr)
        window = trs[-n:]
        out.append(sum(window) / len(window))
        prev = c
    return out


def zigzag(bars, atr, mult=ZZ_ATR):
    """قمم وقيعان مؤكدة بالترتيب. كل عنصر: i مكان الشمعة، p السعر، s (+1 قمة، -1 قاع)، at شمعة التأكيد."""
    piv = []
    n = len(bars)
    if n < 3:
        return piv
    hi_i = lo_i = 0
    d = 0                       # 0 لسه ما بدأنا، +1 صعود، -1 هبوط
    ext = 0                     # أعلى قمة (أو أدنى قاع) في الموجة الجارية
    for i in range(1, n):
        c = bars[i]
        thr = mult * atr[i]
        if d == 0:
            if c.h > bars[hi_i].h:
                hi_i = i
            if c.l < bars[lo_i].l:
                lo_i = i
            up = c.h - bars[lo_i].l >= thr
            down = bars[hi_i].h - c.l >= thr
            if up and down:
                up = lo_i < hi_i or (lo_i == hi_i and c.c >= c.o)
                down = not up
            if up:
                piv.append(SimpleNamespace(i=lo_i, p=bars[lo_i].l, s=-1, at=i))
                d, ext = 1, max(range(lo_i, i + 1), key=lambda j: bars[j].h)
            elif down:
                piv.append(SimpleNamespace(i=hi_i, p=bars[hi_i].h, s=1, at=i))
                d, ext = -1, min(range(hi_i, i + 1), key=lambda j: bars[j].l)
        elif d == 1:
            if c.h > bars[ext].h:
                ext = i
            elif bars[ext].h - c.l >= thr:
                piv.append(SimpleNamespace(i=ext, p=bars[ext].h, s=1, at=i))
                d, ext = -1, min(range(ext + 1, i + 1), key=lambda j: bars[j].l)
        else:
            if c.l < bars[ext].l:
                ext = i
            elif c.h - bars[ext].l >= thr:
                piv.append(SimpleNamespace(i=ext, p=bars[ext].l, s=-1, at=i))
                d, ext = 1, max(range(ext + 1, i + 1), key=lambda j: bars[j].h)
    return piv


# ───────────────────────── النماذج ─────────────────────────
def _w3(p):
    if len(p) < 3:
        return None
    p0, p1, p2 = p[-3:]
    s = 1 if p0.s < 0 else -1
    x0, x1, x2 = s * p0.p, s * p1.p, s * p2.p
    w1 = x1 - x0
    if w1 <= 0 or x2 <= x0:                         # الموجة 2 ما ترجع لبداية 1
        return None
    r2 = (x1 - x2) / w1
    q = int(0.382 <= r2 <= 0.786)
    return dict(kind="W3", side=s, level=s * x1, base=s * x2, target=s * (x2 + 1.618 * w1), last=p2, q=q, piv=p[-3:])


def _w5(p):
    if len(p) < 5:
        return None
    s = 1 if p[-5].s < 0 else -1
    x = [s * q.p for q in p[-5:]]
    w1, w3 = x[1] - x[0], x[3] - x[2]
    if w1 <= 0 or w3 < w1 or x[2] <= x[0] or x[3] <= x[1] or x[4] <= x[1]:
        return None
    r2, r4 = (x[1] - x[2]) / w1, (x[3] - x[4]) / w3
    q = int(0.382 <= r2 <= 0.786) + int(0.236 <= r4 <= 0.5) + int(w3 >= 1.618 * w1)
    return dict(kind="W5", side=s, level=s * x[3], base=s * x[4], target=s * (x[4] + 0.618 * (x[3] - x[0])), last=p[-1], q=q, piv=p[-5:])


def _c(p):
    if len(p) < 8:
        return None
    s = 1 if p[-8].s < 0 else -1
    x = [s * q.p for q in p[-8:]]                   # 0..5 الدفعة، 6 = A، 7 = B
    w1, w3, w5, a = x[1] - x[0], x[3] - x[2], x[5] - x[4], x[5] - x[6]
    if min(w1, w3, w5, a) <= 0 or w3 < min(w1, w5):
        return None
    if x[2] <= x[0] or x[3] <= x[1] or x[4] <= x[1] or x[5] <= x[3] or x[7] >= x[5]:
        return None
    rb = (x[7] - x[6]) / a
    if not 0.382 <= rb <= 0.886:
        return None
    q = int(0.5 <= rb <= 0.786) + int(a >= 0.236 * (x[5] - x[0]))
    return dict(kind="C", side=-s, level=s * x[6], base=s * x[7], target=s * (x[7] - 1.618 * a), last=p[-1], q=q, piv=p[-8:])


def candidates(p):
    return [c for c in (_w3(p), _w5(p), _c(p)) if c]


def plan(cand, atr, entry):
    """الوقف والهدف من النموذج. يرجع None إذا العائد/المخاطرة ضعيف."""
    t = cand["side"]
    stop = cand["base"] - t * STOP_ATR * atr
    risk, reward = t * (entry - stop), t * (cand["target"] - entry)
    if risk <= 0 or reward <= 0 or reward / risk < MIN_RR:
        return None
    return stop, cand["target"], reward / risk


# ───────────────────────── المحاكاة ─────────────────────────
def simulate(bars, i, t, entry, stop, target, frame, intraday):
    """يمشي من الشمعة التالية للدخول. إذا لمس الوقف والهدف بنفس الشمعة نحسبها خسارة."""
    risk = abs(entry - stop)
    for j in range(i + 1, len(bars)):
        b, prev = bars[j], bars[j - 1]
        exit_, why = None, None
        if intraday and b.t.date() != prev.t.date():
            exit_, why = prev.c, "نهاية اليوم"
        elif t * (b.o - stop) <= 0:
            exit_, why = b.o, "وقف"
        elif t * (b.o - target) >= 0:
            exit_, why = b.o, "هدف"
        else:
            worst, best = (b.l, b.h) if t > 0 else (b.h, b.l)
            if t * (worst - stop) <= 0:
                exit_, why = stop, "وقف"
            elif t * (best - target) >= 0:
                exit_, why = target, "هدف"
            elif j - i >= MAX_HOLD[frame]:
                exit_, why = b.c, "وقت"
        if exit_ is not None:
            pts = t * (exit_ - entry)
            return dict(exit=exit_, reason=why, bars=j - i, pts=pts, R=pts / risk)
    return dict(exit=None, reason="مفتوحة", bars=len(bars) - 1 - i, pts=None, R=None)


def broken(seg, t, base):
    """السعر كسر نقطة الإبطال (قاع الموجة 2 أو 4، أو قمة B) بعد تثبيتها."""
    if not seg:
        return False
    return min(b.l for b in seg) <= base if t > 0 else max(b.h for b in seg) >= base


def scan(bars, frame, intraday=False, mult=ZZ_ATR):
    """يرجع (الصفقات، الجاهزة). الجاهزة نماذج مكتملة تنتظر كسر المستوى عند آخر شمعة."""
    if len(bars) < 40:
        return [], []
    atr = atr_series(bars)
    piv = zigzag(bars, atr, mult)
    done, trades, k = set(), [], 0
    n = len(bars)
    for i in range(n):
        while k < len(piv) and piv[k].at <= i:
            k += 1
        if k < 3:
            continue
        for cand in candidates(piv[max(k - 8, 0):k]):
            key = (cand["kind"], cand["last"].i)
            if key in done or i - cand["last"].at > MAX_WAIT[frame] or i <= cand["last"].i:
                continue
            t = cand["side"]
            if t * (bars[i].c - cand["level"]) <= 0:
                continue
            done.add(key)
            if broken(bars[cand["last"].i + 1:i + 1], t, cand["base"]):
                continue                                # السعر كسر نقطة الإبطال قبل الدخول
            if intraday and i + 1 < n and bars[i + 1].t.date() != bars[i].t.date():
                continue                                # آخر شمعة في الجلسة، ما نفتح صفقة عليها
            made = plan(cand, atr[i], bars[i].c)
            if not made:
                continue
            stop, target, rr = made
            entry = bars[i].c
            res = simulate(bars, i, t, entry, stop, target, frame, intraday)
            mirror = simulate(bars, i, -t, entry, 2 * entry - stop, 2 * entry - target, frame, intraday)
            trades.append(dict(kind=cand["kind"], frame=frame, side=t, quality=cand["q"], t=bars[i].t,
                               entry=entry, stop=stop, target=target, rr=rr, mirror_R=mirror["R"], piv=cand["piv"],
                               level=cand["level"], **res))
    armed = []
    if k >= 3:
        for cand in candidates(piv[max(k - 8, 0):k]):
            key = (cand["kind"], cand["last"].i)
            if key in done or n - 1 - cand["last"].at > MAX_WAIT[frame]:
                continue
            t = cand["side"]
            if broken(bars[cand["last"].i + 1:], t, cand["base"]):
                continue
            made = plan(cand, atr[-1], cand["level"])
            if made:
                armed.append(dict(cand, stop=made[0], target=made[1], rr=made[2], frame=frame))
    return trades, armed


# ───────────────────────── الإحصاء ─────────────────────────
def summarize(rows):
    """rows: صفقات منتهية (فيها R و mirror_R و rr). يرجع إحصاء مختصر أو None."""
    rows = [r for r in rows if r.get("R") is not None]
    if not rows:
        return None
    n = len(rows)
    wins = sum(r["R"] > 0 for r in rows)
    mean = sum(r["R"] for r in rows) / n
    mirror = [r["mirror_R"] for r in rows if r.get("mirror_R") is not None]
    sd = (sum((r["R"] - mean) ** 2 for r in rows) / max(n - 1, 1)) ** 0.5
    return dict(n=n, wins=wins, win=wins / n * 100, avg=mean, sum=mean * n, se=sd / n ** 0.5,
                mirror=sum(mirror) / len(mirror) if mirror else None,
                be=100 / (1 + sum(r["rr"] for r in rows) / n))


def row_of(symbol, tr):
    month = tr["t"].strftime("%Y-%m")
    return dict(key=f"{symbol}|{tr['frame']}|{tr['kind']}|{tr['t'].isoformat()}", symbol=symbol,
                frame=tr["frame"], kind=tr["kind"], side="CALL" if tr["side"] > 0 else "PUT",
                quality=tr["quality"], trigger=tr["t"].isoformat(), entry=round(tr["entry"], 2),
                stop=round(tr["stop"], 2), target=round(tr["target"], 2), exit=round(tr["exit"], 2),
                reason=tr["reason"], bars=tr["bars"], R=round(tr["R"], 3), pts=round(tr["pts"], 2),
                mirror_R="" if tr["mirror_R"] is None else round(tr["mirror_R"], 3), month=month)


def run_all(bars5, symbol, frames, now=None, intraday=False):
    """كل الفريمات على شموع الخمس. now: نحذف الشمعة الجارية في التشغيل الحي."""
    out, armed = [], []
    for frame in frames:
        series = resample(bars5, frame)
        if now is not None:
            series = closed_only(series, frame, now)
        trades, ready = scan(series, frame, intraday)
        for it in trades + ready:
            it["series"] = series
        out += trades
        armed += ready
    return out, armed


# ───────────────────────── التسجيل الحي ─────────────────────────
def _path(name):
    return os.path.join(STATS_DIR, name)


def _log(symbol):
    return _path(f"waves_{symbol.lower()}.csv")


def _read(symbol):
    try:
        with open(_log(symbol), encoding="utf-8", newline="") as fh:
            return [r for r in csv.DictReader(fh) if r.get("key")]
    except OSError:
        return []


def _append(symbol, rows):
    os.makedirs(STATS_DIR, exist_ok=True)
    new = not os.path.exists(_log(symbol))
    with open(_log(symbol), "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def _start(symbol, now):
    """بداية التجربة الحية لهذا الرمز. الصفقات قبلها تُهمل، حتى تكون النتائج على الوقت الحقيقي فقط."""
    path = _path(f"waves_{symbol.lower()}_start.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            return datetime.fromisoformat(fh.read().strip())
    except (OSError, ValueError):
        os.makedirs(STATS_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(now.isoformat())
        return now


def fetch(api, symbol, rng="1mo", ttl=300):
    """شموع الخمس دقايق من Yahoo. ما نخرب سطر التوقيت اللي تحت الرسائل."""
    hit = _CACHE.get((symbol, rng))
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    saved = dict(clock.LAST)
    try:
        cs = api._fetch(symbol, "5m", rng)
    finally:
        clock.LAST.clear()
        clock.LAST.update(saved)
    bars = [c for c in cs if int(c.t.timestamp()) % 300 == 0]
    _CACHE[(symbol, rng)] = (time.time(), bars)
    return bars


def which(ns):
    return "ES" if getattr(ns, "night", None) else "SPX"


# ───────────────────────── الرسم ─────────────────────────
def projection(item):
    """النقاط المكتملة (فهرس، سعر، اسم) والمتوقعة للموجات الجاية (تقريبية) وتصحيح ABC بعد الموجة 5."""
    kind, piv = item["kind"], item["piv"]
    names = {"W3": "012", "W5": "01234", "C": ["0", "1", "2", "3", "4", "5", "A", "B"]}[kind]
    known = [(q.i, q.p, str(n)) for q, n in zip(piv, names)]
    s = -item["side"] if kind == "C" else item["side"]
    x = [s * q.p for q in piv]
    fut, abc = [], []
    if kind == "W3":
        x3 = x[2] + 1.618 * (x[1] - x[0])
        x4 = x3 - 0.382 * (x3 - x[2])
        x5 = x4 + (x[1] - x[0])                      # الموجة 5 تساوي الموجة 1 تقريباً
        fut = [("3", x3), ("4", x4), ("5", x5)]
        a0 = x4
    elif kind == "W5":
        x5 = x[4] + 0.618 * (x[3] - x[0])
        fut = [("5", x5)]
        a0 = x[4]
    else:
        fut = [("C", s * item["target"])]
        a0 = None
    if a0 is not None:
        a = fut[-1][1] - a0
        b = a0 + 0.5 * a
        abc = [("A", a0), ("B", b), ("C", b - a)]
    legs = [known[k][0] - known[k - 1][0] for k in range(1, len(known))]
    step = max(3, round(0.6 * sum(legs) / max(len(legs), 1)))
    idx = known[-1][0]
    out_f, out_a = [], []
    for name, price in fut:
        idx += round(step * (1.5 if name == "3" else 1))
        out_f.append((idx, s * price, name))
    for name, price in abc:
        idx += step
        out_a.append((idx, s * price, name))
    return known, out_f, out_a


def explain(item):
    """سطرين بالعربي: وين وصلنا ووين المتوقع."""
    known, fut, abc = projection(item)
    done = {"W3": "موجة 1 و2 مكتملة", "W5": "موجات 1 إلى 4 مكتملة",
            "C": "دفعة 5 موجات ثم A وB مكتملة"}[item["kind"]]
    nxt = " ثم ".join(f"{n} عند {p:,.1f}" for _, p, n in fut)
    txt = f"📐 الحين: {done}\nالمتوقع (تقريبي): {nxt}"
    if abc:
        txt += "\nبعدها تصحيح: " + " ثم ".join(f"{n} {p:,.1f}" for _, p, n in abc)
    return txt


def draw_png(item, symbol):
    """صورة الشارت: نقاط الموجات المكتملة بخط مستمر، والمتوقعة بخط متقطع، مع مستوى الكسر والوقف والهدف."""
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    bars = item["series"]
    known, fut, abc = projection(item)
    n = len(bars)
    lo = max(0, known[0][0] - 12)
    future_end = max([n - 1] + [i for i, _, _ in fut + abc])
    right = future_end - lo + 2
    fig, ax = plt.subplots(figsize=(9.5, 5.6))
    # ظل أخضر/أحمر خفيف لمنطقة الهدف والوقف
    ax.axhspan(min(item["level"], item["target"]), max(item["level"], item["target"]), color="#0a8f55", alpha=0.06)
    ax.axhspan(min(item["level"], item["stop"]), max(item["level"], item["stop"]), color="#c62828", alpha=0.06)
    for i in range(lo, n):
        c = bars[i]
        col = "#0a8f55" if c.c >= c.o else "#c62828"
        x = i - lo
        ax.vlines(x, c.l, c.h, color=col, lw=1.0, zorder=2)
        ax.add_patch(Rectangle((x - 0.32, min(c.o, c.c)), 0.64, max(abs(c.c - c.o), 1e-6),
                               facecolor=col, edgecolor=col, lw=0.6, zorder=3))
    xs = [i - lo for i, _, _ in known]
    ys = [p for _, p, _ in known]
    ax.plot(xs, ys, color="#1565c0", lw=2.2, marker="o", ms=6, zorder=6)
    prev = None
    for i, p, name in known:
        up = prev is None or p >= prev
        ax.annotate(name, (i - lo, p), xytext=(0, 10 if up else -17), textcoords="offset points",
                    ha="center", fontsize=12, fontweight="bold", color="#1565c0", zorder=7)
        prev = p
    cur = (known[-1][0] - lo, known[-1][1])
    for pts, col in ((fut, "#6a1b9a"), (abc, "#8d8d8d")):
        if not pts:
            continue
        px = [cur[0]] + [i - lo for i, _, _ in pts]
        py = [cur[1]] + [p for _, p, _ in pts]
        ax.plot(px, py, color=col, lw=1.8, ls="--", marker="o", ms=6, mfc="white", zorder=5)
        pv = cur[1]
        for i, p, name in pts:
            ax.annotate(f"{name}?  {p:,.0f}", (i - lo, p), xytext=(0, 10 if p >= pv else -17),
                        textcoords="offset points", ha="center", fontsize=10, fontweight="bold", color=col)
            pv = p
        cur = (pts[-1][0] - lo, pts[-1][1])
    for val, col, name in ((item["level"], "#e6a100", "break"), (item["stop"], "#c62828", "stop"),
                           (item["target"], "#0a8f55", "target")):
        ax.axhline(val, color=col, lw=1, ls=":", zorder=1)
        ax.text(-0.8, val, f"{name} {val:,.1f} ", color=col, fontsize=8.5, va="center", ha="right",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec=col, lw=0.6), clip_on=False)
    if "entry" in item and "t" in item:
        for i in range(lo, n):
            if bars[i].t == item["t"]:
                ax.scatter([i - lo], [item["entry"]], marker="^" if item["side"] > 0 else "v",
                           s=130, color="#000000", zorder=8)
                break
    # الوقت: نكتب التاريخ عند أول شمعة في كل يوم
    ticks, labels, last_day = [], [], None
    step = max(1, (n - lo) // 7)
    for t in range(0, n - lo, step):
        b = bars[lo + t].t
        ticks.append(t)
        labels.append(b.strftime("%m/%d\n%H:%M") if b.date() != last_day else b.strftime("%H:%M"))
        last_day = b.date()
    ax.set_xticks(ticks)
    ax.set_xticklabels(labels, fontsize=8)
    ax.axvline(n - 1 - lo + 0.5, color="#999999", lw=0.8)
    ax.text(n - 1 - lo + 0.8, ax.get_ylim()[0], "now", fontsize=8, color="#777777", va="bottom")
    ax.set_xlim(-1, right)
    y0, y1 = ax.get_ylim()
    ax.set_ylim(y0 - 0.04 * (y1 - y0), y1 + 0.08 * (y1 - y0))
    ax.set_title(f"{symbol} {LABEL_EN[item['frame']]} - Elliott {item['kind']}   solid = done, dashed = projected (approx.)",
                 fontsize=10)
    ax.grid(alpha=0.18)
    ax.yaxis.tick_right()
    fig.subplots_adjust(left=0.16)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=125, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _chats(chat=None):
    if chat:
        return [str(chat)]
    return [c.strip() for c in os.getenv("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]


def send_photo(png, caption, chat=None, reply_to=None):
    """يرسل الصورة لكل المحادثات (أو محادثة وحدة). يرجع رقم آخر رسالة."""
    import requests
    token, sent = os.getenv("TELEGRAM_TOKEN", ""), None
    extra = {}
    if reply_to:
        extra["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    for cid in _chats(chat):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                              data={"chat_id": cid, "caption": clock.stamped(caption)[:1000], **extra},
                              files={"photo": ("waves.png", png, "image/png")}, timeout=40)
            if r.ok:
                sent = r.json()["result"]["message_id"]
        except Exception as e:
            print("waves photo:", type(e).__name__, e)
    return sent


def send_charts(api, ns, chat=None):
    """أمر «موجات»: صورة لكل نموذج جاهز حالياً."""
    if not ns:
        return
    symbol = which(ns)
    bars = fetch(api, SYMBOLS[symbol])
    _, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
    for a in armed:
        try:
            send_photo(draw_png(a, symbol), _msg_armed(symbol, a) + "\n" + explain(a), chat)
        except Exception as e:
            print("waves chart:", type(e).__name__, e)


def _alerts_path():
    return _path("waves_alerts.json")


def _load_alerts():
    try:
        with open(_alerts_path(), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    for k, v in (("entry", {}), ("silent", []), ("armed", []), ("exit", [])):
        d.setdefault(k, v)
    return d


def _save_alerts(d):
    d["silent"], d["armed"], d["exit"] = d["silent"][-400:], d["armed"][-400:], d["exit"][-400:]
    if len(d["entry"]) > 400:
        d["entry"] = dict(list(d["entry"].items())[-400:])
    os.makedirs(STATS_DIR, exist_ok=True)
    with open(_alerts_path(), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False)


def _key(symbol, tr):
    return f"{symbol}|{tr['frame']}|{tr['kind']}|{tr['t'].isoformat()}"


def _side(t):
    return "🟢 كول CALL" if t > 0 else "🔴 بوت PUT"


def _msg_armed(symbol, a):
    way = "فوق" if a["side"] > 0 else "تحت"
    return (f"〰️ موجات إليوت (تجريبي) — {symbol}\n"
            f"👀 نموذج {KINDS[a['kind']]} جاهز على {LABEL_FRAME[a['frame']]}\n"
            f"ينتظر إغلاق شمعة {way} {a['level']:,.1f}\n"
            f"وقف {a['stop']:,.1f} | هدف {a['target']:,.1f} | عائد/مخاطرة {a['rr']:.1f}")


def _msg_entry(symbol, tr):
    return (f"〰️ موجات إليوت (تجريبي) — {symbol}\n"
            f"{_side(tr['side'])} — {KINDS[tr['kind']]} — {LABEL_FRAME[tr['frame']]}\n"
            f"الدخول {tr['entry']:,.1f} | الوقف {tr['stop']:,.1f} | الهدف {tr['target']:,.1f}\n"
            f"عائد/مخاطرة {tr['rr']:.1f} | جودة {tr['quality']}")


def _msg_exit(symbol, row):
    won = float(row["R"]) > 0
    return (f"〰️ موجات إليوت (تجريبي) — {symbol}\n"
            f"{'✅ ربحت' if won else '❌ خسرت'} {row['side']} {KINDS[row['kind']]}: "
            f"{row['reason']} عند {float(row['exit']):,.1f}\n"
            f"{float(row['pts']):+.1f} نقطة ({float(row['R']):+.2f}R) بعد {row['bars']} شمعة")


def _announce(send, text, item, symbol):
    """صورة الموجات مع الوصف. لو فشل الرسم يرسل النص لحاله."""
    try:
        sent = send_photo(draw_png(item, symbol), text + "\n" + explain(item))
        if sent:
            return sent
    except Exception as e:
        print("waves chart:", type(e).__name__, e)
    return send(text)


def _send_alerts(send, symbol, ns, trades, armed, fresh, start):
    """ينبّه: نموذج جاهز، ثم الدخول، ثم النتيجة. كل تنبيه مرة واحدة فقط، ورسائل قديمة ما تنرسل."""
    if send is None or os.getenv("WAVES_ALERTS", "1") == "0":
        return
    st = _load_alerts()
    first = not os.path.exists(_alerts_path())
    if os.getenv("WAVES_ARMED", "1") != "0":
        for a in armed:
            k = f"{symbol}|{a['frame']}|{a['kind']}|{a['side']}|{a['level']:.1f}"
            if k in st["armed"]:
                continue
            st["armed"].append(k)
            _announce(send, _msg_armed(symbol, a), a, symbol)
    for tr in trades:
        k = _key(symbol, tr)
        if k in st["entry"] or k in st["silent"]:
            continue
        fresh_enough = (ns.now - tr["t"]).total_seconds() <= tr["frame"] * 60 * 2 + 600
        if tr["t"] < start or first or not fresh_enough:
            st["silent"].append(k)          # قديمة أو قبل التشغيل: نسجلها بدون إرسال
            continue
        st["entry"][k] = _announce(send, _msg_entry(symbol, tr), tr, symbol) or 0
    for row in fresh:
        if row["key"] in st["exit"]:
            continue
        st["exit"].append(row["key"])
        if row["key"] in st["entry"]:       # ما نرسل نتيجة لدخول ما أرسلناه
            send(_msg_exit(symbol, row), reply_to=st["entry"][row["key"]] or None)
    _save_alerts(st)


def tick(api, ns, send=None):
    """ينادى كل دورة. يسجل الصفقات اللي انتهت، ويحدّث تقرير الشهر، ويرسل التنبيهات عبر send(text, chat=None, reply_to=None)."""
    if not ns or ns.stale or time.time() - _LAST["t"] < INTERVAL:
        return
    _LAST["t"] = time.time()
    symbol = which(ns)
    bars = fetch(api, SYMBOLS[symbol], ttl=INTERVAL - 30)
    with LOCK:
        start = _start(symbol, ns.now)
        known = {r["key"] for r in _read(symbol)}
        trades, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
        fresh = []
        for tr in trades:
            if tr["R"] is None or tr["t"] < start:
                continue
            row = row_of(symbol, tr)
            if row["key"] not in known:
                fresh.append(row)
        if fresh:
            _append(symbol, fresh)
            write_monthly()
        _send_alerts(send, symbol, ns, trades, armed, fresh, start)


def _all_rows():
    rows = []
    for symbol in SYMBOLS:
        for r in _read(symbol):
            try:
                r["R"], r["mirror_R"] = float(r["R"]), (float(r["mirror_R"]) if r["mirror_R"] != "" else None)
                r["rr"] = abs(float(r["target"]) - float(r["entry"])) / max(abs(float(r["entry"]) - float(r["stop"])), 1e-9)
            except (ValueError, KeyError):
                continue
            rows.append(r)
    return rows


def _fmt(label, s):
    if not s:
        return f"{label}: بدون صفقات"
    mir = "" if s["mirror"] is None else f" | عكسها {s['mirror']:+.2f}R"
    return (f"{label}: {s['n']} صفقة | نجاح {s['win']:.0f}% (التعادل {s['be']:.0f}%) | "
            f"المجموع {s['sum']:+.1f}R | المتوسط {s['avg']:+.2f}R{mir}")


def write_monthly():
    """stats/waves_monthly.md: نتائج كل شهر لكل نوع موجة."""
    rows = _all_rows()
    L = ["# موجات إليوت: النتائج الحية الشهرية", "",
         "تجربة بدون إشارات. R = وحدة المخاطرة (المسافة للوقف). «عكسها» = نفس الصفقة بعكس الاتجاه، لو الموجات "
         "ما فيها قيمة تطلع قريبة منها.", ""]
    if not rows:
        L.append("ما فيه صفقات منتهية للحين.")
    for month in sorted({r["month"] for r in rows}, reverse=True):
        L += [f"## {month}", "", "| الرمز | النوع | العدد | النجاح | التعادل | المجموع R | المتوسط R | عكسها R |",
              "|---|---|---|---|---|---|---|---|"]
        for symbol in SYMBOLS:
            for kind, name in KINDS.items():
                s = summarize([r for r in rows if r["month"] == month and r["symbol"] == symbol and r["kind"] == kind])
                if s:
                    mir = "-" if s["mirror"] is None else f"{s['mirror']:+.2f}"
                    L.append(f"| {symbol} | {name} | {s['n']} | {s['win']:.0f}% | {s['be']:.0f}% | "
                             f"{s['sum']:+.1f} | {s['avg']:+.2f} | {mir} |")
        L.append("")
    os.makedirs(STATS_DIR, exist_ok=True)
    with open(_path("waves_monthly.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


# ───────────────────────── الأوامر ─────────────────────────
def parse(text):
    """يرجع "show" أو "stats" أو None."""
    t = (text or "").strip(" .!؟?،").lower().split("@")[0]
    words = t.split()
    if not words or words[0] not in ("موجات", "الموجات", "امواج", "الامواج", "/waves"):
        return None
    return "stats" if " ".join(words[1:]) in ("نتائج", "النتائج") else "show"


def stats_text():
    rows = _all_rows()
    L = ["〰️ موجات إليوت: نتائج التجربة الحية (بدون إشارات)"]
    if not rows:
        return L[0] + "\nما فيه صفقات منتهية للحين. الحساب شغال بالخلفية."
    for symbol in SYMBOLS:
        mine = [r for r in rows if r["symbol"] == symbol]
        if not mine:
            continue
        L.append(f"\n{symbol}:")
        for kind, name in KINDS.items():
            s = summarize([r for r in mine if r["kind"] == kind])
            if s:
                L.append("• " + _fmt(name, s))
    L.append("\nالتفاصيل الشهرية: stats/waves_monthly.md")
    return "\n".join(L)


def answer(api, ns, cmd):
    if cmd == "stats":
        with LOCK:
            return stats_text()
    if not ns:
        return "⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة."
    symbol = which(ns)
    bars = fetch(api, SYMBOLS[symbol])
    _, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
    L = ["〰️ موجات إليوت (تجربة، بدون إشارات)"]
    for frame in LIVE_FRAMES:
        mine = [a for a in armed if a["frame"] == frame]
        if not mine:
            L.append(f"• {LABEL_FRAME[frame]}: ما فيه نموذج مكتمل ينتظر الكسر")
        for a in mine:
            way = "فوق" if a["side"] > 0 else "تحت"
            L.append(f"• {LABEL_FRAME[frame]} — {KINDS[a['kind']]}: إغلاق {way} {a['level']:,.1f} | "
                     f"وقف {a['stop']:,.1f} | هدف {a['target']:,.1f} (جودة {a['q']})")
    with LOCK:
        rows = _all_rows()
    s = summarize(rows)
    if s:
        L.append("\n" + _fmt("نتائج التجربة", s))
    return "\n".join(L)
