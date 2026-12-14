import json, os, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

import clock as timing

# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
SYSTEM_TAG = "🟠 نظام Gemini للشارت"
MODEL = "gemini-flash-latest"
STATE_FILE = "state/gemini_chart.json"
NY = ZoneInfo("America/New_York")
TZ = ZoneInfo("America/Chicago")
MAX_PER_DAY = 50          # أقصى قراءات تلقائية في اليوم
ERRORS = (RuntimeError, requests.RequestException, KeyError, ValueError, TypeError, IndexError)


def market(manual):
    n = datetime.now(NY)
    mins = n.hour * 60 + n.minute
    if n.weekday() >= 5:
        return "BTC"
    if 9 * 60 + 35 <= mins <= 16 * 60 + 15:
        return "SPX"
    if 8 * 60 + 30 <= mins < 9 * 60 + 35:
        return "ES"
    return "ES" if manual else None


def candles(name):
    now = time.time()
    if name == "BTC":
        r = requests.get("https://api.exchange.coinbase.com/products/BTC-USD/candles",
                         params={"granularity": 300}, headers={"User-Agent": "chart"}, timeout=30)
        r.raise_for_status()
        rows = [(t, o, h, l, c) for t, l, h, o, c, _ in r.json()]
    else:
        symbol = "%5EGSPC" if name == "SPX" else "ES=F"
        r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                         params={"interval": "5m", "range": "5d"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        rows = zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])
    out = sorted(x for x in rows if None not in x and x[0] + 300 <= now)
    if out:
        timing.PRIMARY = name
        timing.note(name, out[-1][0])
    return out


def clock(t):
    return f"{datetime.fromtimestamp(t, TZ):%m-%d %H:%M}"


def gemini(prompt):
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
        timeout=90)
    if not r.ok:
        raise RuntimeError(f"Gemini {r.status_code}")
    parts = r.json()["candidates"][0]["content"]["parts"]
    d = json.loads("".join(p.get("text", "") for p in parts))
    return d[0] if isinstance(d, list) else d


def send(text):
    for chat in os.environ["CHAT_ID"].split(","):
        r = requests.post(f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
                          data={"chat_id": chat.strip(), "text": timing.stamped(f"{SYSTEM_TAG}\n{text}")}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Telegram error {r.status_code}")


def score_text(s):
    n = s["ok"] + s["fail"]
    if not n:
        return "📋 سجل السيناريوهات: لسه ما فيه نتائج"
    return f"📋 سجل السيناريوهات: تحقق {s['ok']} من {n} ({s['ok'] / n:.0%})"


def follow(s, c):
    """يراقب مستويات آخر قراءة شمعة بشمعة ويحاسب السيناريو"""
    for t, o, h, l, cl in c:
        if t <= s["seen"]:
            continue
        s["seen"] = t
        p = s["pending"]
        if p:
            d = p["dir"]
            back = (cl - p["level"]) * d < 0
            hit = h >= p["goal"] if d == 1 else l <= p["goal"]
            result = "fail" if back else "ok" if hit else "none" if t - p["time"] > 7200 else None
            if result:
                if result != "none":
                    s[result] += 1
                word = {"ok": "تحقق ✅", "fail": "فشل ❌", "none": "انتهى وقته ⌛"}[result]
                send(f"{s['market']} | السيناريو {word}\n{p['text']}\n\n{score_text(s)}")
                s["history"].append(f"{p['text']} => {result}")
                s["history"] = s["history"][-30:]
                s["pending"] = None
        w = s["watch"]
        if not w or s["pending"]:
            continue
        r, sup = w["r"], w["s"]
        event = None  # (اتجاه، مستوى، هدف، وصف)
        if cl > r:
            event = (1, r, w["up"], f"أغلقت فوق المقاومة {r:,.0f} ← الهدف {w['up']:,.0f}")
        elif cl < sup:
            event = (-1, sup, w["down"], f"كسرت الدعم {sup:,.0f} ← الهدف {w['down']:,.0f}")
        elif h >= r:
            event = (-1, r, sup, f"رفض من المقاومة {r:,.0f} ← الهدف {sup:,.0f}")
        elif l <= sup:
            event = (1, sup, r, f"ارتداد من الدعم {sup:,.0f} ← الهدف {r:,.0f}")
        if event:
            d, level, goal, text = event
            s["pending"] = {"dir": d, "level": level, "goal": goal, "text": text, "time": t}
            s["watch"] = None
            s["touched"] = True
            # لو الهدف تحقق أو الإشارة فشلت قبل ما توصلك: ما تنرسل ولا تنحسب
            later = [x for x in c if x[0] > t]
            hit = (cl - goal) * d >= 0 or any((x[2] >= goal) if d == 1 else (x[3] <= goal) for x in later)
            back = any((x[4] - level) * d < 0 for x in later)
            if hit or back:
                s["pending"] = None
                why = "السعر وصل الهدف" if hit else "السعر رجع وكسر مستوى الإشارة"
                send(f"⏭️ {s['market']} | إشارة فاتت - لا تدخل\n{text}\n{why} قبل الإرسال\nشمعة {clock(t)} شيكاغو")
                continue
            side = "CALL 🟢" if d == 1 else "PUT 🔴"
            send(f"⚡ {s['market']} | {side}\n{text}\nآخر سعر {c[-1][4]:,.0f}\nشمعة {clock(t)} شيكاغو")


def analyse(s, c, plan):
    rows = "\n".join(f"{clock(t)},{o:.1f},{h:.1f},{l:.1f},{cl:.1f}" for t, o, h, l, cl in c[-150:])
    price = c[-1][4]
    prompt = f"""أنت محلل شارت محترف لـ {s['market']} على شموع 5 دقائق. حلل من البيانات فقط.
اقرأ الشموع، هيكل السوق وكسره، السيولة وسحبها، وحدد أقوى مقاومة فوق السعر وأقوى دعم تحته.
لا تخترع أخباراً. إذا السوق عرضي قل ذلك. السعر الحالي {price:.1f}

دروس من قراءاتك السابقة: {s['lessons'] or 'لا يوجد بعد'}

الشموع (وقت,فتح,أعلى,أدنى,إغلاق):
{rows}

أرجع JSON فقط:
state: وضع السوق بسطر
resistance: رقم أقوى مقاومة فوق السعر
up_target: رقم الهدف لو أغلقت فوقها
support: رقم أقوى دعم تحت السعر
down_target: رقم الهدف لو كسرته
candle: قراءة آخر شمعة وما الأرجح بعدها، سطرين
decision: CALL أو PUT أو WAIT
entry: شرط الدخول بسطر
stop: رقم (0 إذا WAIT)
target: رقم (0 إذا WAIT)"""
    a = gemini(prompt)
    r, sup = float(a["resistance"]), float(a["support"])
    up, down = float(a["up_target"]), float(a["down_target"])
    if not (down < sup < price < r < up and r - sup < price * 0.05):
        raise ValueError("levels")
    s["watch"] = {"r": r, "s": sup, "up": up, "down": down}
    text = (f"🤖 {s['market']} | {price:,.1f}\n{a.get('state', '')}\n\n"
            f"🧱 مقاومة قوية: {r:,.1f}\n🧱 دعم قوي: {sup:,.1f}\n\n"
            f"١) إغلاق فوق {r:,.1f} ← {up:,.1f}\n"
            f"   رفض منها ← {sup:,.1f}\n"
            f"٢) كسر {sup:,.1f} ← {down:,.1f}\n"
            f"   ارتداد منه ← {r:,.1f}\n\n"
            f"🕯️ {a.get('candle', '')}\n\n🎯 {a.get('decision')}: {a.get('entry', '')}")
    if a.get("decision") in ("CALL", "PUT"):
        text += f"\nالوقف: {a.get('stop')} | الهدف: {a.get('target')}"
    text += f"\n\n{score_text(s)}"
    send(text)

    if plan:  # مقارنة خطتك بعد التحليل المستقل
        v = gemini(f"""هذا تحليلك المستقل: {json.dumps(a, ensure_ascii=False)}
وهذه خطة المتداول: {plan}
قيّم خطته بصدق ولا تجامله. أرجع JSON فقط:
verdict: أوافق أو أخالف أو أوافق بشرط
reason: سببين أو ثلاثة
risk: أضعف نقطة في خطته
invalid: السعر الذي يلغي خطته""")
        send(f"🧾 خطتك: {plan}\n\nرأي Gemini: {v.get('verdict')}\n{v.get('reason')}\n\n"
             f"⚠️ {v.get('risk')}\n❌ تلغى عند: {v.get('invalid')}")


def learn(s):
    a = gemini(f"""هذه نتائج سيناريوهاتك (ok تحقق، fail فشل):
{chr(10).join(s['history'])}
الدروس السابقة: {s['lessons']}
اكتب حتى 5 دروس قصيرة لتحسين تحديد المستويات، فقط للأنماط المتكررة.
أرجع JSON فقط: lessons: نص""")
    s["lessons"] = str(a.get("lessons", ""))[:800]
    send(f"🔁 دفتر الدروس:\n{s['lessons']}")


def main():
    plan = os.environ.get("MY_PLAN", "").strip()[:600]
    manual = os.environ.get("MANUAL") == "workflow_dispatch"
    name = market(manual)
    s = {"market": "", "seen": 0, "slot": 0, "day": "", "calls": 0, "watch": None, "pending": None,
         "ok": 0, "fail": 0, "history": [], "lessons": "", "learned": "", "touched": False, "err": ""}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            s.update(json.load(f))
    today = datetime.now(NY).strftime("%Y-%m-%d")
    if s["day"] != today:
        s["day"], s["calls"] = today, 0
    try:
        if plan:  # خطتك تتقيم دايماً على SPX وما تغير متابعة البوت
            analyse(dict(s, market="SPX"), candles("SPX"), plan)
        elif name is None:  # بعد الإغلاق: مراجعة اليوم مرة واحدة
            if datetime.now(NY).hour >= 16 and s["learned"] != today and len(s["history"]) >= 5:
                s["learned"] = today
                learn(s)
        else:
            if s["market"] != name:  # تغير السوق: المستويات القديمة ما تنفع
                s.update(market=name, seen=0, slot=0, watch=None, pending=None, touched=False)
            c = candles(name)
            if not c or (name != "BTC" and time.time() - c[-1][0] > 3600 and not manual):
                print("no fresh data")
            else:
                if s["seen"] == 0:
                    s["seen"] = c[-1][0]
                follow(s, c)
                every = 3600 if name == "BTC" else 900
                slot = int((c[-1][0] + 300) // every)
                due = slot != s["slot"] or s["touched"]
                if manual or (due and s["calls"] < MAX_PER_DAY):
                    s["slot"], s["touched"] = slot, False
                    s["calls"] += 1
                    analyse(s, c, "")
    except ERRORS as e:
        msg = str(e) if isinstance(e, (RuntimeError, ValueError)) else type(e).__name__
        msg = msg.replace(os.environ.get("BOT_TOKEN") or "-", "***")
        print("error:", msg)
        if manual or s["err"] != today:
            s["err"] = today
            send(f"⚠️ محلل الشارت: تعذر التحليل ({msg[:100]})")
    with open(STATE_FILE, "w") as f:
        json.dump(s, f)


if __name__ == "__main__":
    main()
