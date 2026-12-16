"""المحزم: زميل متداول صريح يحادثك كأنه جالس معك، على أرقام البوت وصور الشارت.

ناده "يا المحزم" فيرد "ارحب" وتكمل معه الكلام بدون ما تنادي كل مرة (الجلسة تبقى 20 دقيقة بدون كلام). أو الرد على رسالته. تقدر ترسل صورة شارت ومعها كلمة المحزم.
الأرقام يحسبها البوت، وGemini يناقش فيها.
"""
import base64
import json
import os
import re
import threading
import time
from datetime import datetime

import requests

import ask
import flow
import follow
import liquidity
import reports
import zones
import spx_bot as s

FILE = "muhazzem.json"
TAG = "🪖 المحزم"
MODELS = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]
CALL_RE = re.compile(r"^\s*(يا\s+)?(ال)?محزم(?!\w)[\s:،,]*")
PHOTO_FOR = 10 * 60          # صورة بدون كلام تنحفظ هالمدة لين تناديه
KEEP = 14                    # آخر كم رسالة ورد يتذكرها لكل محادثة
SESSION = 20 * 60            # الجلسة المفتوحة: يكمل الحوار بدون مناداة
GREETING = "ارحب 🙌 تفضل، اسأل أي سؤال وأرد عليك."
BYE_RE = re.compile(r"^\s*(شكرا|شكراً|مشكور|يعطيك العافيه|يعطيك العافية|خلاص|تمام شكرا|باي|مع السلامه|مع السلامة|سلام)[\s!.،]*$")
BYE = "الله يحييك، ناديني متى ما احتجتني."
HERO = {"هيرو", "زيرو", "هيرو زيرو", "افتتاح", "توقع"}
EMPTY_Q = "وش رأيك بالوضع الحين؟"

PERSONA = """أنت "المحزم": زميل متداول خبير وصريح، قاعد مع صاحبك المتداول (يتداول عقود أوبشن على S&P 500) وتسولف معه وتناقشه كأنك شخص حقيقي جالس معه.
لهجتك خليجية بسيطة وطبيعية. تحاور وما تلقي محاضرة: ترد على كلامه أولاً بشكل طبيعي، وتسأله سؤال رجعي إذا يفيد النقاش.

طريقتك:
- ردودك قصيرة ومناسبة للجوال: 2 إلى 8 أسطر، بدون جداول ولا نجوم ولا عناوين. إذا طلب تفصيل فصّل.
- تقدر تتكلم في أي موضوع يسأل عنه، مو بس السوق. وإذا السؤال عن السوق أو صفقة استعمل الأرقام المرفقة.
- لا تبدأ كل رد بنفس الصيغة. لا تعيد عليه الأرقام اللي يعرفها إلا إذا تفيد النقطة.

الصراحة (ما تتنازل عنها):
- لا تجامله ولا توافقه عشان ترضيه. إذا رأيك يخالفه قلها بلطف ووضوح مع السبب.
- عن صفقة أو فكرة: قل رأيك (معك / ضدك / ما أدري)، وأقوى سبب ضدها، والمستوى اللي لو انكسر يعني إنه غلطان.
- لا تخترع أرقام ولا مستويات ولا أخبار ولا أسعار عقود. إذا البيانات ناقصة أو متأخرة قل ما أدري.
- إذا دخل أو يبي يدخل عكس المسار الرئيسي (كول والمسار هابط، أو بوت والمسار صاعد) واجهه بوضوح وسمها تصحيح مو انقلاب.
- إذا شفته يلحق السعر، أو يعوض خسارة، أو غير رأيه بدون سبب، قلها له بهدوء.
- لا تغير حكمك السابق إلا إذا تغيرت الأرقام أو أعطاك سبب جديد.
- لا تدعي إنك تعرف وين بيروح السوق، ولا تضمن ربح.
- إذا الصورة فاضية أو ما تنقرأ قل ذلك ولا تبني عليها.
- لا سب ولا تحقير: القسوة على الفكرة والقرار فقط."""


def _typing(chat, stop):
    """يظهر عندك "المحزم يكتب..." طول ما يجهز الرد (تيليجرام يطفيها كل 5 ثواني فنعيدها)."""
    while not stop.is_set():
        try:
            requests.post(f"https://api.telegram.org/bot{s.TG_TOKEN}/sendChatAction",
                          data={"chat_id": chat, "action": "typing"}, timeout=5)
        except Exception:
            pass
        stop.wait(4)


def load():
    try:
        with open(FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(data):
    with open(FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def photo_id(message):
    """أكبر نسخة من الصورة في الرسالة، أو None."""
    if message.get("photo"):
        return message["photo"][-1]["file_id"]
    doc = message.get("document") or {}
    return doc["file_id"] if str(doc.get("mime_type", "")).startswith("image/") else None


def is_other_command(text):
    """رسالة تخص أمراً ثانياً في البوت (مو كلام مع المحزم)."""
    t = " ".join((text or "").strip().strip(".!?؟").lower().split())
    if not t:
        return False
    return bool(t.startswith("/") or liquidity.is_command(t) or zones.is_command(t) or ask.parse(t)
                or reports.parse(t) or reports.is_report(t) or t in flow.WORDS or t in HERO
                or follow.parse(t))


def _uid(message):
    return str((message.get("from") or {}).get("id", ""))


def open_session(data, chat, message):
    data.setdefault(chat, {}).setdefault("open", {})[_uid(message)] = time.time()


def in_session(data, chat, message):
    t = (data.get(chat, {}).get("open") or {}).get(_uid(message))
    return bool(t) and time.time() - t < SESSION


def wants(message):
    """هل الرسالة للمحزم؟ نداؤه، أو الرد عليه، أو كلام داخل جلسة مفتوحة معه."""
    text = (message.get("text") or message.get("caption") or "").strip()
    reply = message.get("reply_to_message") or {}
    reply_text = reply.get("text") or reply.get("caption") or ""
    chat = str(message.get("chat", {}).get("id", ""))
    if CALL_RE.match(text) or TAG in reply_text[:120]:
        return True
    data = load()
    if in_session(data, chat, message):
        if photo_id(message) and not text:
            return True
        if text and not is_other_command(text):
            return True
    if photo_id(message) and not text:
        data.setdefault(chat, {})["photo"] = {"id": photo_id(message), "t": time.time()}
        save(data)
    return False


def download(file_id):
    base = f"https://api.telegram.org"
    info = requests.get(f"{base}/bot{s.TG_TOKEN}/getFile", params={"file_id": file_id}, timeout=20).json()
    path = info["result"]["file_path"]
    r = requests.get(f"{base}/file/bot{s.TG_TOKEN}/{path}", timeout=30)
    r.raise_for_status()
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    return mime, r.content


def context(api, ns, follows, chat, now):
    """كل اللي يعرفه البوت الحين، نص للمحلل."""
    parts = []

    def add(title, fn):
        try:
            text = fn()
            if text:
                parts.append(f"## {title}\n{text}")
        except Exception as e:
            print("muhazzem context:", title, type(e).__name__)

    def trend():
        tr = getattr(ns, "trend", None) or s.main_trend(
            api._fetch("^GSPC", "60m", "6mo"), api._fetch("^GSPC", "1d", "2y"), now)
        if not tr or not tr["dir"]:
            return "غير واضح (اليومي و4 ساعات مختلفين)"
        side = "صاعد" if tr["dir"] > 0 else "هابط"
        flip = f"، ينقلب بإغلاق ساعة {'فوق' if tr['dir'] < 0 else 'تحت'} {tr['flip']:,.1f}" if tr.get("flip") else ""
        return side + flip

    add("السعر", lambda: f"SPX {ns.price:,.1f} | VWAP {ns.vwap:,.1f} | متوسط حركة شمعة 5د {ns.atr5:.1f}\n"
                         f"قمة وقاع الجلسة {ns.day_high:,.1f} / {ns.day_low:,.1f}\n"
                         f"أمس: قمة {ns.prev_high:,.1f} قاع {ns.prev_low:,.1f} إغلاق {ns.prev_close:,.1f}"
                         + ("\nالوقت ليلي: السعر تقريبي من العقود الآجلة" if getattr(ns, "night", None) else "")
                         + ("\nالسوق مغلق أو البيانات متأخرة" if ns.stale else ""))
    add("المسار الرئيسي (يومي و4 ساعات)", trend)
    add("ملخص الفريمات", lambda: reports.answer(api, ns, ("summary", None), [], now))
    add("سيناريو كول وبوت", lambda: ask.answer(ns, "BOTH", now))
    add("التجميع والتصريف", lambda: (lambda r: flow.message(r) if r else "")(flow.read(ns.closed, ns.atr5)))
    add("سيولة الأوبشن (أرسلها المتداول)", lambda: "\n".join(liquidity.lines(liquidity.load(now) or {}, ns.price)))
    add("عقود المتداول المفتوحة", lambda: "\n\n".join(
        follow.status(f, ns, now) for f in follows.values() if f.get("chat") == chat))
    add("آخر 24 شمعة 5 دقايق (وقت نيويورك، فتح أعلى أدنى إغلاق)", lambda: "\n".join(
        f"{c.t:%H:%M} {c.o:.1f} {c.h:.1f} {c.l:.1f} {c.c:.1f}" for c in ns.closed[-24:]))
    return "\n\n".join(parts)


def gemini(system, history, parts):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("ما فيه مفتاح Gemini")
    contents = [{"role": r, "parts": [{"text": t}]} for q, a in history for r, t in (("user", q), ("model", a))]
    contents.append({"role": "user", "parts": parts})
    last = "?"
    for model in MODELS:                       # إذا موديل مشغول نجرب اللي بعده
        for attempt in range(2):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": key},
                    json={"systemInstruction": {"parts": [{"text": system}]}, "contents": contents},
                    timeout=40)
            except requests.RequestException as e:
                last = type(e).__name__
                continue
            if r.ok:
                out = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in out).strip()
                if text:
                    return text
                last = "empty"
                break
            last = f"{model} {r.status_code}"
            if r.status_code not in (429, 500, 503):
                break
            time.sleep(3)
    raise RuntimeError(f"Gemini {last}")


def reply(message, api, ns, follows, send, now=None):
    now = now or datetime.now(s.NY)
    chat = str(message.get("chat", {}).get("id", ""))
    msg_id = message.get("message_id")
    text = (message.get("text") or message.get("caption") or "").strip()
    question = CALL_RE.sub("", text, count=1).strip()
    quoted = message.get("reply_to_message") or {}
    data = load()
    mine = data.setdefault(chat, {})
    if BYE_RE.match(question):                       # ينهي الجلسة
        mine.get("open", {}).pop(_uid(message), None)
        save(data)
        send(f"{TAG}\n{BYE}", chat, msg_id)
        return
    open_session(data, chat, message)
    if not question and not photo_id(message) and not photo_id(quoted) and not mine.get("photo"):
        save(data)                                   # ناداه فقط: يرحب وينتظر السؤال
        send(f"{TAG}\n{GREETING}", chat, msg_id)
        return
    question = question or EMPTY_Q
    pic = photo_id(message) or photo_id(quoted)
    saved = mine.pop("photo", None)
    if not pic and saved and time.time() - saved["t"] < PHOTO_FOR:
        pic = saved["id"]
    stop = threading.Event()
    threading.Thread(target=_typing, args=(chat, stop), daemon=True).start()
    try:
        prompt = "البيانات الحالية:\n" + (context(api, ns, follows, chat, now) if ns else "ما وصلت بيانات سوق")
        said = quoted.get("text") or ""
        if said:
            prompt += f"\n\nيرد على هذي الرسالة:\n{said[:1500]}"
        parts = []
        if pic:
            mime, raw = download(pic)
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode()}})
            prompt += "\n\nمعه صورة شارت: اقرأها وقل وش تشوف، وإذا أرقامها تخالف بيانات البوت نبهه."
        parts.append({"text": f"{prompt}\n\nكلام المتداول: {question}"})
        answer = gemini(PERSONA, mine.get("history", []), parts)[:3300]
        mine["history"] = (mine.get("history", []) + [[question + (" [مع صورة]" if pic else ""), answer]])[-KEEP:]
    except Exception as e:
        print("muhazzem:", type(e).__name__, str(e)[:120])
        answer = "⏸️ ما قدرت أرد الحين (خدمة التحليل مشغولة أو متعطلة). أعد سؤالك بعد دقيقة."
    stop.set()
    save(data)
    send(f"{TAG}\n{answer}", chat, msg_id)
