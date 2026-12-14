"""قراءة التجميع والتصريف من حركة السعر والفوليوم (تقدير، ما أحد يشوف أوامر صانع السوق).

الأوامر: صانع / تجميع / تصريف. ويرسل تلقائياً إذا تغيرت القراءة.
"""
import json
import os
from datetime import timedelta

WINDOW = 24            # ساعتين من شموع 5 دقايق
BASE = 48              # شموع قبلها لمعرفة القمة والقاع ومتوسط الفوليوم
COOLDOWN = 45 * 60
WORDS = {"صانع", "صانع السوق", "تجميع", "تصريف", "/flow"}
STATS_FILE = os.path.join(os.getenv("STATS_DIR", "stats"), "smart_money.json")
NAMES = {"ACC": "تجميع محتمل 🟢", "DIST": "تصريف محتمل 🔴", "UP": "صعود مدعوم 🟢",
         "DOWN": "هبوط مدعوم 🔴", "FLAT": "تذبذب بدون غلبة ⚪"}
BIAS = {"ACC": "CALL", "UP": "CALL", "DIST": "PUT", "DOWN": "PUT", "FLAT": None}


def read(bars, atr):
    """bars: شموع مغلقة لها فوليوم. يرجع القراءة أو None إذا البيانات ناقصة."""
    if len(bars) < WINDOW + BASE or atr <= 0:
        return None
    base, win = bars[-WINDOW - BASE:-WINDOW], bars[-WINDOW:]
    total = sum(c.v for c in win)
    avg = sum(c.v for c in base) / len(base)
    if total <= 0 or avg <= 0:
        return None
    score, why = 0, []

    cmf = sum(((c.c - c.l) - (c.h - c.c)) / (c.h - c.l) * c.v for c in win if c.h > c.l) / total
    if abs(cmf) >= 0.08:
        score += 1 if cmf > 0 else -1
        why.append("الإغلاقات قريبة من " + ("قمم الشموع (ضغط شراء)" if cmf > 0 else "قيعان الشموع (ضغط بيع)"))

    up = sum(c.v for c in win if c.c > c.o)
    down = sum(c.v for c in win if c.c < c.o)
    if up > 1.25 * down:
        score += 1
        why.append("فوليوم الشموع الخضراء أكبر من الحمراء")
    elif down > 1.25 * up:
        score -= 1
        why.append("فوليوم الشموع الحمراء أكبر من الخضراء")

    hi, lo = max(c.h for c in win), min(c.l for c in win)
    third = (hi - lo) / 3
    buy = sell = 0
    for c in win:
        rng = c.h - c.l
        if rng <= 0 or c.v < 1.3 * avg:
            continue
        if (min(c.o, c.c) - c.l) >= 0.5 * rng and c.l <= lo + third:
            buy += 1
        if (c.h - max(c.o, c.c)) >= 0.5 * rng and c.h >= hi - third:
            sell += 1
    if buy > sell:
        score += 1
        why.append("امتصاص بيع: ذيول سفلية بفوليوم عالي عند القاع")
    elif sell > buy:
        score -= 1
        why.append("امتصاص شراء: ذيول علوية بفوليوم عالي عند القمة")

    top, bottom = max(c.h for c in base), min(c.l for c in base)
    last = win[-1].c
    if min(c.l for c in win[-12:]) < bottom < last:
        score += 2
        why.append(f"سحب سيولة تحت {bottom:,.1f} ورجع فوقه")
    if max(c.h for c in win[-12:]) > top > last:
        score -= 2
        why.append(f"سحب سيولة فوق {top:,.1f} ورجع تحته")

    drift = (last - win[0].o) / atr
    if drift >= 3:
        phase = "DIST" if score <= -2 else "UP"
    elif drift <= -3:
        phase = "ACC" if score >= 2 else "DOWN"
    else:
        phase = "ACC" if score >= 2 else "DIST" if score <= -2 else "FLAT"
    return {"phase": phase, "score": score, "why": why, "hi": hi, "lo": lo, "price": last,
            "t": win[-1].t + timedelta(minutes=5)}


def tested(phase):
    """دقة هالقراءة في الاختبار (backtests/smart_money.py)."""
    try:
        with open(STATS_FILE, encoding="utf-8") as fh:
            st = json.load(fh)
        r = st["phases"][phase]
        warn = "\n⛔ مثل رمي العملة أو أقل، لا تدخل عليها لوحدها." if r["hit30"] < 55 else ""
        return (f"📊 بالاختبار ({st['days']} يوم): السعر مشى مع هالقراءة بعد 30 دقيقة "
                f"{r['hit30']:.0f}% من {r['n']} مرة{warn}")
    except (OSError, KeyError, ValueError):
        return "📊 دقة هالقراءة ما انقاست بعد."


def message(r):
    out = [f"🐋 قراءة السيولة — {r['t']:%H:%M} نيويورك", f"SPX {r['price']:,.1f}", "",
           f"الحالة: {NAMES[r['phase']]}"]
    out += [f"• {w}" for w in r["why"]] or ["• ما فيه علامة واضحة"]
    bias = BIAS[r["phase"]]
    out.append("")
    if bias == "CALL":
        out += [f"القراءة تميل للصعود. تتأكد بإغلاق 5د فوق {r['hi']:,.1f}", f"تلغى القراءة تحت {r['lo']:,.1f}"]
    elif bias == "PUT":
        out += [f"القراءة تميل للهبوط. تتأكد بإغلاق 5د تحت {r['lo']:,.1f}", f"تلغى القراءة فوق {r['hi']:,.1f}"]
    else:
        out.append(f"انتظر: خروج فوق {r['hi']:,.1f} أو تحت {r['lo']:,.1f}")
    if bias:
        out.append(tested(r["phase"]))
    out.append("⚠️ تقدير من السعر والفوليوم، مو رؤية لأوامر صانع السوق.")
    return "\n".join(out)


def watch(memo, r, now):
    """memo: قاموس محفوظ. يرجع True إذا تغيرت القراءة وتستاهل رسالة."""
    if not r or not BIAS[r["phase"]] or r["phase"] == memo.get("phase"):
        return False
    if now.timestamp() - memo.get("t", 0) < COOLDOWN:
        return False
    memo.update(phase=r["phase"], t=now.timestamp())
    return True
