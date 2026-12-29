"""رصد ما قبل الجلسة: رسالة وحدة 7:00 نيويورك بالاتجاه والأهداف والإلغاء، ونتيجتها ردّ عليها.

رصد للمتابعة وليس إشارة دخول. يشتغل من بوت الليل، والسجل في stats/premarket.csv.
"""
import os
from datetime import datetime, timedelta, time as dtime

import ask
import miniapp
import spx_bot as s

SEND_FROM, SEND_UNTIL = dtime(7, 0), dtime(8, 0)    # نيويورك
END_AT = dtime(8, 50)                                # بوت الليل يقفل 8:55
QUICK, TARGET, STOP = 7.5, 15.0, 7.5                 # بالنقاط
CSV_PATH = os.path.join(os.getenv("STATS_DIR", "stats"), "premarket.csv")
HEADER = ["date", "time_ny", "side", "strength", "price", "quick", "target", "stop",
          "quick_hit", "result", "end_price", "best"]
COMMANDS = ("رصد", "/premarket")


def is_command(text):
    return (text or "").strip() in COMMANDS


def direction(ns):
    """(CALL أو PUT، قوي أو ضعيف) من نفس عوامل الاتجاه اللحظي."""
    score = sum(x for _, x in ask.votes(ns))
    if score == 0:
        return ("CALL" if ns.price >= ns.vwap else "PUT"), "ضعيف"
    return ("CALL" if score > 0 else "PUT"), ("قوي" if ask.trend(ns) else "ضعيف")


def build(ns, now):
    side, strength = direction(ns)
    way = 1 if side == "CALL" else -1
    price = round(ns.price, 1)
    return {"date": f"{now:%Y-%m-%d}", "sent": now.isoformat(), "side": side, "strength": strength,
            "price": price, "quick": round(price + way * QUICK, 1), "target": round(price + way * TARGET, 1),
            "stop": round(price - way * STOP, 1), "quick_hit": False, "best": 0.0, "ids": {}, "result": ""}


def record():
    rows = s.csv_read(CSV_PATH)
    if not rows:
        return "📒 السجل: ما فيه رصد سابق، هذا أول واحد."
    quick = sum(r["quick_hit"] == "1" for r in rows)
    full = sum(r["result"] == "target" for r in rows)
    return f"📒 السجل: الهدف السريع {quick} من {len(rows)} | المتوقع {full} من {len(rows)}"


def head(m, title):
    side = "🟩 كول" if m["side"] == "CALL" else "🟥 بوت"
    return [f"{title} · SPX500", f"الاتجاه: {side} ({m['strength']})", f"السعر وقت الرصد: {m['price']:,.1f}"]


def signal_text(m):
    way = "تحت" if m["side"] == "CALL" else "فوق"
    return "\n".join(head(m, "🌙 رصد ما قبل الجلسة") + [
        f"⚡ الهدف السريع: {m['quick']:,.1f} (+{QUICK:g})",
        f"🎯 الهدف المتوقع: {m['target']:,.1f} (+{TARGET:g})",
        f"🛑 يُلغى {way} {m['stop']:,.1f}",
        record(),
        "ℹ️ رصد وليست إشارة دخول"])


def quick_text(m):
    return "\n".join([f"⚡ وصل الهدف السريع {m['quick']:,.1f} (+{QUICK:g})",
                      f"باقي المتوقع {m['target']:,.1f}"])


def result_text(m, end):
    best = f"أعلى ما وصل +{m['best']:.1f} نقطة"
    if m["result"] == "target":
        line = f"✅ ناجحة · وصل الهدف المتوقع {m['target']:,.1f}"
    elif m["result"] == "stop":
        line = (f"✅ ناجحة (الهدف السريع) · ثم رجع للوقف {m['stop']:,.1f}" if m["quick_hit"]
                else f"🛑 فاشلة · انتهى عند الوقف {m['stop']:,.1f}")
    else:
        move = (end - m["price"]) * (1 if m["side"] == "CALL" else -1)
        line = ("✅ ناجحة (الهدف السريع)" if m["quick_hit"] else "⌛ انتهى الوقت بدون هدف ولا وقف") \
            + f" · الإغلاق {end:,.1f} ({move:+.1f})"
    return "\n".join(head(m, "🌙 نتيجة رصد ما قبل الجلسة") + [f"{line} · {best}"])


def evaluate(m, bars, price, now):
    """يحدّث الرصد من الشموع اللي بدأت بعد الإرسال ومن السعر الحالي.
    يرجع "quick" أول ما يتحقق السريع، و"end" إذا انتهى، وإلا None. الوقف يُفحص أولاً."""
    sent = datetime.fromisoformat(m["sent"])
    way = 1 if m["side"] == "CALL" else -1
    had_quick = m["quick_hit"]
    spans = [(c.h, c.l) for c in bars if c.t >= sent] + [(price, price)]
    for high, low in spans:
        good, bad = (high, low) if way > 0 else (low, high)
        if way * (bad - m["stop"]) <= 0:
            m["result"] = "stop"
            break
        m["best"] = max(m["best"], way * (good - m["price"]))
        if way * (good - m["quick"]) >= 0:
            m["quick_hit"] = True
        if way * (good - m["target"]) >= 0:
            m["result"] = "target"
            break
    if not m["result"] and (now.time() >= END_AT or f"{now:%Y-%m-%d}" != m["date"]):
        m["result"] = "time"
    if m["result"]:
        return "end"
    return "quick" if m["quick_hit"] and not had_quick else None


def _send(m, text, reply=False):
    for chat in s.TG_CHATS:
        sent = s.tg_send(text, chat, reply_to=m["ids"].get(chat) if reply else None,
                         markup=miniapp.markup(chat))
        if sent and not reply:
            m["ids"][chat] = sent


def _log(m, end):
    s.csv_append(CSV_PATH, HEADER, [
        m["date"], m["sent"][11:16], m["side"], m["strength"], f"{m['price']:.1f}", f"{m['quick']:.1f}",
        f"{m['target']:.1f}", f"{m['stop']:.1f}", int(m["quick_hit"]), m["result"], f"{end:.1f}",
        f"{m['best']:.1f}"])


def tick(state, ns, now):
    """يُستدعى من حلقة بوت الليل. state يتحفظ بين التشغيلات."""
    if ns.stale:
        return
    m = state.get("premarket")
    if m and not m["result"]:
        if f"{now:%Y-%m-%d}" != m["date"]:          # ما انحسمت بوقتها (البوت وقف)
            m["result"] = "time"
            state["premarket"] = m
            return
        event = evaluate(m, ns.night, ns.price, now)
        if event == "end":
            _send(m, result_text(m, ns.price), reply=True)
            _log(m, ns.price)
        elif event == "quick":
            _send(m, quick_text(m), reply=True)
        return
    if now.weekday() > 4 or not SEND_FROM <= now.time() < SEND_UNTIL:
        return
    if m and m["date"] == f"{now:%Y-%m-%d}":
        return
    m = build(ns, now)
    _send(m, signal_text(m))
    if m["ids"]:
        state["premarket"] = m


def answer(state):
    m = state.get("premarket")
    if not m:
        return "ما فيه رصد للحين. يوصلك تلقائي 7:00 نيويورك.\n" + record()
    status = {"": "⏳ شغال", "target": "✅ وصل المتوقع", "stop": "🛑 ضرب الوقف", "time": "⌛ انتهى"}[m["result"]]
    return f"آخر رصد {m['date']}\n{signal_text(m)}\nالحالة: {status}"
