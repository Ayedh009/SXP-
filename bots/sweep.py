"""استراتيجية القاما: كنس سيولة على جدار الكول أو جدار البوت (تحت التجربة).

  الدخول : شمعة 5د تتجاوز الجدار بذيلها وتقفل راجعة داخله بذيل رفض واضح (نصف الحجم).
  التأكيد: كسر هيكل معاكس (MSS) خلال ساعة = رفع الحجم أو نقل الوقف للتعادل.
  الوقف  : إغلاق شمعة خلف ذيل الكنس.
  TP1    : أقرب سيولة داخلية معاكسة (قاع/قمة صغيرة) = جني نصف + تعادل.
  TP2    : الجدار المقابل.
كل صفقة تنحفظ في stats/gamma_sweep.csv بالنقاط على SPX (مو سعر العقد)، نصف على TP1 ونصف على الخروج.
"""
import csv
import os

LOG = "stats/gamma_sweep.csv"
FIELDS = ["time", "event", "side", "wall", "price", "stop", "tp1", "tp2", "confirmed", "points"]
BAR = 300
WICK_SHARE = 0.4          # ذيل الرفض 40% من طول الشمعة على الأقل
MIN_WICK = 1.0
CONFIRM_BARS = 12         # مهلة التأكيد: ساعة
MAX_BARS = 36             # أقصى متابعة: 3 ساعات
COOLDOWN = 30 * 60
STATS_WORDS = {"نتائج القاما", "نتائج قاما", "نتائج الجاما", "استراتيجية القاما"}


def is_stats(text):
    return (text or "").strip() in STATS_WORDS


def _log(row):
    try:
        os.makedirs(os.path.dirname(LOG) or ".", exist_ok=True)
        new = not os.path.exists(LOG)
        with open(LOG, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)
    except OSError as e:
        print("sweep log:", e)


def _row(tr, event, price, t, points=""):
    return {"time": t.strftime("%Y-%m-%d %H:%M"), "event": event, "side": tr["side"], "wall": tr["wall"],
            "price": round(price, 2), "stop": round(tr["stop"], 2), "tp1": tr["tp1"], "tp2": tr["tp2"] or "",
            "confirmed": int(tr["confirmed"]), "points": points}


def _wick_ok(bar, side):
    rng = bar.h - bar.l
    wick = bar.h - max(bar.o, bar.c) if side == "PUT" else min(bar.o, bar.c) - bar.l
    return rng > 0 and wick >= MIN_WICK and wick / rng >= WICK_SHARE


def swept(bar, k, side):
    """هل الشمعة كنست الجدار k؟ PUT على جدار الكول، CALL على جدار البوت."""
    if side == "PUT":
        return bar.o < k and bar.h >= k + 0.25 and bar.c <= k - 0.5 and _wick_ok(bar, side)
    return bar.o > k and bar.l <= k - 0.25 and bar.c >= k + 0.5 and _wick_ok(bar, side)


def internal_liquidity(bars, side, price):
    """أقرب قاع صغير تحت السعر (للبوت) أو قمة صغيرة فوقه (للكول) في آخر 4 ساعات."""
    b, found = bars[-48:], []
    for i in range(2, len(b) - 2):
        around = b[i - 2:i] + b[i + 1:i + 3]
        if side == "PUT" and b[i].l <= min(x.l for x in around) and b[i].l <= price - 3:
            found.append(b[i].l)
        if side == "CALL" and b[i].h >= max(x.h for x in around) and b[i].h >= price + 3:
            found.append(b[i].h)
    if not found:
        return None
    return max(found) if side == "PUT" else min(found)


def new_trade(side, wall, bar, closed, price, c):
    d = -1 if side == "PUT" else 1
    stop = bar.h if side == "PUT" else bar.l
    before = closed[-7:-1]
    if side == "PUT":
        mss = min([x.l for x in before] or [bar.l])
        mss = min(mss, bar.c) if mss < bar.c else bar.l
    else:
        mss = max([x.h for x in before] or [bar.h])
        mss = max(mss, bar.c) if mss > bar.c else bar.h
    tp1 = internal_liquidity(closed, side, price)
    zg = c.get("zg")
    if tp1 is None and zg and (zg - price) * d >= 3:
        tp1 = zg
    if tp1 is None:
        tp1 = price + d * max(3.0, abs(stop - price))
    opposite = c["top_p"] if side == "PUT" else c["top_c"]
    far = [k for k, _ in opposite if (k - tp1) * d > 1]          # مرتبة من الأقوى
    return {"side": side, "wall": wall, "entry": price, "stop": stop, "mss": mss, "tp1": round(tp1, 2),
            "tp2": far[0] if far else None, "confirmed": False, "hit1": False, "bars": 0,
            "last": bar.t.timestamp()}


def entry_text(tr, c):
    put = tr["side"] == "PUT"
    name = "جدار الكول" if put else "جدار البوت"
    head = "🔴 استراتيجية القاما: دخول بوت (PUT)" if put else "🟢 استراتيجية القاما: دخول كول (CALL)"
    lines = [f"{head} — نصف الحجم",
             f"كنس {name} {tr['wall']:,.0f} وسكرت الشمعة راجعة",
             f"💵 الدخول {tr['entry']:,.1f}",
             f"🛑 الوقف: إغلاق 5د {'فوق' if put else 'تحت'} {tr['stop']:,.1f}",
             f"✅ التأكيد: إغلاق 5د {'تحت' if put else 'فوق'} {tr['mss']:,.1f}",
             f"🎯 TP1 {tr['tp1']:,.1f}" + (f" | TP2 {tr['tp2']:,.0f}" if tr["tp2"] else ""),
             "⚡ " + ("جاما موجبة 🟢" if c["pos"] else "جاما سالبة 🔴 (الاختراق وارد أكثر، خفف)"),
             "⚠️ تحت التجربة"]
    return "\n".join(lines)


def follow(tr, bar):
    """يطبق شمعة واحدة على الصفقة. يرجع (رسائل، صفوف السجل، انتهت؟)."""
    d = -1 if tr["side"] == "PUT" else 1
    label = "بوت" if tr["side"] == "PUT" else "كول"
    msgs, rows = [], []
    tr["last"], tr["bars"] = bar.t.timestamp(), tr["bars"] + 1
    when = bar.t

    def close(event, price, title):
        move = (price - tr["entry"]) * d
        points = round(0.5 * (tr["tp1"] - tr["entry"]) * d + 0.5 * move, 1) if tr["hit1"] else round(move, 1)
        msgs.append(f"{title}\nاستراتيجية القاما ({label}) | دخول {tr['entry']:,.1f} → خروج {price:,.1f}\n"
                    f"النتيجة: {points:+.1f} نقطة")
        rows.append(_row(tr, event, price, when, points))

    stop = tr["entry"] if tr["hit1"] else tr["stop"]
    if (bar.c - stop) * d < 0:                       # الوقف أولاً (بالإغلاق)
        close("be" if tr["hit1"] else "stop", bar.c,
              "⚪ خروج على التعادل" if tr["hit1"] else "🛑 ضرب الوقف — اخرج")
        return msgs, rows, True
    best = bar.l if d < 0 else bar.h
    if not tr["hit1"] and (best - tr["tp1"]) * d >= 0:
        tr["hit1"] = True
        if not tr["tp2"]:
            close("tp1", tr["tp1"], "🎯 وصل الهدف — اقفل الصفقة")
            return msgs, rows, True
        msgs.append(f"🎯 TP1 {tr['tp1']:,.1f} ({label})\nاجن نصف الصفقة وانقل الوقف للتعادل {tr['entry']:,.1f}\n"
                    f"الباقي لـ TP2 {tr['tp2']:,.0f}")
    if tr["hit1"] and tr["tp2"] and (best - tr["tp2"]) * d >= 0:
        close("tp2", tr["tp2"], "🏁 وصل TP2 — اقفل الصفقة")
        return msgs, rows, True
    if not tr["confirmed"] and (bar.c - tr["mss"]) * d > 0:
        tr["confirmed"] = True
        msgs.append(f"✅ تأكيد كسر الهيكل ({label}) عند {bar.c:,.1f}\nتقدر ترفع الحجم أو تنقل الوقف للتعادل")
    elif not tr["confirmed"] and tr["bars"] == CONFIRM_BARS:
        msgs.append(f"⏳ مرت ساعة بدون تأكيد ({label}): ابقَ على نصف الحجم أو اخرج")
    if tr["bars"] >= MAX_BARS:
        close("time", bar.c, "⌛ انتهت مدة المتابعة (3 ساعات)")
        return msgs, rows, True
    return msgs, rows, False


def step(state, ns, c=None):
    """يستدعى كل دورة: يتابع الصفقة المفتوحة، أو يبحث عن كنس جديد في آخر شمعة مقفلة."""
    if getattr(ns, "stale", False) or not ns.closed:
        return []
    out = []
    tr = state.get("trade")
    if tr:
        for bar in [b for b in ns.closed if b.t.timestamp() > tr["last"]]:
            gap = bar.t.timestamp() - tr["last"] > 3600          # انقطاع طويل (بين البوتين): نقفل المتابعة
            msgs, rows, done = follow(tr, bar)
            if gap and not done:
                msgs.append("⌛ انقطعت المتابعة، راجع صفقتك بنفسك")
                rows.append(_row(tr, "lost", bar.c, bar.t))
                done = True
            out += msgs
            for r in rows:
                _log(r)
            if done:
                del state["trade"]
                break
        return out
    bar = ns.closed[-1]
    now = ns.now.timestamp()
    if not c or now - (bar.t.timestamp() + BAR) >= BAR or bar.t.timestamp() <= state.get("seen", 0):
        return out
    state["seen"] = bar.t.timestamp()
    last = state.setdefault("sig", {})
    for side, key in (("PUT", "top_c"), ("CALL", "top_p")):
        # الجدار = أقوى سترايك خلف سعر فتح الشمعة (مثل ما كان قبل الكنس)، القائمة مرتبة من الأقوى
        k = next((s for s, _ in c[key] if (s - bar.o) * (1 if side == "PUT" else -1) > 0), None)
        if k is None or not swept(bar, k, side) or now - last.get(side, 0) < COOLDOWN:
            continue
        if (ns.price - (bar.h if side == "PUT" else bar.l)) * (-1 if side == "PUT" else 1) <= 0:
            continue                                             # السعر رجع تجاوز الذيل قبل ما نرسل
        tr = new_trade(side, k, bar, ns.closed, ns.price, c)
        last[side] = now
        state["trade"] = tr
        _log(_row(tr, "entry", ns.price, ns.now))
        out.append(entry_text(tr, c))
        break
    return out


def stats_text(path=None):
    try:
        with open(path or LOG, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        rows = []
    done = [r for r in rows if r["points"] != ""]
    if not done:
        return "📒 استراتيجية القاما: ما فيه صفقات مكتملة للحين"

    def line(name, group):
        if not group:
            return f"{name}: —"
        pts = [float(r["points"]) for r in group]
        wins = sum(p > 0 for p in pts)
        return f"{name}: {len(pts)} صفقة | رابحة {wins / len(pts) * 100:.0f}% | المجموع {sum(pts):+.1f} نقطة"

    return "\n".join(["📒 نتائج استراتيجية القاما (نقاط SPX)", line("الكل", done),
                      line("مع تأكيد", [r for r in done if r["confirmed"] == "1"]),
                      line("بدون تأكيد", [r for r in done if r["confirmed"] == "0"]),
                      line("كول", [r for r in done if r["side"] == "CALL"]),
                      line("بوت", [r for r in done if r["side"] == "PUT"])])
