# -*- coding: utf-8 -*-
"""القنوات والموجات على 1 و3 و5 دقايق: خطوط من القمم والقيعان، وكسر العلم.

الموجة الصاعدة تبدأ من أدنى قاع (والهابطة من أعلى قمة). خطها يمر من نقطة البداية
ومن أول قاع (أو قمة) يلمسه بدون ما يقطع السعر، والخط الثاني موازي له."""
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

WINDOW = {1: 150, 3: 100, 5: 80, 15: 80, 60: 100, 240: 90, 1440: 120}
LABEL = {1: "1د", 3: "3د", 5: "5د", 15: "ربع", 60: "ساعة", 240: "4 ساعات", 1440: "يوم"}
BIG = {15: "15m", 60: "1h", 240: "4h", 1440: "1d"}
BIG_ALERT = (15, 60, 240)       # اليوم للرسم والسيناريو فقط
_CACHE = {}                     # "t" وقت آخر جلب، "r" الموجات الكبيرة
K = 3                   # القمة أو القاع: أعلى/أدنى من 3 شموع قبلها وبعدها
NAMES = {1: "صاعدة 🟢", -1: "هابطة 🔴", 0: "غير واضحة ⚪"}


def closed(candles, minutes, now):
    return [c for c in candles if c.t + timedelta(minutes=minutes) <= now]


def group(m1, n, now):
    """تجميع شموع الدقيقة إلى n دقايق (المغلقة فقط)."""
    out = []
    for c in m1:
        t = c.t.replace(minute=c.t.minute - c.t.minute % n, second=0, microsecond=0)
        if out and out[-1].t == t:
            b = out[-1]
            b.h, b.l, b.c = max(b.h, c.h), min(b.l, c.l), c.c
        else:
            out.append(SimpleNamespace(t=t, o=c.o, h=c.h, l=c.l, c=c.c))
    return closed(out, n, now)


def session(cs, need=30):
    """شموع الجلسة الحالية. إذا قليلة نكملها من قبلها بعد ما نشيل قفزة الافتتاح،
    حتى ما ينرسم الخط على القفزة."""
    cut = 0
    for i in range(1, len(cs)):
        if cs[i].t - cs[i - 1].t > timedelta(minutes=30):
            cut = i
    if not cut or len(cs) - cut >= need:
        return cs[cut:]
    gap = cs[cut].o - cs[cut - 1].c
    before = [SimpleNamespace(t=c.t, o=c.o + gap, h=c.h + gap, l=c.l + gap, c=c.c + gap)
              for c in session(cs[:cut], need - (len(cs) - cut))]
    return before + cs[cut:]


def _atr(cs, n=30):
    cs = cs[-n:]
    return sum(c.h - c.l for c in cs) / len(cs)


def wave(cs, minutes):
    """قناة الموجة الحالية على فريم واحد. يرجع None إذا الشموع قليلة."""
    cs = (session(cs) if minutes <= 5 else cs)[-WINDOW[minutes]:]   # الكبيرة قفزاتها طبيعية
    n = len(cs)
    if n < 30:
        return None
    atr = _atr(cs)
    lo = min(range(n), key=lambda i: cs[i].l)
    hi = max(range(n), key=lambda i: cs[i].h)
    d = 1 if lo < hi else -1
    a = lo if d == 1 else hi
    # y = القيعان في الصاعد، ونقلب القمم في الهابط عشان نفس الحساب
    y = [c.l if d == 1 else -c.h for c in cs]
    top = [c.h if d == 1 else -c.l for c in cs]
    w = SimpleNamespace(dir=0, leg=d, cs=cs, atr=atr, anchor=cs[a].t, base=None, other=None,
                        broken=False, minutes=minutes)
    end = n - 3                                     # آخر شمعتين للكسر، ما ترسم الخط
    pivots = [i for i in range(a + 2 * K, end)
              if y[i] == min(y[max(i - K, 0):i + K + 1])]
    slopes = [(y[i] - y[a]) / (i - a) for i in pivots]
    slopes = [s for s in slopes if s > 0]
    if not slopes:
        return w
    slope = min(slopes)                             # أقل ميل = ما يقطع أي قاع
    base = lambda i: y[a] + slope * (i - a)
    width = max(top[i] - base(i) for i in range(a, end))
    w.base = (a, d * y[a], d * slope)
    w.other = (a, d * (y[a] + width), d * slope)
    w.dir = d
    last = d * cs[-1].c
    w.broken = last < base(n - 1) - 0.2 * atr       # كسر خط الموجة: ضعف أو انقلاب
    return w


def at(line, i):
    return line[1] + line[2] * (i - line[0])


def flag(w):
    """علم: اندفاع قوي ثم تصحيح صغير نازل (أو طالع)، والشمعة الأخيرة كسرته."""
    if not w:
        return None
    cs, n, atr = w.cs, len(w.cs), w.atr
    for d, side in ((1, "CALL"), (-1, "PUT")):
        high = [c.h if d == 1 else -c.l for c in cs]
        low = [c.l if d == 1 else -c.h for c in cs]
        start = max(n - 30, 0)
        h = max(range(start, n - 1), key=lambda i: high[i])
        if not 4 <= n - 1 - h <= 20:
            continue
        foot = min(low[max(h - 20, 0):h + 1])
        pole = high[h] - foot
        dip = min(low[h:n - 1])
        if pole < 4 * atr or high[h] - dip > 0.5 * pole:
            continue
        # خط العلم من رأس الاندفاع ويمس أعلى القمم اللي بعده
        slope = max((high[i] - high[h]) / (i - h) for i in range(h + 2, n - 1))
        if slope >= 0:
            continue
        line = lambda i: high[h] + slope * (i - h)
        close, prev = d * cs[-1].c, d * cs[-2].c
        if close > line(n - 1) and prev <= line(n - 2):
            return SimpleNamespace(side=side, entry=cs[-1].c, stop=d * (dip - 0.3 * atr),
                                   target=cs[-1].c + d * pole, pole=pole, bar=cs[-1].t,
                                   minutes=w.minutes, line=(h, d * high[h], d * slope))
    return None


def read(ns):
    """كل الفريمات. ns.m1 شموع الدقيقة، و ns.closed شموع الخمس."""
    m1 = getattr(ns, "m1", None) or []
    frames = {}
    if m1:
        now = ns.now
        frames[1] = wave(closed(m1, 1, now), 1)
        frames[3] = wave(group(m1, 3, now), 3)
    frames[5] = wave(list(getattr(ns, "closed", [])), 5)
    return {k: v for k, v in frames.items() if v} or None


def _done(cs, minutes, now):
    """شمعة اليوم تعتبر مغلقة بعد 4 العصر، حتى ما تنشال حركة اليوم كله بالليل."""
    return bool(cs) and minutes == 1440 and (cs[-1].t.date() < now.date() or now.hour >= 16)


def big(api, ns):
    """موجات ربع الساعة والساعة و4 ساعات واليوم (الشموع المغلقة). تتحدث كل دقيقتين."""
    if time.time() - _CACHE.get("t", 0) < 120:
        return _CACHE["r"]
    import reports              # هنا حتى ما يصير استيراد دائري
    frames = {}
    for minutes, name in BIG.items():
        try:
            cs = reports.candles(api, ns, name)
        except Exception as e:
            print("big frame:", name, type(e).__name__)
            continue
        w = wave(cs if ns.stale or _done(cs, minutes, ns.now) else cs[:-1], minutes)
        if w:
            frames[minutes] = w
    _CACHE.update(t=time.time(), r=frames or None)
    return _CACHE["r"]


def line(r):
    if not r:
        return "〰️ البيانات ما تكفي"
    mark = {1: "🟢", -1: "🔴", 0: "⚪"}
    return "〰️ " + " | ".join(f"{LABEL[m]} {mark[w.dir]}{'💥' if w.broken else ''}" for m, w in sorted(r.items()))


def agree(r, side):
    """الصفقة مع قناتي 3 و5 دقايق أو عكسها."""
    if not r:
        return ""
    want = 1 if side == "CALL" else -1
    dirs = {m: (-w.dir if w.broken else w.dir) for m, w in r.items() if m in (3, 5)}
    good = [f"{m}د" for m, d in dirs.items() if d == want]
    bad = [f"{m}د" for m, d in dirs.items() if d == -want]
    if bad:
        return f"⛔ عكس قناة {' و'.join(bad)}"
    return f"✅ مع قناة {' و'.join(good)}" if good else "⚪ القناة غير واضحة"


def zone(cs, d, near, level, atr):
    """أقرب منطقة تجمّع فيها السعر بين مستوى الكسر وخط الموجة (5 إغلاقات أو أكثر).
    يرجع (الأدنى، الأعلى) أو None."""
    closes = [c.c for c in cs[-100:] if d * (near - c.c) > atr and d * (c.c - level) > 0]
    for start in sorted(closes, key=lambda v: d * (near - v)):
        band = [v for v in closes if 0 <= d * (start - v) <= 2 * atr]
        if len(band) >= 5:
            return min(band), max(band)
    return None


def areas(cs, price, atr):
    """أقرب منطقة تجمّع إغلاقات تحت السعر (دعم) وفوقه (مقاومة)."""
    out = []
    for d in (1, -1):
        closes = [c.c for c in cs[-100:] if d * (price - c.c) > atr]
        found = None
        for start in sorted(closes, key=lambda v: d * (price - v)):
            band = [v for v in closes if 0 <= d * (start - v) <= 1.5 * atr]
            if len(band) >= 5:
                found = min(band), max(band)
                break
        out.append(found)
    return out


def scenario(r, frame=3, title=True):
    """ثلاثة شروط من خط الموجة والقمم والقيعان القريبة."""
    w = next((r[m] for m in (frame, 3, 5, 60) if r and m in r and r[m].base), None)
    if not w:
        return ""
    d, cs, n = w.dir, w.cs, len(w.cs)
    level = at(w.base, n - 1)
    edge = lambda c: c.l if d == 1 else c.h                     # جهة الدعم (أو المقاومة في الهابط)
    worst = min if d == 1 else max
    top = (max(c.h for c in cs[-20:]) if d == 1 else min(c.l for c in cs[-20:]))
    near = worst(edge(c) for c in cs[-6:])
    deep = worst(edge(c) for c in cs[-30:])
    over, under, trend, move, breaks = (("فوق", "تحت", "الصعود", "تصحيح", "كسر") if d == 1
                                        else ("تحت", "فوق", "الهبوط", "ارتداد", "اختراق"))
    out = [f"🗺 السيناريو (من فريم {LABEL[w.minutes]}):"] if title else []
    out.append(f"• إغلاق {over} {top:,.0f}: {trend} مكمل")
    if d * (cs[-1].c - level) < 0:                              # الخط مكسور
        out.append(f"• السعر {under} خط الموجة {level:,.0f}: لازم يرجع {over}ه عشان يرجع {trend}")
        if d * (deep - cs[-1].c) < 0:
            out.append(f"• {under} {deep:,.0f}: يأكد ضعف {trend}")
    else:
        area = zone(cs, d, near, level, w.atr) if d * (near - level) > 4 * w.atr else None
        if area:                                                # الخط بعيد: نعطي أقرب منطقة
            out.append(f"• إغلاق ({LABEL[w.minutes]}) {under} {near:,.0f}: أميل إلى {move}، "
                       f"أول منطقة {area[0]:,.0f}–{area[1]:,.0f}")
            out.append(f"• رجع {over} {near:,.0f}: تلغى فكرة ال{move}")
        elif d * (near - level) > 0.3 * w.atr:
            out.append(f"• {breaks} {near:,.0f} يرجح {move} إلى {level:,.0f} (خط الموجة)")
        else:
            out.append(f"• {breaks} خط الموجة {level:,.0f} يضعف {trend}")
        if d * (level - deep) > 0.3 * w.atr:
            out.append(f"• {under} {deep:,.0f}: {trend} يضعف")
    if title:                                                   # مع الرسم والردود، مو التنبيهات
        found = [f"{name} {a[0]:,.0f}–{a[1]:,.0f}" for name, a in zip(("دعم", "مقاومة"), areas(cs, cs[-1].c, w.atr)) if a]
        if found:
            out.append("📍 " + " | ".join(found))
    return "\n".join(out)


def touch(memo, w):
    """تنبيه قرب السعر من خط الموجة، وبعده: ارتد أو كسر. يقرأ الشموع المغلقة فقط."""
    cs, d, atr = w.cs, w.dir, w.atr
    c, n = cs[-1], len(cs)
    stamp = c.t.isoformat()
    if memo.get("bar") == stamp:
        return None
    memo["bar"] = stamp
    name = lambda way: f"خط {'الدعم' if way == 1 else 'المقاومة'} ({LABEL[w.minutes]})"
    watch = memo.get("watch")
    if watch:                               # الخط مثبت من وقت التنبيه حتى ما ينزاح مع السعر
        since = datetime.fromisoformat(watch["t"])
        k = sum(x.t > since for x in cs)
        wd = watch["dir"]
        level = watch["level"] + watch["slope"] * k
        away = wd * (c.c - level)
        if away < -0.2 * atr:
            memo["watch"], memo["armed"] = None, False
            return f"💥 كسر {name(wd)} عند {level:,.1f} | أغلقت {c.c:,.1f}"
        if away > 1.0 * atr:
            memo["watch"], memo["armed"] = None, False
            return f"↩️ ارتد من {name(wd)} عند {level:,.1f} | أغلقت {c.c:,.1f}"
        if k > 15:
            memo["watch"], memo["armed"] = None, False
        return None
    level = at(w.base, n - 1)
    away = d * (c.c - level)
    reach = d * ((c.l if d == 1 else c.h) - level)
    if not memo.get("armed", True):         # ننتظر السعر يبتعد قبل تنبيه جديد
        if away > 2 * atr:
            memo["armed"] = True
        return None
    before = d * (cs[-2].c - at(w.base, n - 2))
    if away < -0.2 * atr:
        if before < -0.2 * atr:             # مكسور من قبل
            return None
        memo["armed"] = False
        return f"💥 كسر {name(d)} عند {level:,.1f} | أغلقت {c.c:,.1f}"
    if reach <= 0.5 * atr:
        memo["watch"] = {"t": stamp, "level": level, "slope": w.base[2], "dir": d}
        return f"⚠️ السعر {c.c:,.1f} قريب من {name(d)} عند {level:,.1f}"
    return None


def change(memo, r, frames=(3, 5)):
    """تنبيه: قرب، ارتد، كسر، أو تغير اتجاه، ومعه السيناريو."""
    if not r:
        return None
    news, frame = [], frames[0]
    for m in frames:
        w = r.get(m)
        if not w or not w.dir or not w.base:
            continue
        key = str(m)
        hit = touch(memo.setdefault("touch" + key, {}), w)
        if hit:
            news.append(hit)
            frame = m
        old = memo.get(key)
        if old and old[0] != w.dir and not w.broken:
            news.append(f"🔀 {LABEL[m]} صار {'صاعد 🟢' if w.dir > 0 else 'هابط 🔴'}")
            frame = m
        memo[key] = [w.dir, w.broken, w.anchor.isoformat()]
    if not news:
        return None
    return "\n".join(news + [scenario(r, frame, title=False)])


def signal(r):
    """كسر علم على 3 دقايق مع قناة 5 دقايق."""
    if not r or 3 not in r or 5 not in r:
        return None
    f, big = flag(r[3]), r[5]
    if not f or not big.dir:
        return None
    if (-big.dir if big.broken else big.dir) != (1 if f.side == "CALL" else -1):
        return None
    risk = abs(f.entry - f.stop)
    if not 0.8 * r[3].atr <= risk <= 4 * r[3].atr:
        return None
    return f
