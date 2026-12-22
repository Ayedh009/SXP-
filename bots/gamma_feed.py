"""يقرأ الجاما من قناة تلجرام العامة (صفحتها على الويب، بدون ما يكون البوت عضو فيها).

كل دقيقة: يأخذ آخر رسالة "SPX Gamma Exposure Update" ويحفظها مثل رسالتك (تعتمدها الجدران والإشارات)،
ويحدّث اللوحة كل 5 دقايق أو لما يتغير جدار. لو القناة وقفت أكثر من 15 دقيقة يرجع البوت لبيانات CBOE.
  python bots/gamma_feed.py --check    يقرأ القناة مرة ويطبع النتيجة
"""
import html
import os
import re
import sys
import threading
import time
from datetime import datetime

import requests

import gex

CHANNEL = os.getenv("GAMMA_CHANNEL", "spotgammaraed").strip()
EVERY = 60                 # ثانية بين قراءتين
MAX_AGE = 10 * 60          # رسالة أقدم من 10 دقايق ما تعتبر حديثة
PUBLISH_EVERY = 5 * 60
LIVE = None                # السعر اللحظي، يحدّثه البوت
_state = {"id": 0, "published": 0.0, "walls": None}

_POST = re.compile(r'data-post="[^"/]+/(\d+)"')
_TEXT = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
_TIME = re.compile(r'<time[^>]*datetime="([^"]+)"')


def plain(fragment):
    s = re.sub(r"<br\s*/?>", "\n", fragment)
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def messages(page):
    """[(رقم الرسالة، وقتها، نصها)] من صفحة القناة، الأقدم أولاً."""
    marks = list(_POST.finditer(page))
    out = []
    for i, m in enumerate(marks):
        block = page[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(page)]
        text, when = _TEXT.search(block), _TIME.findall(block)
        if text and when:
            out.append((int(m.group(1)), datetime.fromisoformat(when[-1]), plain(text.group(1))))
    return out


def latest(page):
    """آخر رسالة جاما لـ SPX بالصفحة أو None."""
    for mid, when, text in reversed(messages(page)):
        if gex.is_user_message(text) and "spx gamma" in text.lower():
            return mid, when, text
    return None


def fetch():
    r = requests.get(f"https://t.me/s/{CHANNEL}", headers=gex.UA | {"Accept": "text/html"}, timeout=20)
    r.raise_for_status()
    return r.text


def read(page, now, live=None):
    """يرجع (رقم الرسالة، c) للرسالة الحديثة، أو None."""
    found = latest(page)
    if not found:
        return None
    mid, when, text = found
    if (now - when).total_seconds() > MAX_AGE:
        return None
    c = gex.parse_user(text, now)
    if not c:
        return None
    # خارج الجلسة سعر الرسالة ثابت على الإغلاق، فنحسب على السعر اللحظي
    if not gex._rth(now) and live and abs(live - c["price"]) <= 150:
        c = gex.reprice(c, live)
    return mid, c


def poll(now=None):
    now = now or datetime.now(gex.NY)
    got = read(fetch(), now, LIVE)
    if not got or got[0] <= _state["id"]:
        return False
    _state["id"], c = got
    c["read"] = [x for x in gex.analysis(c, None)[1:] if x is not None]
    gex._save_user(c)
    walls, t = (c["call_wall"], c["put_wall"]), time.time()
    if t - _state["published"] >= PUBLISH_EVERY or (walls != _state["walls"] and t - _state["published"] >= 120):
        _state.update(published=t, walls=walls)
        gex.publish_async(c, "channel")
    return True


def start():
    """خيط بالخلفية يقرأ القناة طول ما البوت شغال."""
    if not CHANNEL:
        return

    def run():
        while True:
            try:
                poll()
            except Exception as e:
                print("gamma feed:", type(e).__name__, e)
            time.sleep(EVERY)

    threading.Thread(target=run, daemon=True).start()


if __name__ == "__main__":
    if "--check" in sys.argv:
        page = fetch()
        found = latest(page)
        if not found:
            sys.exit(f"::error::no SPX gamma message found (messages read: {len(messages(page))})")
        c = gex.parse_user(found[2])
        if not c:
            sys.exit("::error::message not parsed:\n" + found[2])
        print("post", found[0], found[1].isoformat(), "| price", c["price"], "| call wall", c["call_wall"],
              "| put wall", c["put_wall"], "| zero", c["zg"], "| positive", c["pos"], "| exp", c["exp"])
        print("top calls", c["top_c"])
        print("top puts", c["top_p"])
