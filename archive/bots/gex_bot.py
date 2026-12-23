"""بوت الجاما: يرسل تحديث جاما SPX (صيغتك + قراءة وربط بالمستويات) كل 10 دقايق.

إرسال فقط: ما يقرأ أوامر تيليجرام (الأمر "جاما" يرد عليه بوت النهار وبوت الليل).
يشتغل من الأحد 6 م إلى الجمعة 5:15 م بتوقيت نيويورك، ويعيد تشغيل نفسه من ملف gex-bot.yml.
متغيرات: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID (عدة معرّفات بفاصلة), GEX_INTERVAL_MIN (10), GEX_EXPIRY (اختياري)
"""
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import requests

import gex

NY = ZoneInfo("America/New_York")
TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CHATS = [c.strip() for c in os.getenv("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
INTERVAL = max(int(os.getenv("GEX_INTERVAL_MIN", "10")), 1) * 60
MAX_RUN = timedelta(minutes=335)
STATE = "gex_state.json"


def in_window(now):
    """مغلق من الجمعة 5:15 م إلى الأحد 6 م (نيويورك)."""
    d, t = now.weekday(), now.time()
    return not (d == 5 or (d == 4 and t >= dtime(17, 15)) or (d == 6 and t < dtime(18, 0)))


def send(text, chats=None):
    ok = False
    for cid in (chats or CHATS):
        try:
            r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                              data={"chat_id": cid, "text": text, "disable_web_page_preview": True}, timeout=20)
            ok = ok or r.ok
            if not r.ok:
                print("telegram:", cid, r.text[:200])
        except Exception as e:
            print("telegram error:", cid, type(e).__name__)
    return ok


def load():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(state):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)


def tick(state):
    now = datetime.now(NY)
    prev = state.get("last")
    if prev and time.time() - prev.get("sent", 0) > 3 * INTERVAL:
        prev = None                      # قديم: لا نقارن
    text, c = gex.report(now, prev)
    send(text)
    try:
        gex.publish(c, "cboe")           # للوحة الويب (فقط لو معه GITHUB_TOKEN)
    except Exception as e:
        print("publish:", type(e).__name__, e)
    state["last"] = {**gex.brief(c), "sent": time.time()}
    state["fails"] = 0
    save(state)


def main():
    if "--chain-check" in sys.argv:      # يطبع yes إذا لازم نكمل بتشغيلة جديدة
        now = datetime.now(NY)
        print("yes" if in_window(now) or in_window(now + timedelta(minutes=30)) else "no")
        return
    if not TOKEN or not CHATS:
        raise SystemExit("متغيرات بيئية ناقصة: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID")
    once = os.getenv("TEST_ONCE") == "1"
    now = datetime.now(NY)
    while not once and not in_window(now) and in_window(now + timedelta(minutes=30)):
        time.sleep(30)
        now = datetime.now(NY)
    if not once and not in_window(now):
        print("خارج وقت الجاما")
        return
    until = now + MAX_RUN
    state = load()
    next_t, last_alert = time.time(), 0.0
    while True:
        try:
            tick(state)
        except Exception as e:
            traceback.print_exc()
            state["fails"] = state.get("fails", 0) + 1
            if once or (time.time() - last_alert > 1800):     # تنبيه الخطأ لك أنت فقط وكل نصف ساعة
                last_alert = time.time()
                send(f"{gex.SYSTEM_TAG}\n⚠️ تعذر تحديث الجاما: {type(e).__name__}: {str(e)[:250]}", CHATS[:1])
            if once:
                raise SystemExit(1)
        if once:
            return
        next_t += INTERVAL
        if next_t < time.time():
            next_t = time.time() + 1
        wait = next_t - time.time()
        if datetime.now(NY) + timedelta(seconds=wait) >= until or not in_window(datetime.now(NY) + timedelta(seconds=wait)):
            return
        time.sleep(max(wait, 0))


if __name__ == "__main__":
    main()
