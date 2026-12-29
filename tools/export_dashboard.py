#!/usr/bin/env python3
"""يصدّر بيانات لوحة الويب (docs/) من نفس محرك البوت:

  docs/data/candles_<tf>.json   شموع 5m 15m 1h 4h 1d بمعيار SPX (RTH من SPX، وخارجه من ES بعد طرح الأساس)
  docs/data/levels.json         المستويات، المناطق، ترقيم الموجات والإسقاط، الاتجاه، الإشارة، التنبيهات
  docs/data/meta.json           وقت التصدير وحالة السوق

الأساس (ES − SPX) يُحسب لكل يوم من آخر 12 شمعة 5 دقائق في الجلسة، ويُطبق على شموع الليل التالية له،
فما تقفز الشموع بين النهار والليل. المستويات كلها بأسعار SPX المرجعية.
"""
import json
import os
import statistics
import sys
from bisect import bisect_right
from datetime import date, datetime, time as dtime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bots"))
NY = ZoneInfo("America/New_York")
OUT = os.getenv("DASH_OUT", os.path.join(ROOT, "docs", "data"))
FRAMES = {"5m": 5, "15m": 15, "1h": 60}
TF_RANGE = {"5m": "60d", "15m": "60d", "1h": "6mo"}
KEEP = {"5m": 4500, "15m": 4500, "1h": 3000, "4h": 1500, "1d": 520}     # أقصى عدد شموع في الملف
OPEN, CLOSE = dtime(9, 30), dtime(16, 0)
R2 = lambda x: round(float(x), 2)


# ───────────────────────── الشموع ─────────────────────────
def overlaps_rth(t, minutes):
    """هل الشمعة (بداية t، مدتها minutes) تلمس جلسة الأسهم 9:30–16:00 في يوم عمل؟"""
    if t.weekday() >= 5:
        return False
    end = t + timedelta(minutes=minutes)
    return t.time() < CLOSE and (end.time() > OPEN or end.date() > t.date())


def basis_map(spx5, es5):
    """date -> متوسط (ES − SPX) لآخر 12 شمعة مشتركة في جلسة ذلك اليوم."""
    spx = {c.t: c.c for c in spx5 if OPEN <= c.t.time() < CLOSE}
    by_day = {}
    for c in es5:
        if c.t in spx:
            by_day.setdefault(c.t.date(), []).append(c.c - spx[c.t])
    return {d: statistics.median(v[-12:]) for d, v in by_day.items() if len(v) >= 3}


def combine(spx, es, minutes, basis):
    """شموع SPX في الجلسة + شموع ES خارجها (بعد طرح أساس آخر جلسة سبقتها)."""
    days = sorted(basis)
    out = {c.t: SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c, v=c.v) for c in spx}
    for c in es:
        if c.t in out or overlaps_rth(c.t, minutes) or not days:
            continue
        dmax = c.t.date() if c.t.time() >= CLOSE else c.t.date() - timedelta(days=1)
        k = bisect_right(days, dmax) - 1
        if k < 0:
            continue
        b = basis[days[k]]
        out[c.t] = SimpleNamespace(t=c.t, o=c.o - b, h=c.h - b, l=c.l - b, c=c.c - b, v=0)
    return [out[t] for t in sorted(out)]


_BOUNDS = [(2, 0), (6, 0), (9, 30), (13, 30), (16, 0), (18, 0), (22, 0)]


def agg_4h(bars):
    """شموع 4 ساعات: 18-22 و22-02 و02-06 و06-9:30 ثم 9:30-13:30 و13:30-16:00."""
    out, key = [], None
    for c in bars:
        cands = []
        for off in (0, -1):
            d = c.t.date() + timedelta(days=off)
            cands += [datetime(d.year, d.month, d.day, h, m, tzinfo=NY) for h, m in _BOUNDS]
        start = max(x for x in cands if x <= c.t)
        if start != key:
            out.append(SimpleNamespace(t=start, o=c.o, h=c.h, l=c.l, c=c.c, v=c.v))
            key = start
        else:
            b = out[-1]
            b.h, b.l, b.c, b.v = max(b.h, c.h), min(b.l, c.l), c.c, b.v + c.v
    return out


def rows(bars, tf):
    return [[int(b.t.timestamp()), R2(b.o), R2(b.h), R2(b.l), R2(b.c), int(b.v or 0)] for b in bars[-KEEP[tf]:]]


# ───────────────────────── المستويات ─────────────────────────
def ema(vals, n):
    k, e = 2 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def trend_of(daily):
    """الاتجاه العام من اليومي: EMA20 مقابل EMA50 وموقع السعر منهما."""
    cl = [b.c for b in daily]
    if len(cl) < 55:
        return dict(label="غير محدد", detail="بيانات يومية قليلة", dir=0)
    e20, e50, px = ema(cl[-120:], 20), ema(cl[-120:], 50), cl[-1]
    if e20 > e50:
        up = px >= e20
        return dict(label="صاعد" if up else "صاعد (تصحيحي)", dir=1,
                    detail=f"EMA20 {e20:,.0f} فوق EMA50 {e50:,.0f}، والسعر {'فوق' if up else 'تحت'} EMA20")
    if e20 < e50:
        dn = px <= e20
        return dict(label="هابط" if dn else "هابط (ارتدادي)", dir=-1,
                    detail=f"EMA20 {e20:,.0f} تحت EMA50 {e50:,.0f}، والسعر {'تحت' if dn else 'فوق'} EMA20")
    return dict(label="متذبذب", detail="EMA20 و EMA50 متقاربان", dir=0)


def ref_date(now):
    """تاريخ «اليوم» للمستويات: في السبت والأحد هو الإثنين القادم، فأمس = الجمعة والأسبوع الماضي = الأسبوع المنتهي للتو."""
    d = now.date()
    return d + timedelta(days=7 - d.weekday()) if d.weekday() >= 5 else d


def key_levels(daily, now=None):
    """أعلى/أدنى أمس والأسبوع الماضي وأعلى/أدنى الشهر الماضي."""
    out = []
    if len(daily) < 3:
        return out
    ref = ref_date(now) if now is not None else daily[-1].t.date()
    done = [b for b in daily if b.t.date() < ref] or daily[:-1]
    y = done[-1]
    out += [("PDH", "أعلى أمس", y.h), ("PDL", "أدنى أمس", y.l)]
    mon = ref - timedelta(days=ref.weekday())
    pw = [b for b in daily if mon - timedelta(days=7) <= b.t.date() < mon]
    if pw:
        out += [("PWH", "أعلى الأسبوع الماضي", max(b.h for b in pw)), ("PWL", "أدنى الأسبوع الماضي", min(b.l for b in pw))]
    first = ref.replace(day=1)
    pm_end = first - timedelta(days=1)
    pm = [b for b in daily if b.t.date().year == pm_end.year and b.t.date().month == pm_end.month]
    if pm:
        out += [("PMH", "أعلى الشهر الماضي", max(b.h for b in pm)), ("PML", "أدنى الشهر الماضي", min(b.l for b in pm))]
    return [dict(id=i, label=l, price=R2(p)) for i, l, p in out]


def ladder(a, med):
    """سلم الأهداف من النموذج الجاهز a: [(اسم، سعر، وصف)] باتجاه الصفقة. med = هدف وسيط التاريخ لموجة 3."""
    t, kind = a["side"], a["kind"]
    x = [t * q.p for q in a["piv"]]
    if kind == "W3":
        base, w1 = x[2], x[1] - x[0]
        steps = [("TP1", base + 1.0 * w1, "1.0× الموجة 1"),
                 ("TP2", t * med if med is not None else base + 1.272 * w1,
                  "وسيط التاريخ" if med is not None else "1.272×"),
                 ("TP3", base + 1.618 * w1, "1.618×"), ("TP4", base + 2.618 * w1, "2.618×")]
    elif kind == "W5":
        base, w1 = x[4], x[1] - x[0]
        steps = [("TP1", base + 0.618 * w1, "0.618× الموجة 1"), ("TP2", base + 1.0 * w1, "تساوي الموجة 1"),
                 ("TP3", base + 1.618 * w1, "امتداد 1.618×"), ("TP4", base + 2.618 * w1, "امتداد 2.618×")]
    else:
        steps = [("TP2", t * a["target"], "هدف موجة C")]
    cur = t * a["level"]
    ahead = sorted((p, d) for _, p, d in steps if p > cur)           # الأقرب أولاً، فالأرقام TP1..TP4 تصاعدية دائماً
    return [(f"TP{k + 1}", t * p, d) for k, (p, d) in enumerate(ahead)]


def wave_pack(a, symbol, now, waves, waves_plan):
    """نموذج جاهز واحد بصيغة JSON: نقاط معدودة، إسقاط، مستويات."""
    series, frame = a["series"], a["frame"]
    names = {"W3": "012", "W5": "01234", "C": ["0", "1", "2", "3", "4", "5", "A", "B"]}[a["kind"]]
    pts = []
    for q, nm in zip(a["piv"], names):
        i = min(max(q.i, 0), len(series) - 1)
        pts.append(dict(t=int(series[i].t.timestamp()), p=R2(q.p), n=str(nm), hi=q.s > 0))
    proj = []
    try:
        _, pp = waves_plan.enrich(a, symbol, now)
        for p in pp:
            proj.append(dict(t=int(p["t"].replace(tzinfo=NY).timestamp() if p["t"].tzinfo is None else p["t"].timestamp()),
                             p=R2(p["price"]), n=p["name"], lo=R2(p["plo"]), hi=R2(p["phi"])))
    except Exception as e:                                  # الإسقاط زيادة، ما نوقف التصدير عليه
        print("project:", type(e).__name__, e)
    med = waves.median_target(a)
    return dict(frame=waves.LABEL_EN.get(frame, str(frame)), kind=a["kind"], side=a["side"], quality=a.get("q", 0),
                level=R2(a["level"]), base=R2(a["base"]), stop=R2(a["stop"]), target=R2(a["target"]),
                median=R2(med) if med is not None else None, rr=R2(a["rr"]),
                pts=pts, proj=proj, htf=a.get("htf_text"), internal=a.get("internal"),
                ladder=[dict(id=n, price=R2(p), note=d) for n, p, d in ladder(a, med)])


def build_levels(api, bars5, daily, hourly, now, alerts, extra=(), comb5=None):
    """يجمع كل ما يرسمه الموقع فوق الشارت. bars5 بمعيار SPX بصيغة waves (t,o,h,l,c)."""
    import waves
    import waves_plan
    wb = waves.bars_for(api, "ES")                        # نفس شموع البوت بالضبط، فالأرقام تطابق تنبيهات تلجرام
    bars5 = wb or bars5
    price = bars5[-1].c if bars5 else daily[-1].c
    _, armed = waves.run_all(bars5, "ES", waves.LIVE_FRAMES, now, intraday=False)
    armed.sort(key=lambda a: (-a["frame"], -a.get("q", 0)))
    packs = [wave_pack(a, "ES", now, waves, waves_plan) for a in armed[:3]]
    main = packs[0] if packs else None

    zones = []
    for src, bars in [("يومي", daily), ("ساعة", hourly)] + list(extra):
        if len(bars) < 30:
            continue
        for z in waves_plan.order_blocks(bars, price):
            d = datetime.fromisoformat(z["date"]).replace(tzinfo=NY)
            zones.append(dict(kind=z["kind"], lo=R2(z["lo"]), hi=R2(z["hi"]), t0=int(d.timestamp()),
                              label=("منطقة طلب / دعم" if z["kind"] == "demand" else "منطقة عرض / مقاومة") + f" ({src})"))

    lv = []
    if main:
        lv.append(dict(id="STOP", role="stop", label="STOP : وقف الخسارة", price=main["stop"]))
        lv.append(dict(id="TRAIL", role="trail", label="TRAIL : مستوى الدعم الحرج" if main["side"] > 0
                       else "TRAIL : مستوى المقاومة الحرج", price=main["base"]))
        lv.append(dict(id="TRIGGER", role="trigger", label="TRIGGER : إغلاق " + ("فوق" if main["side"] > 0 else "تحت"),
                       price=main["level"]))
        for s in main["ladder"]:
            lv.append(dict(id=s["id"], role="tp", label=f"{s['id']} : {s['note']}", price=s["price"]))
    trend = trend_of(daily)
    if main:
        way = "فوق" if main["side"] > 0 else "تحت"
        kinds = {"W3": "موجة 3", "W5": "موجة 5", "C": "موجة C"}
        signal = dict(kind="armed", side=main["side"], text=f"{kinds[main['kind']]} جاهزة ({main['frame']}): انتظار إغلاق {way} {main['level']:,.1f}")
    else:
        signal = dict(kind="none", side=0, text="لا يوجد نموذج جاهز الآن")
    view = bot_view(comb5 or bars5, hourly, daily, now)
    zones += view["zones"]
    return dict(price=R2(price), trend=trend, signal=signal, levels=lv, keys=key_levels(daily, now), sr=view["sr"], scen=view.get("scen"), zones=zones,
                waves=packs, alerts=alerts, note="المستويات بأسعار SPX المرجعية؛ ES يُحوَّل بطرح الأساس.")


HERO_CTX = {}
USE_CHAIN = False          # سلسلة الأوبشن (CBOE) محجوبة من GitHub وCloudflare؛ تتفعل لما نضيف مصدراً


def hero_view(api, now):
    """نفس نص أمر «هيرو» في تلجرام بالضبط (bots/hero.py)."""
    try:
        import hero
        ns = HERO_CTX.get("ns")
        if ns is None:
            return None
        vix = [c.c for c in api._fetch("%5EVIX", "1d", "1mo") if c.t.date() < now.date()]
        return dict(text=hero.answer(hero.history(api), ns, vix[-1] if vix else None, now), t=int(now.timestamp()))
    except Exception as e:
        print("hero skipped:", type(e).__name__, e)
        return None


def bot_view(comb5, comb1h, daily, now):
    """دعوم ومقاومات البوت الرئيسية + منطقتا Call/Put (نفس حساب أمر «زون» في تلجرام)."""
    import spx_bot as s
    import zones
    closed = [b for b in comb5 if b.t + timedelta(minutes=5) <= now]
    if len(closed) < 80 or len(comb1h) < 30:
        return dict(sr=[], zones=[])
    last = closed[-1]
    in_rth = last.t.weekday() < 5 and OPEN <= last.t.time() < CLOSE
    day = last.t.date() if (in_rth or last.t.time() >= CLOSE) else last.t.date() - timedelta(days=1)
    start = datetime.combine(day, OPEN if in_rth else CLOSE, NY)
    today = [b for b in closed if b.t >= start]
    if len(today) < 12:
        today = closed[-78:]
    ns = SimpleNamespace(price=last.c, closed=closed)
    ns.atr5 = s.atr(closed[-60:]) or 0.5
    ns.atr1h = s.atr(comb1h[-30:]) or ns.atr5 * 3
    ctrl, ns.vwap = s.control_series(today)
    ns.control, ns.bias1h = ctrl[-1], s.htf_bias(comb1h)
    sr = [dict(id="CTRL", label="خط الكنترول", price=R2(ns.control)), dict(id="VWAP", label="VWAP", price=R2(ns.vwap))]
    done = [b for b in daily if b.t.date() < ref_date(now)] or daily
    if done:
        H, L, C = done[-1].h, done[-1].l, done[-1].c
        pp = (H + L + C) / 3
        sr += [dict(id="PP", label="نقطة المحور", price=R2(pp)), dict(id="R1", label="مقاومة R1", price=R2(2 * pp - L)),
               dict(id="S1", label="دعم S1", price=R2(2 * pp - H))]
    for k in key_levels(daily, now):
        sr.append(dict(id=k["id"], label=k["label"], price=k["price"]))
    zs = []
    r = zones.read(closed, ns.atr1h, ns.price, zones.side_of(ns))
    if r:
        tol, t0 = max(zones.TOL_ATR, 0.4) * ns.atr1h, int(last.t.timestamp()) - zones.WAVE_HOURS * 3600
        if r.call is not None:
            zs.append(dict(kind="demand", lo=R2(r.call - tol), hi=R2(r.call + tol), t0=t0, bot=True, label=f"Call zone {r.call:,.1f}"))
        if r.put is not None:
            zs.append(dict(kind="supply", lo=R2(r.put - tol), hi=R2(r.put + tol), t0=t0, bot=True, label=f"Put zone {r.put:,.1f}"))
        if r.cisd is not None:
            sr.append(dict(id="CISD", label="CISD", price=R2(r.cisd)))
        if r.line is not None:
            sr.append(dict(id="TL", label="خط الاتجاه", price=R2(r.line)))
    scen = None
    HERO_CTX["ns"] = ns
    try:
        scen = build_scen(ns, day, today, done, zs, comb1h, closed, last, sr)
    except Exception as e:                       # القائمة العلوية اختيارية، ما نوقف التصدير بسببها
        print("scen:", type(e).__name__, e)
    return dict(sr=sr, zones=zs, side=r.side if r else None, scen=scen)


def _chan(cs, minutes, label):
    """قناة الموجة (خط الأساس والخط الموازي) كنقطتين لكل خط، ممتدة قدام الشمعة الأخيرة."""
    import channel
    w = channel.wave(cs, minutes)
    if not w or not w.base:
        return None
    n, step = len(w.cs), minutes * 60
    t_last = int(w.cs[-1].t.timestamp())
    t1 = int(w.cs[w.cs.index(next(c for c in w.cs if c.t == w.anchor))].t.timestamp())
    ext = 12
    lines = []
    for name, ln in (("base", w.base), ("other", w.other)):
        i0 = ln[0]
        lines.append(dict(id=name, t1=t1, p1=R2(ln[1]), t2=t_last + ext * step, p2=R2(channel.at(ln, n - 1 + ext))))
    return dict(minutes=minutes, label=label, dir=w.dir, broken=bool(w.broken), lines=lines, w=w)


def build_scen(ns, day, today, done, zs, comb1h, closed, last, sr):
    """نفس منطق أوامر تلجرام كول/بوت/تحليل/قناة، مجهّزة للرسم على الشارت."""
    import ask
    import channel
    ns.day, ns.stale, ns.night = day, False, None
    ns.day_high, ns.day_low = max(b.h for b in today), min(b.l for b in today)
    ns.mid = (ns.day_high + ns.day_low) / 2
    if done:
        y = done[-1]
        ns.prev_high, ns.prev_low, ns.prev_close = y.h, y.l, y.c
        ns.pivot = (y.h + y.l + y.c) / 3
        ns.r1, ns.s1 = 2 * ns.pivot - y.l, 2 * ns.pivot - y.h
    else:
        ns.prev_high = ns.prev_low = ns.prev_close = ns.pivot = ns.r1 = ns.s1 = None
    ns.zones = [SimpleNamespace(name=z["label"].split(" ")[0] + " zone", lo=z["lo"], hi=z["hi"]) for z in zs]
    ups, downs = ask.levels(ns)
    plans = {}
    for side in ("CALL", "PUT"):
        ask.LOCKS.pop(side, None)
        txt = ask.plan(ns, side, ups, downs)
        p = ask.LOCKS[side]
        plans[side.lower()] = dict(name=p["name"], level=R2(p["level"]), t1=R2(p["t1"]), t2=R2(p["t2"]), stop=R2(p["stop"]),
                                   text=txt)
    v = ask.votes(ns)
    chans = [c for c in (_chan(closed, 5, "5د"), _chan(comb1h, 60, "ساعة")) if c]
    wmap = {c["minutes"]: c["w"] for c in chans}
    ctext = channel.scenario(wmap, 5) if wmap else ""
    for c in chans:
        c.pop("w")
    way = ask.trend(ns)
    return dict(
        price=R2(ns.price), trend={"UP": "صاعد", "DOWN": "هابط", None: "مختلط"}[way],
        votes=[dict(name=n, v=x) for n, x in v], plans=plans, channel=dict(frames=chans, text=ctext),
        ups=[dict(name=n, price=R2(x)) for n, x in ups], downs=[dict(name=n, price=R2(x)) for n, x in downs],
        brief=dict(vwap=R2(ns.vwap), atr5=R2(ns.atr5), day_high=R2(ns.day_high), day_low=R2(ns.day_low),
                   prev_high=R2(ns.prev_high) if ns.prev_high else None, prev_low=R2(ns.prev_low) if ns.prev_low else None,
                   prev_close=R2(ns.prev_close) if ns.prev_close else None))


def read_alerts():
    try:
        with open(os.path.join(ROOT, "stats", "waves_alerts.json"), encoding="utf-8") as fh:
            log = json.load(fh).get("log", [])
    except (OSError, ValueError):
        return []
    return list(reversed(log[-12:]))


# ───────────────────────── الصفحة الرئيسية ─────────────────────────
def market_card(name, daily, five):
    """بطاقة السوق: السعر، اتجاه اليومي، اللحظي (5د مقابل EMA20)، وزخم آخر 30 دقيقة."""
    cl = [b.c for b in five]
    moves = [b.h - b.l for b in five[-30:]]
    avg = sum(moves) / len(moves)
    diff = cl[-1] - ema(cl[-100:], 20)
    now_dir = 1 if diff > 0.3 * avg else -1 if diff < -0.3 * avg else 0
    push = cl[-1] - cl[-7]
    mom = 1 if push > 1.5 * avg else -1 if push < -1.5 * avg else 0
    t = trend_of(daily)
    return dict(name=name, price=R2(cl[-1]), at=int(five[-1].t.timestamp()),
                trend=dict(text=t["label"], dir=t["dir"]),
                now=dict(text=("متذبذب", "صاعد", "هابط")[now_dir], dir=now_dir),
                momentum=dict(text=("هادئ", "مع الكول", "مع البوت")[mom], dir=mom))


def next_news(now):
    try:
        import news_bot
        events, _ = news_bot.fetch_events(attempts=2)
        ahead = [e for e in events if e["t"] >= now]
        high = [e for e in ahead if e["impact"] == "High"]
        return [dict(t=int(e["t"].timestamp()), title=news_bot.ar(e["title"]), high=e["impact"] == "High")
                for e in (high[:1] + [e for e in ahead if e not in high[:1]][:2])]
    except Exception as e:
        print("news skipped:", type(e).__name__, e)
        return last_news(now)


def last_news(now):
    """المصدر يرفض أحياناً (429)، فنرجع لآخر أخبار منشورة في اللوحة."""
    try:
        import miniapp
        import requests
        url = miniapp.URL.rsplit("/", 1)[0] + "/data/home.json"
        old = requests.get(url, timeout=15).json()["news"]
        return [n for n in old if n["t"] >= now.timestamp()] or None
    except Exception:
        return None


def premarket_rows(limit=10):
    import spx_bot as s
    path = os.path.join(ROOT, "stats", "premarket.csv")
    rows = s.csv_read(path)
    return dict(total=len(rows), quick=sum(r["quick_hit"] == "1" for r in rows),
                full=sum(r["result"] == "target" for r in rows), rows=rows[-limit:][::-1])


def build_home(api, spx_daily, spx5, now):
    cards = []
    try:
        cards.append(market_card("SPX500", spx_daily, spx5))
    except Exception as e:
        print("card SPX500:", type(e).__name__, e)
    for name, symbol in (("QQQ", "QQQ"), ("NAS100", "%5ENDX")):
        try:
            cards.append(market_card(name, to_ns(api._fetch(symbol, "1d", "1y")),
                                     to_ns(api._fetch(symbol, "5m", "5d"))))
        except Exception as e:                       # بطاقة ناقصة ما توقف التصدير
            print(f"card {name}:", type(e).__name__, e)
    return dict(generated=int(now.timestamp()), markets=cards, news=next_news(now), premarket=premarket_rows())


# ───────────────────────── التشغيل ─────────────────────────
def to_ns(cs):
    return [SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c, v=c.v) for c in cs]


def _chain_via_worker():
    """CBOE يرفض خوادم GitHub، فنمرّ عبر Cloudflare Worker الخاص بالمستخدم (PROXY_URL في docs/config.js)."""
    import re
    import requests
    cfg = open(os.path.join(ROOT, "docs", "config.js"), encoding="utf-8").read()
    m = re.search(r'PROXY_URL\s*:\s*"([^"]+)"', cfg)
    if not m:
        raise RuntimeError("لا يوجد PROXY_URL")
    r = requests.get(m.group(1).rstrip("/") + "/?cboe=1", timeout=40)
    r.raise_for_status()
    j = r.json()
    rows = (j.get("data") or {}).get("options") or []
    if not rows:
        raise RuntimeError("الوسيط لم يرجع سلسلة أوبشن (حدّث كود الـ Worker)")
    return j.get("timestamp"), rows


def ladder_view(comb, price, now):
    """سلم السيولة + ADX/RSI + اتجاه الأطر. أي فشل يرجع None بدل ما يوقف التصدير."""
    res = {}
    try:
        if not USE_CHAIN:
            raise RuntimeError("سلسلة الأوبشن معطلة")
        import ladder
        import gex
        try:
            _, stamp, rows = gex.fetch_chain()
        except Exception:
            stamp, rows = _chain_via_worker()
        res = ladder.build(rows, price, now, gex) or {}
        res["stamp"] = str(stamp)
    except Exception as e:
        if USE_CHAIN:
            print("ladder skipped:", type(e).__name__, e)
    try:
        import ladder
        b = comb.get("5m") or []
        res["rsi"] = ladder.rsi([x.c for x in b])
        res["adx"] = ladder.adx([x.h for x in b], [x.l for x in b], [x.c for x in b])
        fr = {"M5": [x.c for x in b], "M15": [x.c for x in comb.get("15m") or []],
              "H1": [x.c for x in comb.get("1h") or []]}
        fr["M30"] = [x.c for x in (comb.get("15m") or [])][1::2] if comb.get("15m") else []
        res["chips"] = ladder.chips(fr)
    except Exception as e:
        print("indicators skipped:", type(e).__name__, e)
    return res or None


def export(api, out=OUT, now=None):
    now = now or datetime.now(NY)
    os.makedirs(out, exist_ok=True)
    spx, es = {}, {}
    for tf, mins in FRAMES.items():
        spx[tf] = api._fetch("%5EGSPC", {"5m": "5m", "15m": "15m", "1h": "60m"}[tf], TF_RANGE[tf])
        es[tf] = api._fetch("ES=F", {"5m": "5m", "15m": "15m", "1h": "60m"}[tf], TF_RANGE[tf])
    basis = basis_map(spx["5m"], es["5m"])
    files, comb = {}, {}
    for tf, mins in FRAMES.items():
        comb[tf] = combine(spx[tf], es[tf], mins, basis)
        files[tf] = rows(comb[tf], tf)
    files["4h"] = rows(agg_4h(comb["1h"]), "4h")
    daily_raw = api._fetch("%5EGSPC", "1d", "2y")
    daily = to_ns(daily_raw)
    files["1d"] = [[int(b.t.timestamp()), R2(b.o), R2(b.h), R2(b.l), R2(b.c), int(b.v or 0)] for b in daily[-KEEP["1d"]:]]
    for tf, data in files.items():
        with open(os.path.join(out, f"candles_{tf}.json"), "w", encoding="utf-8") as fh:
            json.dump(dict(tf=tf, bars=data), fh, separators=(",", ":"))

    done_daily = daily[:-1] if daily and daily[-1].t.date() == now.date() and now.time() < CLOSE and now.weekday() < 5 else daily
    bars5 = [b for b in comb["5m"] if int(b.t.timestamp()) % 300 == 0]
    levels = build_levels(api, bars5, done_daily, comb["1h"], now, read_alerts(),
                          extra=[("4 ساعات", agg_4h(comb["1h"])), ("15 دقيقة", comb["15m"])], comb5=comb["5m"])
    levels["ladder"] = ladder_view(comb, levels["price"], now)
    levels["hero"] = hero_view(api, now)
    with open(os.path.join(out, "levels.json"), "w", encoding="utf-8") as fh:
        json.dump(levels, fh, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out, "home.json"), "w", encoding="utf-8") as fh:
        json.dump(build_home(api, done_daily, comb["5m"], now), fh, ensure_ascii=False, separators=(",", ":"))
    last = comb["5m"][-1] if comb["5m"] else None
    meta = dict(generated=int(now.timestamp()), generated_ny=now.isoformat(),
                last_bar=int(last.t.timestamp()) if last else None, last_close=R2(last.c) if last else None,
                basis=R2(basis[max(basis)]) if basis else None,
                counts={k: len(v) for k, v in files.items()})
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    return meta, levels


def main():
    import spx_bot
    meta, levels = export(spx_bot.Yahoo())
    print("exported", meta["counts"], "waves:", len(levels["waves"]), "zones:", len(levels["zones"]))


if __name__ == "__main__":
    main()
