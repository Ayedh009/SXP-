"""اختبار رصد ما قبل الجلسة ببيانات مصنوعة (بدون إنترنت)."""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s      # noqa: E402
import premarket         # noqa: E402
import miniapp           # noqa: E402

premarket.CSV_PATH = os.path.join(tempfile.mkdtemp(), "premarket.csv")
T0 = datetime(2026, 12, 29, 7, 0, tzinfo=s.NY)


def ns(price, bars=(), now=T0):
    return SimpleNamespace(stale=False, price=price, night=list(bars), closed=list(bars), vwap=price - 1,
                           control=price - 1, atr5=2.0, bias1h=1, ctx=None, day=now.date())


def bar(minutes, high, low):
    return s.Candle(T0 + timedelta(minutes=minutes), low, high, low, high, 1)


sent = []
real_send, real_chats = s.tg_send, s.TG_CHATS
s.TG_CHATS = ["1", "-2"]
s.tg_send = lambda text, chat=None, reply_to=None, markup=None: sent.append((chat, text, reply_to, markup)) or len(sent)
try:
    state = {}
    premarket.tick(state, ns(7400.0), T0)
    premarket.tick(state, ns(7400.0), T0)                  # مرة وحدة باليوم
    assert len(sent) == 2 and "كول" in sent[0][1], sent
    assert "web_app" in sent[0][3] and "web_app" not in sent[1][3]      # القروب رابط عادي
    m = state["premarket"]
    assert (m["quick"], m["target"], m["stop"]) == (7407.5, 7415.0, 7392.5), m
    # الشمعة اللي قبل الإرسال ما تنحسب
    premarket.tick(state, ns(7401.0, [bar(-5, 7420, 7380)]), T0 + timedelta(minutes=1))
    assert len(sent) == 2
    premarket.tick(state, ns(7408.0, [bar(5, 7408, 7399)]), T0 + timedelta(minutes=10))
    assert len(sent) == 4 and sent[2][2] == 1 and sent[3][2] == 2, sent      # ردّ على الأصلية
    premarket.tick(state, ns(7392.0, [bar(5, 7408, 7399), bar(10, 7400, 7392)]), T0 + timedelta(minutes=20))
    assert "ناجحة (الهدف السريع)" in sent[-1][1], sent[-1]
    row = s.csv_read(premarket.CSV_PATH)[0]
    assert (row["result"], row["quick_hit"], row["best"]) == ("stop", "1", "8.0"), row
    # وقف وهدف بنفس الشمعة = وقف
    m = premarket.build(ns(7400.0), T0)
    assert premarket.evaluate(m, [bar(5, 7420, 7390)], 7400.0, T0 + timedelta(minutes=10)) == "end"
    assert m["result"] == "stop" and not m["quick_hit"], m
    # انتهاء الوقت
    m = premarket.build(ns(7400.0), T0)
    assert premarket.evaluate(m, [], 7401.0, T0.replace(hour=8, minute=50)) == "end" and m["result"] == "time"
    assert miniapp.URL.startswith("https://")
finally:
    s.tg_send, s.TG_CHATS = real_send, real_chats
