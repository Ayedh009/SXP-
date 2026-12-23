"""اختبار على البيانات السابقة لنظام REV (الانعكاس): موجة واضحة + تأكيدات خمسة + كسر CISD.
إعادة بناء من إعدادات المؤشر في TradingView (الكود الأصلي غير متوفر)، فقد توجد فروق صغيرة.
لا يرسل أي رسائل. يكتب النتيجة في stats/rev_backtest.md"""
import csv, random, statistics
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

NY = ZoneInfo("America/New_York")

# إعدادات المؤشر (من الفيديو)
PIVOT = 6           # قوة نقطة الانعكاس (شموع)
MIN_WAVE = 4.0      # أقل مدى للموجة (ATR على الساعة)
ATR_LEN = 14
MIN_BODY = 1.0      # أقل جسم لشمعة الدخول (ATR)
SL_ATR = 2.0        # الوقف من الدخول (ATR)
TPS = (2.0, 3.0, 4.0)   # الأهداف من الدخول (ATR)
MAX_BARS = 40       # أقصى مدة للصفقة (شموع)
EMA_LEN = 200       # على إطار الساعة
# إعدادات إضافية من عندي (قابلة للتغيير)
MIN_CONF = 3        # أقل عدد تأكيدات من 5
WAIT = 12           # أقصى انتظار لكسر CISD بعد تأكد القاع (شموع)
RUN_MAX = 3         # أقصى عدد شموع هابطة لتحديد مستوى CISD
MAX_CHASE = 4.0     # لا ندخل إن ابتعد السعر عن القاع أكثر من (ATR)
STRETCH = 1.0       # تمدد السعر عن EMA (ATR الساعة)
LVL_TOL = 0.25      # قرب المستوى (ATR الساعة)
MIN_HOURS = 60      # ساعات تسخين قبل أول إشارة
FIRST, LAST = 9 * 60 + 45, 15 * 60 + 30   # وقت بداية شمعة الإشارة (نيويورك)
COST = 0.5          # تكلفة وانزلاق بالنقاط
RANDOM_RUNS = 300


def yahoo(symbol, interval, span):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                     params={"interval": interval, "range": span},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None not in (o, h, l, c):
            rows.append({"t": datetime.fromtimestamp(t, NY), "o": o, "h": h, "l": l, "c": c})
    return rows


def minute(t):
    return t.hour * 60 + t.minute


def neg(rows):
    """عكس الأسعار: الصفقة البيع على المعكوس تصبح شراء، فنكتب المنطق مرة واحدة."""
    return [{"t": r["t"], "o": -r["o"], "h": -r["l"], "l": -r["h"], "c": -r["c"]} for r in rows]


def prepare(rows):
    rows = [r for r in rows if 570 <= minute(r["t"]) < 960]
    days = {}
    for r in rows:
        days.setdefault(r["t"].date(), []).append(r)
    prev = {}
    last = None
    for d in sorted(days):
        if last:
            b = days[last]
            prev[d] = (max(x["h"] for x in b), min(x["l"] for x in b), b[-1]["c"])
        last = d
    atr = rsi = None
    ag = al = None
    pc = None
    hb = hcur = hpc = hatr = hema = None
    hn = 0
    for i, r in enumerate(rows):
        # ATR و RSI على 5 دقائق (وايلدر)
        tr = r["h"] - r["l"] if pc is None else max(r["h"] - r["l"], abs(r["h"] - pc), abs(r["l"] - pc))
        atr = tr if atr is None else atr + (tr - atr) / ATR_LEN
        if pc is not None:
            ch = r["c"] - pc
            g, lo = max(ch, 0), max(-ch, 0)
            ag = g if ag is None else ag + (g - ag) / 14
            al = lo if al is None else al + (lo - al) / 14
            rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
        pc = r["c"]
        # إطار الساعة من الشموع المكتملة فقط
        b = (r["t"].date(), (minute(r["t"]) - 570) // 60)
        if hb is not None and b != hb:
            htr = hcur["h"] - hcur["l"] if hpc is None else max(
                hcur["h"] - hcur["l"], abs(hcur["h"] - hpc), abs(hcur["l"] - hpc))
            hatr = htr if hatr is None else hatr + (htr - hatr) / ATR_LEN
            hema = hcur["c"] if hema is None else hema + (hcur["c"] - hema) * 2 / (EMA_LEN + 1)
            hpc = hcur["c"]
            hn += 1
            hcur = None
        if hcur is None:
            hcur = {"h": r["h"], "l": r["l"], "c": r["c"]}
        else:
            hcur["h"], hcur["l"], hcur["c"] = max(hcur["h"], r["h"]), min(hcur["l"], r["l"]), r["c"]
        hb = b
        p = prev.get(r["t"].date())
        r.update(atr=atr, rsi=rsi, hatr=hatr, hema=hema, hn=hn,
                 pdh=p[0] if p else None, pdl=p[1] if p else None)
    return rows


def confirmations(S, i, sh, pl, j):
    """التأكيدات الخمسة لقاع عند i بعد قمة sh، وقاع سابق pl، عند الشمعة j."""
    r = S[i]
    low, hatr = r["l"], S[j]["hatr"]
    out = {}
    # 1) سحب سيولة: كسر قاع سابق أو قاع أمس ثم إغلاق فوقه
    cands = [x for x in (S[pl]["l"] if pl is not None and i - pl <= 120 else None, r["pdl"]) if x is not None]
    out["sweep"] = any(low < lv and max(S[k]["c"] for k in range(i, j + 1)) > lv for lv in cands)
    # 2) أوردر بلوك شرائي سابق وصل إليه السعر
    ob = False
    for m in range(max(2, i - 100), i - 3):
        if S[m]["c"] - S[m]["o"] >= 1.0 * S[m]["atr"]:
            for p in range(m - 1, max(0, m - 4), -1):
                if S[p]["c"] < S[p]["o"]:
                    if S[p]["l"] - 0.25 * S[i]["atr"] <= low <= S[p]["h"]:
                        ob = True
                    break
        if ob:
            break
    out["ob"] = ob
    # 3) مستوى: قاع/قمة أمس أو رقم دائري (مضاعفات 100)
    lv = [x for x in (r["pdl"], r["pdh"]) if x is not None]
    near100 = abs(low - round(low / 100) * 100)
    out["level"] = any(abs(low - x) <= LVL_TOL * hatr for x in lv) or near100 <= LVL_TOL * hatr
    # 4) IFVG: فجوة هابطة انعكست بإغلاق فوقها
    ifvg = False
    for q in range(max(sh + 2, i - 80), j + 1):
        if S[q]["h"] < S[q - 2]["l"]:
            top = S[q - 2]["l"]
            if any(S[k]["c"] > top for k in range(max(q + 1, i), j + 1)):
                ifvg = True
                break
    out["ifvg"] = ifvg
    # 5) إنهاك: اثنان من ثلاثة
    e = 0
    if r["hema"] is not None and hatr and (r["hema"] - low) >= STRETCH * hatr:
        e += 1
    bodies = [abs(S[k]["c"] - S[k]["o"]) for k in range(max(0, i - 12), i + 1)]
    if len(bodies) >= 8:
        recent, older = bodies[-3:], bodies[:-3]
        if sum(recent) / 3 < 0.7 * sum(older) / len(older):
            e += 1
    if pl is not None and i - pl <= 150 and low < S[pl]["l"] and r["rsi"] and S[pl]["rsi"] and r["rsi"] > S[pl]["rsi"]:
        e += 1
    out["exhaust"] = e >= 2
    return out


FUNNEL = {}


def signals(S):
    """يرجع إشارات الشراء على السلسلة S: قائمة (فهرس الدخول، فهرس القاع، التأكيدات)."""
    n = len(S)
    sigs = []
    for k in ("pivots", "waves", "armed", "above_lvl", "body_ok", "cisd", "signals"):
        FUNNEL.setdefault(k, 0)
    lows, highs = [], []     # قيعان وقمم مؤكدة (فهارس)
    armed = []
    used = set()
    for j in range(2 * PIVOT, n):
        i = j - PIVOT
        if i - PIVOT >= 0:
            win = range(i - PIVOT, i + PIVOT + 1)
            if all(S[i]["l"] < S[k]["l"] for k in range(i - PIVOT, i)) and all(S[i]["l"] <= S[k]["l"] for k in range(i + 1, i + PIVOT + 1)):
                lows.append(i)
                FUNNEL["pivots"] += 1
                sh = next((h for h in reversed(highs) if h < i), None)
                hatr = S[j]["hatr"]
                if sh is not None and hatr and sh not in used and S[j]["hn"] >= MIN_HOURS \
                        and S[sh]["h"] - S[i]["l"] >= MIN_WAVE * hatr \
                        and S[i]["l"] == min(S[k]["l"] for k in range(sh, i + 1)):
                    used.add(sh)
                    FUNNEL["waves"] += 1
                    # مستوى CISD: افتتاح آخر شموع هابطة قبل القاع
                    k = i if S[i]["c"] < S[i]["o"] else i - 1
                    first, cnt = None, 0
                    while k >= 0 and cnt < RUN_MAX and S[k]["c"] < S[k]["o"]:
                        first, k, cnt = k, k - 1, cnt + 1
                    if first is not None:
                        pl = lows[-2] if len(lows) >= 2 else None
                        FUNNEL["armed"] += 1
                        armed.append({"i": i, "sh": sh, "pl": pl, "lvl": S[first]["o"], "at": j})
            if all(S[i]["h"] > S[k]["h"] for k in range(i - PIVOT, i)) and all(S[i]["h"] >= S[k]["h"] for k in range(i + 1, i + PIVOT + 1)):
                highs.append(i)
        r = S[j]
        armed = [a for a in armed if j <= a["at"] + WAIT]
        m = minute(r["t"])
        for a in list(armed):
            if not (FIRST <= m <= LAST):
                continue
            body = r["c"] - r["o"]
            if r["c"] > a["lvl"]:
                FUNNEL["above_lvl"] += 1
                if body >= MIN_BODY * r["atr"]:
                    FUNNEL["body_ok"] += 1
            if r["c"] > a["lvl"] and body >= MIN_BODY * r["atr"] \
                    and r["c"] - S[a["i"]]["l"] <= MAX_CHASE * r["atr"]:
                FUNNEL["cisd"] += 1
                c = confirmations(S, a["i"], a["sh"], a["pl"], j)
                if sum(c.values()) >= MIN_CONF:
                    FUNNEL["signals"] += 1
                    sigs.append((j, a["i"], c))
                    armed.remove(a)
    return sigs


def simulate(S, e):
    """صفقة شراء على S عند إغلاق الشمعة e. يرجع نتيجة كل هدف: (نتيجة، ربح بالنقاط)."""
    entry, atr = S[e]["c"], S[e]["atr"]
    sl = entry - SL_ATR * atr
    day = S[e]["t"].date()
    res = {}
    for tp_atr in TPS:
        tp = entry + tp_atr * atr
        out, pnl = "time", None
        end = e
        for k in range(e + 1, min(len(S), e + MAX_BARS + 1)):
            if S[k]["t"].date() != day:
                break
            end = k
            if S[k]["l"] <= sl:
                out, pnl = "sl", sl - entry
                break
            if S[k]["h"] >= tp:
                out, pnl = "tp", tp - entry
                break
        if pnl is None:
            pnl = S[end]["c"] - entry
        res[tp_atr] = (out, pnl - COST, SL_ATR * atr + COST)
    return res


def stats(trades, tp):
    rs = [t["res"][tp] for t in trades]
    if not rs:
        return None
    pts = [p for _, p, _ in rs]
    rr = [p / risk for _, p, risk in rs]
    wins = sum(1 for p in pts if p > 0)
    gp = sum(p for p in pts if p > 0)
    gl = -sum(p for p in pts if p < 0)
    return {"n": len(rs), "win": 100 * wins / len(rs), "tp": sum(1 for o, _, _ in rs if o == "tp"),
            "sl": sum(1 for o, _, _ in rs if o == "sl"), "time": sum(1 for o, _, _ in rs if o == "time"),
            "avg": statistics.mean(pts), "exp": statistics.mean(rr), "pf": gp / gl if gl else float("inf")}


def line(label, s):
    if not s:
        return f"| {label} | 0 | - | - | - | - | - |"
    return (f"| {label} | {s['n']} | {s['win']:.0f}% | {s['tp']}/{s['sl']}/{s['time']} | "
            f"{s['avg']:+.2f} | {s['exp']:+.2f}R | {s['pf']:.2f} |")


def main():
    raw = yahoo("%5EGSPC", "5m", "60d")
    L = prepare(raw)
    Sh = prepare(neg(raw))
    def build():
        out_t = []
        for side, S in (("CALL", L), ("PUT", Sh)):
            for e, i, c in signals(S):
                out_t.append({"side": side, "S": S, "e": e, "t": S[e]["t"], "conf": c,
                              "nconf": sum(c.values()), "res": simulate(S, e)})
        out_t.sort(key=lambda t: t["t"])
        return out_t

    global MIN_WAVE, MIN_CONF, MIN_BODY
    base_w, base_c, base_b = MIN_WAVE, MIN_CONF, MIN_BODY
    FUNNEL.clear()
    trades = build()
    funnel = dict(FUNNEL)
    grid = []
    for w in (1.5, 2.0, 3.0, 4.0):
        for bd in (1.0, 0.5):
            for cf in (2, 3, 4):
                MIN_WAVE, MIN_CONF, MIN_BODY = w, cf, bd
                tr = build()
                grid.append((w, bd, cf, len(tr), stats(tr, TPS[0])))
    MIN_WAVE, MIN_CONF, MIN_BODY = base_w, base_c, base_b
    days = sorted({t["t"].date() for t in trades})
    mid = days[len(days) // 2] if days else None
    head = "| المجموعة | الصفقات | نسبة الربح | هدف/وقف/وقت | متوسط النقاط | التوقع | معامل الربح |\n|---|---|---|---|---|---|---|"
    out = ["# اختبار REV على البيانات السابقة",
           f"البيانات: SPX شموع 5 دقائق، آخر 60 يوماً (جلسة نيويورك فقط). عدد الإشارات: {len(trades)}",
           f"الوقف {SL_ATR} ATR، أقصى مدة {MAX_BARS} شمعة، تكلفة {COST} نقطة، أقل تأكيدات {MIN_CONF}/5.",
           "إذا لمس الوقف والهدف في نفس الشمعة نحسبها خسارة (تحفظ).",
           f"مسار الإشارات (شراء وبيع معاً): قيعان/قمم مؤكدة {funnel.get('pivots')}، موجات صالحة {funnel.get('waves')}، "
           f"جاهزة {funnel.get('armed')}، إغلاق فوق مستوى CISD {funnel.get('above_lvl')}، منها بجسم كافٍ {funnel.get('body_ok')}، بعد شرط عدم المطاردة {funnel.get('cisd')}، إشارات بعد التأكيدات {funnel.get('signals')}", ""]
    for tp in TPS:
        out += [f"## الهدف {tp} ATR", head, line("الكل", stats(trades, tp)),
                line("شراء CALL", stats([t for t in trades if t["side"] == "CALL"], tp)),
                line("بيع PUT", stats([t for t in trades if t["side"] == "PUT"], tp))]
        if mid:
            out += [line(f"النصف الأول (حتى {mid})", stats([t for t in trades if t["t"].date() <= mid], tp)),
                    line("النصف الثاني", stats([t for t in trades if t["t"].date() > mid], tp))]
        for k in (3, 4, 5):
            out.append(line(f"{k} تأكيدات", stats([t for t in trades if t["nconf"] == k], tp)))
        out.append("")
    # أثر كل تأكيد (الهدف الأوسط)
    mid_tp = TPS[0]
    out += [f"## أثر كل تأكيد (الهدف {mid_tp} ATR)", head]
    names = {"sweep": "سحب سيولة", "ob": "أوردر بلوك", "level": "مستوى", "ifvg": "IFVG", "exhaust": "إنهاك"}
    for k, nm in names.items():
        out.append(line(f"{nm}: موجود", stats([t for t in trades if t["conf"][k]], mid_tp)))
        out.append(line(f"{nm}: غير موجود", stats([t for t in trades if not t["conf"][k]], mid_tp)))
    # مقارنة بدخول عشوائي
    pool = [(side, S, e) for side, S in (("CALL", L), ("PUT", Sh)) for e in range(len(S) - MAX_BARS - 1)
            if FIRST <= minute(S[e]["t"]) <= LAST and S[e]["hn"] >= MIN_HOURS and S[e]["atr"]]
    out += ["", "## مقارنة بدخول عشوائي (نفس الوقف والهدف والعدد)"]
    if trades and pool:
        rnd = random.Random(7)
        for tp in TPS:
            exps = []
            for _ in range(RANDOM_RUNS):
                pick = [{"res": simulate(S, e)} for _, S, e in rnd.sample(pool, min(len(trades), len(pool)))]
                exps.append(stats(pick, tp)["exp"])
            mine = stats(trades, tp)["exp"]
            better = 100 * sum(1 for x in exps if x < mine) / len(exps)
            out.append(f"- الهدف {tp} ATR: REV {mine:+.2f}R، العشوائي في المتوسط {statistics.mean(exps):+.2f}R، "
                       f"REV أفضل من {better:.0f}% من المحاولات العشوائية")
    out += ["", "## حساسية الإعدادات (الهدف الأول) - للاطلاع فقط وليس لاختيار الأفضل",
            "| أقل موجة (ATR ساعة) | أقل جسم (ATR) | أقل تأكيدات | الصفقات | نسبة الربح | التوقع |", "|---|---|---|---|---|---|"]
    for w, bd, cf, n_, st in grid:
        out.append(f"| {w} | {bd} | {cf} | {n_} | " + (f"{st['win']:.0f}% | {st['exp']:+.2f}R |" if st else "- | - |"))
    out += ["", "ملاحظة: عدد الصفقات القليل يعني أن أي رقم هنا غير حاسم؛ المهم هل REV أفضل من العشوائي في النصفين."]
    text = "\n".join(out)
    print(text)
    with open("stats/rev_backtest.md", "w", encoding="utf-8") as f:
        f.write(text)
    with open("stats/rev_backtest_trades.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_ny", "side", "entry", "atr", "confirmations", "sweep", "ob", "level", "ifvg", "exhaust"] +
                   [f"tp{tp}_{x}" for tp in TPS for x in ("result", "pts")])
        for t in trades:
            S, e = t["S"], t["e"]
            sgn = 1 if t["side"] == "CALL" else -1
            row = [t["t"].strftime("%Y-%m-%d %H:%M"), t["side"], round(sgn * S[e]["c"], 2), round(S[e]["atr"], 2),
                   t["nconf"]] + [int(t["conf"][k]) for k in names]
            for tp in TPS:
                o, p, _ = t["res"][tp]
                row += [o, round(p, 2)]
            w.writerow(row)


if __name__ == "__main__":
    main()
