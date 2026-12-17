# -*- coding: utf-8 -*-
"""الموجة (ساعتين) والقناة (8 ساعات) من شموع 5 دقايق: صاعدة أو هابطة أو عرضية.
خط انحدار على الإغلاقات، وحدود القناة انحرافين حوله."""
from datetime import timedelta
from types import SimpleNamespace

WAVE, CHANNEL = 24, 96
MIN_FIT = 0.4           # أقل من كذا الحركة متذبذبة وليست ميل واضح
NAMES = {1: "صاعدة 🟢", -1: "هابطة 🔴", 0: "عرضية ⚪"}


def _join(candles):
    """إغلاقات بدون قفزة الفجوات بين الجلسات (نقرّب القديم من الجديد)."""
    out, shift = [], 0.0
    for i in range(len(candles) - 1, -1, -1):
        c = candles[i]
        out.append(c.c + shift)
        if i and c.t - candles[i - 1].t > timedelta(minutes=30):
            shift += c.o - candles[i - 1].c
    return out[::-1]


def _fit(ys, atr):
    n = len(ys)
    mx, my = (n - 1) / 2, sum(ys) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    slope = sum((i - mx) * (y - my) for i, y in enumerate(ys)) / sxx
    res = [y - (my + slope * (i - mx)) for i, y in enumerate(ys)]
    sse, sst = sum(r * r for r in res), sum((y - my) ** 2 for y in ys)
    r2 = 1 - sse / sst if sst else 0.0
    move = slope * (n - 1)
    d = (1 if move > 0 else -1) if abs(move) > 3 * atr and r2 >= MIN_FIT else 0
    mid, half = my + slope * mx, 2 * (sse / n) ** 0.5
    pos = (ys[-1] - (mid - half)) / (2 * half) if half else 0.5
    return SimpleNamespace(dir=d, top=mid + half, bottom=mid - half, pos=pos)


def read(candles, atr):
    if len(candles) < WAVE:
        return None
    ys = _join(candles[-CHANNEL:])
    return SimpleNamespace(wave=_fit(ys[-WAVE:], atr), chan=_fit(ys, atr))


def line(r):
    if not r:
        return "〰️ الموجة والقناة: البيانات ما تكفي"
    return (f"〰️ الموجة {NAMES[r.wave.dir]} | القناة {NAMES[r.chan.dir]}\n"
            f"حدود القناة: {r.chan.bottom:,.1f} – {r.chan.top:,.1f}")


def agree(r, side):
    """وصف الصفقة بالنسبة للموجة والقناة."""
    if not r:
        return ""
    want = 1 if side == "CALL" else -1
    dirs = (r.wave.dir, r.chan.dir)
    if dirs == (want, want):
        return "✅ مع الموجة والقناة"
    if -want in dirs:
        which = "الموجة والقناة" if dirs == (-want, -want) else "الموجة" if dirs[0] == -want else "القناة"
        return f"⛔ عكس {which}"
    if want in dirs:
        return f"✅ مع {'الموجة' if dirs[0] == want else 'القناة'}"
    return "⚪ الموجة والقناة عرضية"


def change(memo, r, bar):
    """رسالة عند تغير اتجاه الموجة أو القناة، بعد ثباته شمعتين متتاليتين."""
    if not r or memo.get("bar") == bar:
        return None
    memo["bar"] = bar
    changed = False
    for key, value in (("wave", r.wave.dir), ("chan", r.chan.dir)):
        if key not in memo:
            memo[key] = value
        elif value != memo[key] and memo.get(key + "_next") == value:
            memo[key], changed = value, True
        memo[key + "_next"] = value
    return "🔀 تغيرت الموجة أو القناة\n" + line(r) if changed else None


def signal(candles, r, atr):
    """دخول مع القناة: ارتداد من طرفها بشمعة تأكيد. يرجع (side, entry, stop) أو None."""
    if not r or len(candles) < WAVE:
        return None
    k, prev = candles[-1], candles[-2]
    for want, side in ((1, "CALL"), (-1, "PUT")):
        dirs = (r.wave.dir, r.chan.dir)
        if want not in dirs or -want in dirs:
            continue
        band = r.chan if r.chan.dir == want else r.wave
        width = band.top - band.bottom
        edge = band.bottom + 0.35 * width if want == 1 else band.top - 0.35 * width
        ext = min(k.l, prev.l) if want == 1 else max(k.h, prev.h)
        touched = (edge - ext) * want >= 0
        confirm = (k.c - k.o) * want > 0 and (k.c - (prev.h if want == 1 else prev.l)) * want > 0
        if touched and confirm:
            risk = min(max((k.c - ext) * want + 0.25 * atr, 0.8 * atr), 2.0 * atr)
            return side, k.c, k.c - want * risk
    return None
