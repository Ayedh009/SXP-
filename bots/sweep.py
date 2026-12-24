"""استراتيجية القاما: كنس سيولة على جدار الكول أو جدار البوت (تحت التجربة).

  الدخول : شمعة 5د تتجاوز الجدار بذيلها وتقفل راجعة داخله بذيل رفض واضح (نصف الحجم).
  الجاما  : موجبة (السوق يرتد) = دخول على الكنس، والإقفال عند آخر هدف.
           سالبة (الحركة تتسارع) = ما ندخل إلا بعد التأكيد، والوقف يلاحق الأهداف، وبعد آخر هدف نترك الباقي يمشي.
  التأكيد: كسر هيكل معاكس (MSS) خلال ساعة = رفع الحجم أو نقل الوقف للتعادل.
  الوقف  : إغلاق شمعة خلف ذيل الكنس بنقطتين أمان، ووقف طوارئ فوري لو تعداه السعر بـ 5 نقاط.
  الفلتر : على جدار الكول/البوت الأساسي فقط، من 9:45 إلى 3:30 نيويورك، والهدف الأول لا يقل عن مسافة الوقف.
  الأهداف: مستويات السيولة اللي بطريق الصفقة (قاع/قمة صغيرة، أمس، الليل، اليوم، تجمعات الجاما) وآخرها الجدار المقابل.
           عند أول هدف: جني نصف + تعادل، وعند آخر هدف: إقفال.
كل صفقة تنحفظ في stats/gamma_sweep.csv بالنقاط على SPX (مو سعر العقد)، نصف على أول هدف ونصف على الخروج.
"""
import base64
import csv
import json
import os
import threading
import time
from datetime import time as dtime, timedelta

import requests

LOG = "stats/gamma_sweep.csv"
FIELDS = ["time", "event", "side", "wall", "price", "stop", "tp1", "tp2", "confirmed", "points", "gamma"]
BAR = 300
WICK_SHARE = 0.4          # ذيل الرفض 40% من طول الشمعة على الأقل
MIN_WICK = 1.0
CONFIRM_BARS = 12         # مهلة التأكيد: ساعة
MAX_BARS = 36             # أقصى متابعة: 3 ساعات
COOLDOWN = 30 * 60
MIN_TARGET = 3.0          # أقرب هدف لازم يبعد 3 نقاط على الأقل عن الدخول
MERGE = 3.0               # مستويين بينهم 3 نقاط أو أقل = هدف واحد
MAX_TARGETS = 4
STOP_BUFFER = 2.0         # مسافة أمان خلف ذيل الكنس
HARD_STOP = 5.0           # وقف طوارئ: يتعدى الوقف بهالنقاط = خروج فوري بدون انتظار الإغلاق
CONFIRM_GAP = 2.0         # مستوى التأكيد يبعد نقطتين على الأقل عن إغلاق شمعة الكنس
ENTRY_FROM = dtime(9, 45)
ENTRY_TO = dtime(15, 30)
HALF_DAYS = {"2026-12-24": dtime(12, 30), "2027-11-26": dtime(12, 30)}     # السوق يقفل 1 الظهر
HOLIDAYS = {"2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
            "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
PAGE_FILE = "state/gamma_trade.json"          # اللي تقرأه لوحة الويب
_lock = threading.Lock()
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
            "confirmed": int(tr["confirmed"]), "points": points, "gamma": "-" if tr.get("neg") else "+"}


def _wick_ok(bar, side):
    rng = bar.h - bar.l
    wick = bar.h - max(bar.o, bar.c) if side == "PUT" else min(bar.o, bar.c) - bar.l
    return rng > 0 and wick >= MIN_WICK and wick / rng >= WICK_SHARE


def swept(bar, k, side):
    """هل الشمعة كنست الجدار k؟ PUT على جدار الكول، CALL على جدار البوت."""
    if side == "PUT":
        return bar.o < k and bar.h >= k + 0.25 and bar.c <= k - 0.5 and _wick_ok(bar, side)
    return bar.o > k and bar.l <= k - 0.25 and bar.c >= k + 0.5 and _wick_ok(bar, side)


def entry_time(t):
    """هل الوقت (نيويورك) يسمح بصفقة جديدة؟"""
    day = t.date().isoformat()
    return t.weekday() < 5 and day not in HOLIDAYS and ENTRY_FROM <= t.time() <= HALF_DAYS.get(day, ENTRY_TO)


def reward_ok(goals, price, stop):
    return abs(goals[0][0] - price) >= abs(stop - price)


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


def _rth(t):
    return t.weekday() < 5 and dtime(9, 30) <= t.time() < dtime(16, 0)


def session_levels(closed, side):
    """قيعان (للبوت) أو قمم (للكول): أمس، والليل، واليوم. من الشموع اللي قبل شمعة الكنس."""
    bars, now = closed[:-1], closed[-1].t
    pick, attr, word = (min, "l", "قاع") if side == "PUT" else (max, "h", "قمة")
    days = sorted({b.t.date() for b in bars if _rth(b.t)})
    if _rth(now):
        days = [d for d in days if d < now.date()]
    if not days:
        return []
    last = days[-1]
    groups = [("أمس", [b for b in bars if _rth(b.t) and b.t.date() == last]),
              ("الليل", [b for b in bars if not _rth(b.t) and (b.t.date() > last or
                         (b.t.date() == last and b.t.time() >= dtime(16, 0)))])]
    if _rth(now):
        groups.append(("اليوم", [b for b in bars if _rth(b.t) and b.t.date() == now.date()]))
    return [(pick(getattr(b, attr) for b in g), f"{word} {name}") for name, g in groups if g]


def targets(closed, side, price, stop, c):
    """أهداف الصفقة بالترتيب: [[سعر، اسم]]. مستويات السيولة بالطريق، وآخرها الجدار المقابل لو موجود."""
    d = -1 if side == "PUT" else 1
    found = session_levels(closed, side)
    inner = internal_liquidity(closed, side, price)
    if inner is not None:
        found.append((inner, "قاع صغير" if side == "PUT" else "قمة صغيرة"))
    found += [(k, "تجمع جاما") for k, _ in c["top_c"] + c["top_p"]]
    opposite = c["top_p"] if side == "PUT" else c["top_c"]
    ahead = [k for k, _ in opposite if (k - price) * d >= MIN_TARGET]       # مرتبة من الأقوى
    wall = ahead[0] if ahead else None
    if c.get("magnet"):
        found.append((c["magnet"], "المغناطيس"))
    if c.get("zg"):
        found.append((c["zg"], "صفر الجاما"))
    out = []
    for level, name in sorted(found, key=lambda x: (x[0] - price) * d):
        if (level - price) * d < MIN_TARGET or (wall is not None and (level - wall) * d >= -MERGE):
            continue
        if out and abs(level - out[-1][0]) <= MERGE:
            if name not in out[-1][1]:
                out[-1][1] += " + " + name
            continue
        out.append([round(level, 2), name])
    out = out[:MAX_TARGETS - 1 if wall is not None else MAX_TARGETS]
    if wall is not None:
        out.append([wall, "الجدار المقابل"])
    if not out:
        out = [[round(price + d * max(MIN_TARGET, abs(stop - price)), 2), "مثل مسافة الوقف"]]
    return out


def new_trade(side, wall, bar, closed, price, c):
    d = -1 if side == "PUT" else 1
    stop = bar.h + STOP_BUFFER if side == "PUT" else bar.l - STOP_BUFFER
    before = closed[-7:-1]
    if side == "PUT":
        mss = min([x.l for x in before] or [bar.l])
        mss = min(mss if mss < bar.c else bar.l, bar.c - CONFIRM_GAP)
    else:
        mss = max([x.h for x in before] or [bar.h])
        mss = max(mss if mss > bar.c else bar.h, bar.c + CONFIRM_GAP)
    goals = targets(closed, side, price, stop, c)
    return {"side": side, "wall": wall, "entry": price, "stop": stop, "mss": mss, "targets": goals,
            "tp1": goals[0][0], "tp2": goals[-1][0] if len(goals) > 1 else None, "next": 0,
            "confirmed": False, "hit1": False, "bars": 0, "last": bar.t.timestamp(),
            "neg": not c["pos"], "waiting": not c["pos"], "lock": None, "run": False, "recent": []}


def entry_text(tr, c):
    put = tr["side"] == "PUT"
    name = "جدار الكول" if put else "جدار البوت"
    word = "بوت (PUT)" if put else "كول (CALL)"
    under, over = ("تحت", "فوق") if put else ("فوق", "تحت")
    if tr["waiting"]:
        head = [f"⏳ استراتيجية القاما: كنس {name} {tr['wall']:,.0f} — {word} محتمل",
                "⚡ جاما سالبة 🔴: لا تدخل الحين",
                f"✅ ادخل فقط لو أقفلت 5د {under} {tr['mss']:,.1f}"]
    else:
        head = [f"{'🔴' if put else '🟢'} استراتيجية القاما: دخول {word} — نصف الحجم",
                f"كنس {name} {tr['wall']:,.0f} وسكرت الشمعة راجعة",
                "⚡ جاما موجبة 🟢: السوق يميل يرتد",
                f"💵 الدخول {tr['entry']:,.1f}",
                f"✅ التأكيد: إغلاق 5د {under} {tr['mss']:,.1f}"]
    plan = ("📌 الوقف يلاحق الأهداف، وبعد آخر هدف نترك الباقي يمشي" if tr["neg"]
            else "📌 اقفل الصفقة عند آخر هدف")
    return "\n".join(head + [f"🛑 الوقف: إغلاق 5د {over} {tr['stop']:,.1f}",
                              f"🚨 طوارئ فوري: {tr['stop'] + (HARD_STOP if put else -HARD_STOP):,.1f}"]
                     + [f"🎯 TP{i} {p:,.1f} — {n}" for i, (p, n) in enumerate(tr["targets"], 1)]
                     + [plan, "⚠️ تحت التجربة"])


def confirm_wait(tr, bar):
    """جاما سالبة: ننتظر كسر الهيكل قبل الدخول. يرجع (رسائل، صفوف، انتهت؟)."""
    d = -1 if tr["side"] == "PUT" else 1
    label = "بوت" if tr["side"] == "PUT" else "كول"
    tr["last"], tr["bars"] = bar.t.timestamp(), tr["bars"] + 1

    def cancel(why):
        tr["result"] = why
        return [f"❎ ألغيت فرصة ال{label}: {why}"], [], True

    if (bar.c - tr["stop"]) * d < 0:
        return cancel("السعر أقفل خلف ذيل الكنس قبل التأكيد")
    if (bar.c - tr["mss"]) * d > 0:
        if not entry_time(bar.t + timedelta(seconds=BAR)):
            return cancel("التأكيد جا خارج وقت الدخول")
        goals = [g for g in tr["targets"] if (g[0] - bar.c) * d >= MIN_TARGET]
        if not goals:
            return cancel("التأكيد جا متأخر والأهداف فاتت")
        if not reward_ok(goals, bar.c, tr["stop"]):
            return cancel("الهدف الأول أقرب من الوقف")
        tr.update(waiting=False, confirmed=True, entry=bar.c, targets=goals, tp1=goals[0][0],
                  tp2=goals[-1][0] if len(goals) > 1 else None, bars=0)
        msg = (f"{'🔴' if d < 0 else '🟢'} تأكيد — ادخل {label} الحين\n💵 الدخول {bar.c:,.1f}\n"
               f"🛑 الوقف: إغلاق 5د {'فوق' if d < 0 else 'تحت'} {tr['stop']:,.1f}\n"
               + "\n".join(f"🎯 TP{i} {p:,.1f} — {n}" for i, (p, n) in enumerate(goals, 1)))
        return [msg], [_row(tr, "entry", bar.c, bar.t)], False
    if tr["bars"] >= CONFIRM_BARS:
        return cancel("مرت ساعة بدون تأكيد")
    return [], [], False


def current_stop(tr):
    if tr.get("lock") is not None:
        return tr["lock"]
    return tr["entry"] if tr["hit1"] else tr["stop"]


def snapshot(tr, done=False):
    """شكل الصفقة اللي تعرضه اللوحة."""
    status = "closed" if done else "waiting" if tr.get("waiting") else "open"
    hit = tr.get("next", 0)
    return {"updated": int(time.time()), "since": int(tr["last"]) if not tr.get("since") else tr["since"],
            "status": status, "side": tr["side"], "wall": tr["wall"], "gamma": "-" if tr.get("neg") else "+",
            "entry": round(tr["entry"], 2), "mss": round(tr["mss"], 2), "confirmed": tr["confirmed"],
            "stop": round(current_stop(tr), 2), "stopped": tr.get("event") == "stop",
            "targets": [{"price": p, "name": n, "hit": i < hit} for i, (p, n) in enumerate(tr["targets"])],
            "result": tr.get("result", ""), "points": tr.get("points")}


def publish(body):
    """يكتب الصفقة في المستودع ويشغل بناء اللوحة (داخل GitHub Actions فقط)."""
    tok = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    repo = os.getenv("GITHUB_REPOSITORY")
    if not tok or not repo:
        return False

    def run():
        try:
            ref = os.getenv("GITHUB_REF_NAME") or "main"
            head = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
            url = f"https://api.github.com/repos/{repo}/contents/{PAGE_FILE}"
            with _lock:
                r = requests.get(url, headers=head, params={"ref": ref}, timeout=20)
                put = {"message": "gamma trade update", "branch": ref,
                       "content": base64.b64encode(json.dumps(body, ensure_ascii=False).encode("utf-8")).decode()}
                if r.ok:
                    put["sha"] = r.json().get("sha")
                r = requests.put(url, headers=head, json=put, timeout=30)
                if not r.ok:
                    print("sweep publish:", r.status_code, r.text[:200])
                    return
            requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/dashboard.yml/dispatches",
                          headers=head, json={"ref": ref}, timeout=20)
        except Exception as e:
            print("sweep publish error:", type(e).__name__, e)

    threading.Thread(target=run, daemon=True).start()
    return True


def _close(tr, event, price, when, title, msgs, rows):
    d = -1 if tr["side"] == "PUT" else 1
    label = "بوت" if tr["side"] == "PUT" else "كول"
    move = (price - tr["entry"]) * d
    points = round(0.5 * (tr["tp1"] - tr["entry"]) * d + 0.5 * move, 1) if tr["hit1"] else round(move, 1)
    msgs.append(f"{title}\nاستراتيجية القاما ({label}) | دخول {tr['entry']:,.1f} → خروج {price:,.1f}\n"
                f"النتيجة: {points:+.1f} نقطة")
    rows.append(_row(tr, event, price, when, points))
    tr["result"], tr["points"], tr["event"] = title, points, event


def _hard_stop(tr, price, when, opened, msgs, rows):
    """وقف الطوارئ: السعر تعدى الوقف بـ 5 نقاط. opened = سعر فتح الشمعة لو فتحت أبعد من الوقف."""
    d = -1 if tr["side"] == "PUT" else 1
    level = current_stop(tr) - d * HARD_STOP
    if (price - level) * d > 0:
        return False
    out = level if (opened - level) * d > 0 else opened
    _close(tr, "stop" if not tr["hit1"] else "trail", out, when, "🚨 وقف الطوارئ — اخرج الحين", msgs, rows)
    return True


def follow(tr, bar):
    """يطبق شمعة واحدة على الصفقة. يرجع (رسائل، صفوف السجل، انتهت؟)."""
    if tr.get("waiting"):
        return confirm_wait(tr, bar)
    d = -1 if tr["side"] == "PUT" else 1
    label = "بوت" if tr["side"] == "PUT" else "كول"
    msgs, rows = [], []
    tr["last"], tr["bars"] = bar.t.timestamp(), tr["bars"] + 1
    when = bar.t

    if _hard_stop(tr, bar.l if d > 0 else bar.h, when, bar.o, msgs, rows):
        return msgs, rows, True
    stop = current_stop(tr)
    if (bar.c - stop) * d < 0:                       # الوقف أولاً (بالإغلاق)
        if not tr["hit1"]:
            _close(tr, "stop", bar.c, when, "🛑 ضرب الوقف — اخرج", msgs, rows)
        elif tr.get("lock") is not None:
            _close(tr, "trail", bar.c, when, "🏁 خروج على الوقف الملاحق (ربح محفوظ)", msgs, rows)
        else:
            _close(tr, "be", bar.c, when, "⚪ خروج على التعادل", msgs, rows)
        return msgs, rows, True
    best = bar.l if d < 0 else bar.h
    goals = tr.get("targets") or [[p, ""] for p in (tr["tp1"], tr["tp2"]) if p]
    while tr.get("next", 0) < len(goals) and (best - goals[tr.get("next", 0)][0]) * d >= 0:
        n = tr.get("next", 0)
        level, name = goals[n]
        tr["next"], tr["hit1"] = n + 1, True
        if n + 1 == len(goals) and tr.get("neg"):
            tr["run"], tr["lock"] = True, goals[n - 1][0] if n else tr["entry"]
            msgs.append(f"🚀 وصل آخر هدف TP{n + 1} {level:,.1f} — {name} ({label})\n"
                        f"جاما سالبة: لا تقفل الباقي، وقفك الحين {tr['lock']:,.1f} ويلاحق السعر")
            break
        if n + 1 == len(goals):
            _close(tr, f"tp{n + 1}", level, when, f"🏁 وصل آخر هدف TP{n + 1} ({name}) — اقفل الصفقة", msgs, rows)
            return msgs, rows, True
        following = f"الهدف التالي TP{n + 2}: {goals[n + 1][0]:,.1f} — {goals[n + 1][1]}"
        if n and tr.get("neg"):
            tr["lock"] = goals[n - 1][0]
        do = (f"اجن نصف الصفقة وانقل الوقف للتعادل {tr['entry']:,.1f}" if n == 0
              else f"{'الوقف انتقل' if tr.get('neg') else 'تقدر تنقل الوقف'} للهدف السابق {goals[n - 1][0]:,.1f}")
        msgs.append(f"🎯 وصل TP{n + 1} {level:,.1f} — {name} ({label})\n{do}\n{following}")
    if tr.get("run"):                                 # يلاحق قمة/قاع آخر 3 شموع ولا يرجع للخلف
        tr["recent"] = (tr["recent"] + [bar.h if d < 0 else bar.l])[-3:]
        if len(tr["recent"]) == 3:
            trail = max(tr["recent"]) if d < 0 else min(tr["recent"])
            if (trail - tr["lock"]) * d > 0:
                tr["lock"] = trail
    if not tr["confirmed"] and (bar.c - tr["mss"]) * d > 0:
        tr["confirmed"] = True
        msgs.append(f"✅ تأكيد كسر الهيكل ({label}) عند {bar.c:,.1f}\nتقدر ترفع الحجم أو تنقل الوقف للتعادل")
    elif not tr["confirmed"] and tr["bars"] == CONFIRM_BARS:
        msgs.append(f"⏳ مرت ساعة بدون تأكيد ({label}): ابقَ على نصف الحجم أو اخرج")
    if tr["bars"] >= MAX_BARS:
        _close(tr, "time", bar.c, when, "⌛ انتهت مدة المتابعة (3 ساعات)", msgs, rows)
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
            if msgs:
                publish(snapshot(tr, done))
            for r in rows:
                _log(r)
            if done:
                del state["trade"]
                break
        tr = state.get("trade")
        if tr and not tr.get("waiting"):               # طوارئ على السعر اللحظي بدون انتظار الشمعة
            msgs, rows = [], []
            if _hard_stop(tr, ns.price, ns.now, ns.price, msgs, rows):
                out += msgs
                publish(snapshot(tr, True))
                for r in rows:
                    _log(r)
                del state["trade"]
        return out
    bar = ns.closed[-1]
    now = ns.now.timestamp()
    if not c or now - (bar.t.timestamp() + BAR) >= BAR or bar.t.timestamp() <= state.get("seen", 0):
        return out
    state["seen"] = bar.t.timestamp()
    if not entry_time(ns.now):
        return out
    last = state.setdefault("sig", {})
    for side, key in (("PUT", "top_c"), ("CALL", "top_p")):
        k = c.get("call_wall" if side == "PUT" else "put_wall")     # الجدار الأساسي فقط
        if k is None or not swept(bar, k, side) or now - last.get(side, 0) < COOLDOWN:
            continue
        if (ns.price - (bar.h if side == "PUT" else bar.l)) * (-1 if side == "PUT" else 1) <= 0:
            continue                                             # السعر رجع تجاوز الذيل قبل ما نرسل
        tr = new_trade(side, k, bar, ns.closed, ns.price, c)
        if not tr["waiting"] and not reward_ok(tr["targets"], ns.price, tr["stop"]):
            continue                                             # الهدف الأول أقرب من الوقف
        last[side] = now
        state["trade"] = tr
        tr["since"] = int(bar.t.timestamp())
        if not tr["waiting"]:
            _log(_row(tr, "entry", ns.price, ns.now))
        publish(snapshot(tr))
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
                      line("جاما موجبة", [r for r in done if r.get("gamma") == "+"]),
                      line("جاما سالبة", [r for r in done if r.get("gamma") == "-"]),
                      line("كول", [r for r in done if r["side"] == "CALL"]),
                      line("بوت", [r for r in done if r["side"] == "PUT"])])
