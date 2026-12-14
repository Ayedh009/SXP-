import base64
import json
import os
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import clock

GEMINI_KEY = os.environ["GEMINI_API_KEY"].strip()
BOT_TOKEN = os.environ["AI_BOT_TOKEN"].strip()
CHATS = [c.strip() for c in os.environ["AI_CHAT_ID"].split(",") if c.strip()]
MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
EVERY_MINUTES = 15
# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
SYSTEM_TAG = "🟣 نظام المحلل الذكي"
MANUAL = os.environ.get("MANUAL") == "true"
NY = ZoneInfo("America/New_York")
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"
STATE_FILE = "ai_state.json"

PERSONA = """أنت محلل فني محترف تقرأ الشارت كما يقرؤه متداول خبير، وتستخدم حكمك الخاص.
حلل: الاتجاه لكل فريم، هيكل السوق (BOS و CHoCH)، أماكن تركز السيولة وما سُحب منها،
الدعوم والمقاومات، خطوط الترند، مناطق العرض والطلب و OB و FVG، سلوك الشموع الأخيرة والزخم.
كن صادقا: إذا لم توجد فرصة واضحة فالقرار WAIT. لا تخترع أرقاما غير موجودة في المعطيات.
اكتب كل النصوص بالعربية وباختصار."""


def now_ny():
    return datetime.now(NY)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)


def send(text, chat=None):
    text += clock.footer()
    for c in [chat] if chat else CHATS:
        size = 4000 - len(SYSTEM_TAG) - 1
        for i in range(0, len(text), size):
            try:
                r = requests.post(f"{TG}/sendMessage", json={"chat_id": c, "text": f"{SYSTEM_TAG}\n{text[i:i + size]}"}, timeout=30)
                if not r.ok:
                    print("telegram send failed", r.status_code)
            except requests.RequestException as e:
                print("telegram send error", type(e).__name__)


def candles(symbol, interval, span):
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
        params={"interval": interval, "range": span},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(res.get("timestamp", [])):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        out.append({"t": datetime.fromtimestamp(ts, NY), "o": o, "h": h, "l": l, "c": c,
                    "v": q["volume"][i] or 0})
    if interval == "5m" and out:
        clock.note(symbol, out[-1]["t"].timestamp(),
                   res.get("meta", {}).get("regularMarketTime") or out[-1]["t"].timestamp())
    return out


def closed_only(rows, minutes):
    now = now_ny()
    out = []
    for r in rows:
        end = r["t"] + timedelta(minutes=minutes)
        end = min(end, r["t"].replace(hour=16, minute=0, second=0))
        if end <= now:
            out.append(r)
    return out


def to_4h(rows):
    groups = {}
    for r in rows:
        key = (r["t"].date(), 0 if r["t"].hour * 60 + r["t"].minute < 13 * 60 + 30 else 1)
        g = groups.get(key)
        if g is None:
            groups[key] = dict(r)
        else:
            g["h"] = max(g["h"], r["h"])
            g["l"] = min(g["l"], r["l"])
            g["c"] = r["c"]
            g["v"] += r["v"]
    return list(groups.values())


def table(rows, count, volume=None):
    lines = []
    for r in rows[-count:]:
        line = f"{r['t']:%m-%d %H:%M},{r['o']:.1f},{r['h']:.1f},{r['l']:.1f},{r['c']:.1f}"
        if volume is not None:
            line += f",{volume.get(r['t'], 0)}"
        lines.append(line)
    return "\n".join(lines)


def market_data():
    five = closed_only(candles("%5EGSPC", "5m", "5d"), 5)
    fifteen = closed_only(candles("%5EGSPC", "15m", "10d"), 15)
    hour = closed_only(candles("%5EGSPC", "60m", "3mo"), 60)
    day = candles("%5EGSPC", "1d", "6mo")
    now = now_ny()
    if day and day[-1]["t"].date() == now.date() and now.hour < 16:
        day = day[:-1]
    spy = {r["t"]: r["v"] for r in candles("SPY", "5m", "5d")}
    vix = candles("%5EVIX", "5m", "1d")
    text = (
        "المؤشر: SPX. الأعمدة: الوقت (نيويورك)، فتح، أعلى، أدنى، إغلاق. للتاريخ اليومي تجاهل الساعة.\n"
        f"\n[يومي]\n{table(day, 60)}\n\n[4 ساعات]\n{table(to_4h(hour), 40)}"
        f"\n\n[ساعة]\n{table(hour, 50)}\n\n[15 دقيقة]\n{table(fifteen, 60)}"
        f"\n\n[5 دقائق، والعمود الأخير حجم تداول SPY]\n{table(five, 90, spy)}"
    )
    if vix:
        text += f"\n\nVIX الآن: {vix[-1]['c']:.2f}"
    return text, five


def ask_gemini(parts):
    body = {
        "systemInstruction": {"parts": [{"text": PERSONA}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    error = "لا يوجد رد"
    for model in MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": GEMINI_KEY},
                json=body,
                timeout=90,
            )
            if r.status_code == 429:
                error = "انتهى حد Gemini المجاني مؤقتا"
                continue
            if not r.ok:
                error = f"خطأ Gemini رقم {r.status_code}"
                continue
            raw = r.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in raw if not p.get("thought"))
            data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            return data
        except Exception as e:
            error = f"تعذر التحليل ({type(e).__name__})"
    raise RuntimeError(error)


SHAPE = """أعد JSON فقط بهذه المفاتيح:
{"symbol": "", "price": 0, "trends": "اتجاه كل فريم", "structure": "", "liquidity": "",
"supports": [0], "resistances": [0], "trendlines": "", "candles": "",
"decision": "CALL أو PUT أو WAIT", "stop": 0, "target1": 0, "target2": 0, "strength": 0,
"reason": "", "against": "ما يضعف الصفقة", "call_if": 0, "put_if": 0}
القرار CALL أو PUT يعني الدخول الآن بالسعر الحالي. إن كان الدخول يحتاج انتظار مستوى فالقرار WAIT.
call_if سعر اختراق يفعل CALL و put_if سعر كسر يفعل PUT. strength من 1 إلى 10."""


def number(value):
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return 0.0


def check(a, price):
    """يلغي الصفقة إذا كانت أرقام الوقف أو الأهداف غير منطقية."""
    d = str(a.get("decision", "WAIT")).upper()
    if d not in ("CALL", "PUT"):
        d = "WAIT"
    stop, t1, t2 = (number(a.get(k)) for k in ("stop", "target1", "target2"))
    if d == "CALL" and not (0 < stop < price < t1 <= t2):
        d = "WAIT"
    if d == "PUT" and not (stop > price > t1 >= t2 > 0):
        d = "WAIT"
    a["decision"] = d
    return a


def levels(values):
    if not isinstance(values, list):
        values = [values]
    return " | ".join(f"{number(v):,.1f}" for v in values if number(v) > 0) or "-"


def render(a, price, stamp, title):
    d = a["decision"]
    head = {"CALL": "🟢 CALL", "PUT": "🔴 PUT", "WAIT": "🟡 انتظر"}[d]
    lines = [
        f"🤖 {title}",
        f"{a.get('symbol') or 'SPX'}  {price:,.1f}",
        stamp,
        "",
        f"القرار: {head}   القوة: {a.get('strength', '-')}/10",
    ]
    if d == "WAIT":
        if number(a.get("call_if")):
            lines.append(f"CALL إذا أغلق فوق {number(a['call_if']):,.1f}")
        if number(a.get("put_if")):
            lines.append(f"PUT إذا أغلق تحت {number(a['put_if']):,.1f}")
    else:
        lines += [
            f"الدخول: {price:,.1f}",
            f"الوقف: {number(a['stop']):,.1f}",
            f"هدف 1: {number(a['target1']):,.1f}",
            f"هدف 2: {number(a['target2']):,.1f}",
        ]
    lines += [
        "",
        f"📈 الاتجاه: {a.get('trends', '-')}",
        f"🧱 الهيكل: {a.get('structure', '-')}",
        f"💧 السيولة: {a.get('liquidity', '-')}",
        f"🟩 الدعوم: {levels(a.get('supports', []))}",
        f"🟥 المقاومات: {levels(a.get('resistances', []))}",
        f"📐 الترند: {a.get('trendlines', '-')}",
        f"🕯 الشموع: {a.get('candles', '-')}",
        "",
        f"السبب: {a.get('reason', '-')}",
        f"⚠️ ضد الصفقة: {a.get('against', '-')}",
    ]
    return "\n".join(lines)


def analyze(state, title, live):
    data, five = market_data()
    if not five:
        raise RuntimeError("لا توجد بيانات من Yahoo")
    last = five[-1]
    previous = state.get("last_view", "")
    prompt = f"{data}\n\nتحليلك السابق (للمقارنة فقط): {previous}\n\n{SHAPE}"
    a = check(ask_gemini([{"text": prompt}]), last["c"])
    a["symbol"] = "SPX"
    close_time = last["t"] + timedelta(minutes=5)
    stamp = f"شمعة {close_time:%m-%d %H:%M} نيويورك | أرسل {now_ny():%H:%M}"
    send(render(a, last["c"], stamp, title))
    state["last_view"] = json.dumps(
        {k: a.get(k) for k in ("decision", "trends", "call_if", "put_if")}, ensure_ascii=False)
    state["call_if"] = number(a.get("call_if"))
    state["put_if"] = number(a.get("put_if"))
    state["price"] = last["c"]
    if live and a["decision"] != "WAIT":
        trades = state.setdefault("trades", [])
        if not any(t["status"] == "open" and t["side"] == a["decision"] for t in trades):
            trades.append({"side": a["decision"], "entry": last["c"], "stop": number(a["stop"]),
                           "target": number(a["target1"]), "time": close_time.isoformat(),
                           "status": "open"})


def update_trades(state, five):
    for t in state.get("trades", []):
        if t["status"] != "open":
            continue
        start = datetime.fromisoformat(t["time"])
        call = t["side"] == "CALL"
        for r in five:
            if r["t"] < start:
                continue
            hit_stop = r["l"] <= t["stop"] if call else r["h"] >= t["stop"]
            hit_target = r["h"] >= t["target"] if call else r["l"] <= t["target"]
            if hit_stop or hit_target:
                t["status"] = "stop" if hit_stop else "target"
                t["exit"] = t["stop"] if hit_stop else t["target"]
                mark = "❌ ضرب الوقف" if hit_stop else "✅ وصل الهدف 1"
                send(f"{mark}: {t['side']} من {t['entry']:,.1f} عند {t['exit']:,.1f}")
                break


def daily_report(state, five):
    trades = state.get("trades", [])
    for t in trades:
        if t["status"] == "open":
            t["status"], t["exit"] = "close", five[-1]["c"]
    wins = sum(t["status"] == "target" for t in trades)
    losses = sum(t["status"] == "stop" for t in trades)
    points = sum((t["exit"] - t["entry"]) * (1 if t["side"] == "CALL" else -1) for t in trades)
    history = state.setdefault("history", {"wins": 0, "losses": 0, "points": 0.0})
    history["wins"] += wins
    history["losses"] += losses
    history["points"] += points
    send(
        f"📊 نتائج اليوم\nالصفقات: {len(trades)}\nوصلت الهدف: {wins}\nضربت الوقف: {losses}\n"
        f"أغلقت مع الإغلاق: {len(trades) - wins - losses}\nالنقاط: {points:+.1f}\n\n"
        f"الإجمالي منذ البداية: {history['wins']} هدف، {history['losses']} وقف، "
        f"{history['points']:+.1f} نقطة"
    )


def photo_reply(message):
    chat = str(message["chat"]["id"])
    file_id = message["photo"][-1]["file_id"]
    info = requests.get(f"{TG}/getFile", params={"file_id": file_id}, timeout=30).json()
    path = info["result"]["file_path"]
    image = requests.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{path}", timeout=60).content
    note = message.get("caption", "")
    prompt = ("حلل الشارت في الصورة بما فيه من خطوط ومناطق مرسومة. اقرأ الرمز والسعر والفريم من الصورة. "
              f"ملاحظة المتداول: {note}\n\n{SHAPE}")
    a = ask_gemini([
        {"text": prompt},
        {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image).decode()}},
    ])
    price = number(a.get("price"))
    a = check(a, price)
    send(render(a, price, "من الصورة المرسلة", "تحليل الصورة"), chat)


def handle_messages(state):
    r = requests.get(f"{TG}/getUpdates", params={"offset": state.get("offset", 0), "timeout": 10},
                     timeout=30)
    for u in r.json().get("result", []):
        state["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        chat = str(m.get("chat", {}).get("id", ""))
        if chat not in CHATS or time.time() - m.get("date", 0) > 900:
            continue
        try:
            if "photo" in m:
                send("⏳ أحلل الصورة...", chat)
                photo_reply(m)
            elif m.get("text", "").startswith("/analyze"):
                analyze(state, "تحليل بطلبك", live=False)
        except Exception as e:
            reason = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            send(f"⚠️ {reason}", chat)


def market_step(state):
    now = now_ny()
    minutes = now.hour * 60 + now.minute
    if now.weekday() > 4 or not 9 * 60 + 35 <= minutes <= 16 * 60 + 10:
        return
    slot = f"{now:%Y-%m-%d} {minutes // 5}"
    if state.get("slot") == slot or (now.minute % 5 == 0 and now.second < 40):
        return
    state["slot"] = slot
    five = closed_only(candles("%5EGSPC", "5m", "1d"), 5)
    if not five or five[-1]["t"].date() != now.date():
        return
    today = f"{now:%Y-%m-%d}"
    if state.get("day") != today:
        state.update(day=today, trades=[], call_if=0, put_if=0, last_view="", quarter="")
    update_trades(state, five)
    if minutes >= 16 * 60:
        if state.get("reported") != today and five[-1]["t"].hour == 15 and five[-1]["t"].minute == 55:
            daily_report(state, five)
            state["reported"] = today
        return
    price, before = five[-1]["c"], state.get("price", 0)
    broke_up = state.get("call_if", 0) and before <= state["call_if"] < price
    broke_down = state.get("put_if", 0) and before >= state["put_if"] > price
    quarter = f"{today} {minutes // EVERY_MINUTES}"
    if broke_up or broke_down:
        state["quarter"] = quarter
        analyze(state, "تنبيه فوري: كسر مستوى مهم", live=True)
    elif minutes >= 9 * 60 + 45 and state.get("quarter") != quarter:
        state["quarter"] = quarter
        analyze(state, "التحليل الدوري", live=True)


def main():
    state = load_state()
    start = time.time()
    limit = 60 * 60 if MANUAL else 340 * 60
    last_error = ""
    if MANUAL:
        send("✅ المحلل يعمل الآن (تشغيل تجريبي لمدة ساعة). أرسل صورة شارت أو اكتب /analyze")
        try:
            analyze(state, "تحليل تجريبي (آخر بيانات متوفرة)", live=False)
        except Exception as e:
            send(f"⚠️ {e if isinstance(e, RuntimeError) else type(e).__name__}")
    while time.time() - start < limit:
        now = now_ny()
        if not MANUAL and (now.hour, now.minute) >= (16, 20):
            break
        for step in (handle_messages, market_step):
            try:
                step(state)
                if step is market_step:
                    last_error = ""
            except Exception as e:
                reason = str(e) if isinstance(e, RuntimeError) else type(e).__name__
                print("error:", reason)
                if step is market_step and reason != last_error:
                    send(f"⚠️ مشكلة في المحلل: {reason}")
                    last_error = reason
        save_state(state)
        time.sleep(5)


if __name__ == "__main__":
    main()
