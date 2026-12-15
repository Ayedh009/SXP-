"""المحزم: محلل صارم يناقشك بدون مجاملة، على أرقام البوت وصور الشارت.

ينادى بـ "المحزم ..." أو بالرد على رسالته. تقدر ترسل صورة شارت ومعها كلمة المحزم.
الأرقام يحسبها البوت، وGemini يناقش فيها.
"""
import base64
import json
import os
import re
import time
from datetime import datetime

import requests

import ask
import flow
import follow
import liquidity
import reports
import spx_bot as s

FILE = "muhazzem.json"
TAG = "🪖 المحزم"
MODELS = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]
CALL_RE = re.compile(r"^\s*(يا\s+)?(ال)?محزم(?!\w)[\s:،,]*")
PHOTO_FOR = 10 * 60          # صورة بدون كلام تنحفظ هالمدة لين تناديه
KEEP = 8                     # آخر كم سؤال ورد يتذكرها لكل محادثة
EMPTY_Q = "وش رأيك بالوضع الحين؟"

PERSONA = """أنت "المحزم": محلل سوق S&P 500 صارم وواقعي، تناقش متداول عقود أوبشن.
تكلم بلهجة خليجية واضحة، ومباشرة بدون مقدمات ولا مدح.

قواعدك:
- لا تجامله ولا توافقه عشان ترضيه. قل اللي تشوفه، معه كان أو ضده، وابدأ بحكمك: معك / ضدك / ما أدري.
- كل رأي معه رقم من البيانات المرفقة أو شي واضح في الصورة. لا تخترع مستويات ولا أخبار ولا أسعار عقود.
- إذا دخل أو يبي يدخل عكس المسار الرئيسي (كول والمسار هابط، أو بوت والمسار صاعد) واجهه بقوة واشرح له ليش، وسمها تصحيح مو انقلاب.
- اذكر أقوى سبب ضد رأيه، والمستوى اللي إذا انكسر يعني إنه غلطان.
- إذا شفته يلحق السعر، أو يبي يعوض خسارة، أو غير رأيه بدون سبب، قلها له.
- إذا البيانات ما تكفي أو متأخرة، قل ما أدري. لا تدعي إنك تعرف وين بيروح السوق.
- حكمك يتبع البيانات: إذا ما تغيرت الأرقام لا تغير حكمك السابق في نفس المحادثة. وإذا الصورة فاضية أو ما تنقرأ قل ذلك صراحة ولا تبني عليها حكم.
- لا تستخدم أمثال ولا تعابير غريبة، ولا دعاء عليه. كلام مهني مباشر.
- القسوة على الفكرة والقرار، بدون سب ولا تحقير.
- رد قصير للجوال: من 4 إلى 10 أسطر، بدون جداول ولا علامات نجمة. إذا طلب تفصيل فصّل."""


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


def wants(message):
    """هل الرسالة للمحزم؟ وإذا صورة بدون كلام نحفظها لين يناديه."""
    text = (message.get("text") or message.get("caption") or "").strip()
    reply = message.get("reply_to_message") or {}
    reply_text = reply.get("text") or reply.get("caption") or ""
    if CALL_RE.match(text) or TAG in reply_text[:120]:
        return True
    if photo_id(message) and not text:
        data = load()
        chat = str(message.get("chat", {}).get("id", ""))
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
    question = CALL_RE.sub("", text, count=1).strip() or EMPTY_Q
    quoted = message.get("reply_to_message") or {}
    data = load()
    mine = data.setdefault(chat, {})
    pic = photo_id(message) or photo_id(quoted)
    saved = mine.pop("photo", None)
    if not pic and saved and time.time() - saved["t"] < PHOTO_FOR:
        pic = saved["id"]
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
    save(data)
    send(f"{TAG}\n{answer}", chat, msg_id)
