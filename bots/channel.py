# -*- coding: utf-8 -*-
"""القنوات والموجات على 1 و3 و5 دقايق: خطوط من القمم والقيعان، وكسر العلم.

الموجة الصاعدة تبدأ من أدنى قاع (والهابطة من أعلى قمة). خطها يمر من نقطة البداية
ومن أول قاع (أو قمة) يلمسه بدون ما يقطع السعر، والخط الثاني موازي له."""
from datetime import timedelta
from types import SimpleNamespace

WINDOW = {1: 150, 3: 100, 5: 80}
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


def _atr(cs, n=30):
    cs = cs[-n:]
    return sum(c.h - c.l for c in cs) / len(cs)


def wave(cs, minutes):
    """قناة الموجة الحالية على فريم واحد. يرجع None إذا الشموع قليلة."""
    cs = cs[-WINDOW[minutes]:]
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


def line(r):
    if not r:
        return "〰️ القنوات: البيانات ما تكفي"
    out = ["〰️ " + " | ".join(f"{m}د {NAMES[w.dir]}{' (مكسورة)' if w.broken else ''}"
                             for m, w in sorted(r.items()))]
    w = r.get(5)
    if w and w.base:
        i = len(w.cs) - 1
        lo, hi = sorted((at(w.base, i), at(w.other, i)))
        out.append(f"قناة 5د: {lo:,.1f} – {hi:,.1f}")
    return "\n".join(out)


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


def change(memo, r, bar=None):
    """تنبيه مرة وحدة: كسر قناة 3 أو 5 دقايق، أو قناة جديدة باتجاه ثاني."""
    if not r:
        return None
    news = []
    for m in (3, 5):
        w = r.get(m)
        if not w or not w.dir:
            continue
        key = str(m)
        old = memo.get(key)
        state = [w.dir, w.broken, w.anchor.isoformat()]
        if old and w.broken and not (old[1] and old[2] == state[2]):
            news.append(f"💥 انكسرت قناة {m}د ال{'صاعدة' if w.dir > 0 else 'هابطة'}")
        elif old and old[0] != w.dir and not w.broken:
            news.append(f"🔀 قناة {m}د صارت {NAMES[w.dir]}")
        memo[key] = state
    return "\n".join(news + [line(r)]) if news else None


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
