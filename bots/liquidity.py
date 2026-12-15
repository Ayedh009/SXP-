"""سيولة اليوم: ترسل كلمة "السيولة" وتحتها أعلى 3 كول وأعلى 3 بوت حسب الحجم.

مثال:
  السيولة
  كول 7100 7120 7150
  بوت 7000 6980 6950
بدون كلمتي كول وبوت: أول ثلاثة أرقام كول والباقي بوت.
"""
import json
import re
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

FILE = "liquidity.json"
NY = ZoneInfo("America/New_York")
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
HEAD = re.compile(r"^\s*(ال)?سيول[ةه](?![\w])[\s:：\-]*")
EXAMPLE = "السيولة\nكول 7100 7120 7150\nبوت 7000 6980 6950"


def is_command(text):
    return bool(HEAD.match(text or ""))


def session_date(now):
    """بعد إغلاق السوق تنحسب على يوم التداول التالي."""
    d = now.date() + timedelta(days=1 if now.time() >= dtime(16, 0) else 0)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def parse(text, price):
    """يرجع (كول، بوت). الأرقام البعيدة عن السعر (مثل الحجم) تتجاهل."""
    body = HEAD.sub("", text.translate(DIGITS).lower(), count=1)
    body = re.sub(r"(?<!\d)(\d{1,3}),(\d{3})(?!\d)", r"\1\2", body)    # 7,100
    body = re.sub(r"\d+(\.\d+)? ?[km](?![a-z])", " ", body)           # 12.5k حجم
    found, side = {"CALL": [], "PUT": [], None: []}, None
    for tok in re.findall(r"كول|بوت|calls?|puts?|\d+(?:\.\d+)?", body):
        if tok[0].isdigit():
            v = float(tok)
            if abs(v - price) <= 600 and v % 5 == 0 and int(v) not in found[side]:
                found[side].append(int(v))
        else:
            side = "CALL" if tok == "كول" or tok.startswith("call") else "PUT"
    calls, puts, bare = found["CALL"], found["PUT"], found[None]
    if not calls and not puts:
        if len(bare) == 6:
            calls, puts = bare[:3], bare[3:]
        else:
            calls = [x for x in bare if x >= price]
            puts = [x for x in bare if x < price]
    return calls[:3], puts[:3]


def load(now=None):
    """سيولة جلسة اليوم، أو None."""
    try:
        with open(FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    now = now or datetime.now(NY)
    ok = data.get("date") in (str(now.date()), str(session_date(now)))
    return data if ok else None


def lines(data, price=None):
    out = []
    for name, key in (("🟢 كول", "calls"), ("🔴 بوت", "puts")):
        if data.get(key):
            rows = [f"{v} ({v - price:+.0f})" if price else str(v) for v in data[key]]
            out.append(f"{name}: " + " | ".join(rows))
    return out


def handle(text, price, now):
    """يحفظ الأرقام ويرجع نص الرد."""
    calls, puts = parse(text, price)
    if not calls and not puts:
        old = load(now)
        if old and not re.search(r"\d", text.translate(DIGITS)):
            return "\n".join([f"💧 السيولة المحفوظة ليوم {old['date']}:", *lines(old, price)])
        return "💧 ما لقيت استرايكات. أرسلها في رسالة وحدة كذا:\n\n" + EXAMPLE
    data = {"date": str(session_date(now)), "sent": now.isoformat(), "calls": calls, "puts": puts}
    with open(FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return "\n".join([f"💧 حفظت سيولة يوم {data['date']} (SPX الآن {price:,.0f})", *lines(data, price), "",
                      "تظهر في تنبيهات الإغلاق. إذا فيه رقم غلط أرسلها من جديد."])
