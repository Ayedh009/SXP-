"""اختبار مناطق Call/Put داخل المسار: هل السعر يرتد فعلاً عند المنطقة؟
هابط: Call zone = قاع الموجة الأخيرة (ارتداد صاعد)، Put zone = تصحيح 50%-61.8% من الموجة (يستأنف الهبوط).
صاعد: العكس (نفس المنطق على الأسعار المعكوسة). لا يرسل شيئاً، النتيجة في stats/zones_backtest.md"""
import random, statistics
import rev_backtest as R

R.EMA_LEN = 50          # متوسط الساعة لتحديد المسار
PIV = 2                 # قوة القمة/القاع على الساعة (ساعات)
ZONE_TOL = 0.25         # عرض منطقة القاع (ATR ساعة)
MIN_LEG = 1.5           # أقل حجم للموجة (ATR ساعة)
FIB_LO, FIB_HI, FIB_BREAK = 0.5, 0.618, 0.786
TARGET = 1.0            # هدف ووقف بوحدة ATR الساعة
HORIZON = 36            # شموع 5 دقائق (3 ساعات)
START, END = 9 * 60 + 45, 15 * 60   # بداية شمعة الحدث (نيويورك)
SLOPE_BARS = 39         # مقارنة المتوسط قبل 3 ساعات


def hour_bars(S):
    out, key = [], None
    for idx, r in enumerate(S):
        k = (r["t"].date(), (R.minute(r["t"]) - 570) // 60)
        if k != key:
            out.append({"s": idx, "e": idx, "h": r["h"], "l": r["l"]})
            key = k
        else:
            b = out[-1]
            b["e"], b["h"], b["l"] = idx, max(b["h"], r["h"]), min(b["l"], r["l"])
    return out


def swings(H):
    """قمم وقيعان الساعة مع فهرس شمعة 5 دقائق التي يتأكد عندها كل منها (بدون نظر للمستقبل)."""
    lows, highs = [], []
    for p in range(PIV, len(H) - PIV):
        conf = H[p + PIV]["e"]
        if all(H[p]["l"] < H[k]["l"] for k in range(p - PIV, p)) and all(H[p]["l"] <= H[k]["l"] for k in range(p + 1, p + PIV + 1)):
            lows.append({"hour": p, "price": H[p]["l"], "conf": conf, "id": ("L", p)})
        if all(H[p]["h"] > H[k]["h"] for k in range(p - PIV, p)) and all(H[p]["h"] >= H[k]["h"] for k in range(p + 1, p + PIV + 1)):
            highs.append({"hour": p, "price": H[p]["h"], "conf": conf, "id": ("H", p)})
    return lows, highs


def first_pass(S, j, direction, unit):
    """بعد إغلاق j: هل يبلغ الهدف (±unit) باتجاه direction قبل الوقف؟ يرجع (نتيجة، أقصى مع، أقصى ضد)."""
    entry, day = S[j]["c"], S[j]["t"].date()
    tgt, stp = entry + direction * unit * TARGET, entry - direction * unit * TARGET
    mfe = mae = 0.0
    for k in range(j + 1, min(len(S), j + HORIZON + 1)):
        if S[k]["t"].date() != day:
            break
        up, dn = S[k]["h"] - entry, entry - S[k]["l"]
        mfe = max(mfe, up if direction > 0 else dn)
        mae = max(mae, dn if direction > 0 else up)
        hit_t = S[k]["h"] >= tgt if direction > 0 else S[k]["l"] <= tgt
        hit_s = S[k]["l"] <= stp if direction > 0 else S[k]["h"] >= stp
        if hit_s:
            return "loss", mfe, mae
        if hit_t:
            return "win", mfe, mae
    return "none", mfe, mae


def run(S):
    """أحداث المسار الهابط على السلسلة S. يرجع (أحداث، خط الأساس)."""
    H = hour_bars(S)
    lows, highs = swings(H)
    events, base = [], []
    fired = set()
    for j in range(SLOPE_BARS + 1, len(S) - 1):
        r = S[j]
        m = R.minute(r["t"])
        if not (START <= m <= END) or r["hn"] < R.MIN_HOURS or not r["hatr"]:
            continue
        if not (r["c"] < r["hema"] and r["hema"] < S[j - SLOPE_BARS]["hema"]):
            continue                               # ليس مساراً هابطاً
        unit = r["hatr"]
        if j % 6 == 0:                             # خط الأساس: دخول عادي في مسار هابط
            up = first_pass(S, j, +1, unit)[0]
            dn = first_pass(S, j, -1, unit)[0]
            base.append((up, dn))
        sl = next((x for x in reversed(lows) if x["conf"] < j), None)
        if not sl:
            continue
        sh = next((x for x in reversed(highs) if x["hour"] < sl["hour"] and x["conf"] < j), None)
        if not sh:
            continue
        leg = sh["price"] - sl["price"]
        if leg < MIN_LEG * unit:
            continue
        # منطقة Call: قاع الموجة
        key = ("call", sl["id"])
        if key not in fired and r["l"] <= sl["price"] + ZONE_TOL * unit:
            fired.add(key)
            if r["c"] >= sl["price"] - 0.5 * unit:           # لم تنكسر المنطقة بعد
                res, mfe, mae = first_pass(S, j, +1, unit)
                events.append({"zone": "call", "t": r["t"], "res": res, "mfe": mfe, "mae": mae, "unit": unit})
        # منطقة Put: تصحيح 50%-61.8%
        key = ("put", sl["id"])
        lo = sl["price"] + FIB_LO * leg
        if key not in fired and r["h"] >= lo:
            fired.add(key)
            if r["c"] < sl["price"] + FIB_BREAK * leg:       # لم يخترق المنطقة للأعلى
                res, mfe, mae = first_pass(S, j, -1, unit)
                events.append({"zone": "put", "t": r["t"], "res": res, "mfe": mfe, "mae": mae, "unit": unit})
    return events, base


def summarize(evs):
    if not evs:
        return None
    n = len(evs)
    w = sum(1 for e in evs if e["res"] == "win")
    l = sum(1 for e in evs if e["res"] == "loss")
    return {"n": n, "win": 100 * w / n, "loss": 100 * l / n, "none": 100 * (n - w - l) / n,
            "mfe": statistics.mean(e["mfe"] for e in evs), "mae": statistics.mean(e["mae"] for e in evs),
            "unit": statistics.mean(e["unit"] for e in evs)}


def row(label, s):
    if not s:
        return f"| {label} | 0 | - | - | - | - | - |"
    return (f"| {label} | {s['n']} | {s['win']:.0f}% | {s['loss']:.0f}% | {s['none']:.0f}% | "
            f"{s['mfe']:.1f} | {s['mae']:.1f} |")


def main():
    raw = R.yahoo("%5EGSPC", "5m", "60d")
    D = R.prepare(raw)
    U = R.prepare(R.neg(raw))
    ev_d, base_d = run(D)       # مسار هابط
    ev_u, base_u = run(U)       # مسار صاعد (معكوس)
    head = ("| الحالة | الأحداث | الاتجاه المتوقع أولاً | عكسه أولاً | لا شيء | متوسط أقصى حركة مع الاتجاه (نقطة) | أقصى حركة ضده (نقطة) |\n"
            "|---|---|---|---|---|---|---|")
    days = sorted({e["t"].date() for e in ev_d + ev_u})
    mid = days[len(days) // 2] if days else None
    out = ["# اختبار مناطق Call/Put داخل المسار (SPX)",
           f"شموع 5 دقائق، آخر 60 يوماً، جلسة نيويورك. الهدف والوقف {TARGET} ATR ساعة (نحو {summarize(ev_d + ev_u)['unit']:.0f} نقطة)، "
           f"مهلة {HORIZON} شمعة. «الاتجاه المتوقع أولاً» = نسبة الأحداث التي بلغت الهدف قبل الوقف." if days else "لا أحداث",
           "المسار: السعر تحت متوسط الساعة (50) والمتوسط نازل (والعكس للصاعد).", ""]
    if not days:
        text = "\n".join(out)
        open("stats/zones_backtest.md", "w", encoding="utf-8").write(text)
        print(text)
        return
    cases = [
        ("هابط: Call zone (قاع الموجة) ← ارتداد صاعد", [e for e in ev_d if e["zone"] == "call"]),
        ("هابط: Put zone (تصحيح 50-61.8%) ← استئناف الهبوط", [e for e in ev_d if e["zone"] == "put"]),
        ("صاعد: Put zone (قمة الموجة) ← ارتداد هابط", [e for e in ev_u if e["zone"] == "call"]),
        ("صاعد: Call zone (تراجع 50-61.8%) ← استئناف الصعود", [e for e in ev_u if e["zone"] == "put"]),
    ]
    out += ["## النتيجة", head]
    for label, evs in cases:
        out.append(row(label, summarize(evs)))
    def pct(base, col):
        n = len(base)
        return (100 * sum(1 for x in base if x[col] == "win") / n) if n else 0.0

    def zrow(case, base_pct, n_base):
        sm = summarize(case[1])
        return f"| {case[0]} | {sm['win']:.0f}% (n={sm['n']}) | {base_pct:.0f}% (n={n_base}) |" if sm else f"| {case[0]} | - | - |"

    out += ["", "## مقارنة بخط الأساس (دخول عادي في نفس المسار بدون منطقة: نسبة بلوغ نفس الهدف أولاً)",
            "| الحالة | عند المنطقة | خط الأساس |", "|---|---|---|",
            zrow(cases[0], pct(base_d, 0), len(base_d)),
            zrow(cases[1], pct(base_d, 1), len(base_d)),
            zrow(cases[2], pct(base_u, 1), len(base_u)),
            zrow(cases[3], pct(base_u, 0), len(base_u)),
            "", "إذا كانت نسبة المنطقة قريبة من خط الأساس فالمنطقة لا تضيف شيئاً.", "",
            "## النصفان (للتأكد من الثبات)", head]
    for label, evs in cases:
        out.append(row(f"{label} - النصف الأول", summarize([e for e in evs if e["t"].date() <= mid])))
        out.append(row(f"{label} - النصف الثاني", summarize([e for e in evs if e["t"].date() > mid])))
    out += ["", "ملاحظة: الأحداث قليلة والأحداث المتقاربة تتشابه، فاعتبر الأرقام مؤشراً أولياً لا حكماً."]
    text = "\n".join(out)
    print(text)
    with open("stats/zones_backtest.md", "w", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    main()
