import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import ziad  # noqa: E402

NY = ZoneInfo("America/New_York")


def at(h, m, day=31):
    return datetime(2026, 12, day, h, m, tzinfo=NY)


def msg(chat_id, title, sender=1, text="hi"):
    return {"chat": {"id": chat_id, "type": "supergroup", "title": title}, "from": {"id": sender}, "text": text}


def test_register_owner_only(tmp_path, monkeypatch):
    monkeypatch.setattr(ziad, "CHAT_FILE", str(tmp_path / "c.json"))
    assert ziad.register(msg(-5, "استراتيجية زياد", sender=2), ["1"]) is None
    assert ziad.register(msg(-5, "قروب ثاني"), ["1"]) is None
    assert ziad.register(msg(-5, "استراتيجية زياد"), ["1"]) == "-5"
    assert ziad.group() == "-5"


def orb_bars(breakout):
    bars = [ziad.bar(at(9, 30), 100, 106, 100, 104), ziad.bar(at(9, 35), 104, 108, 102, 106),
            ziad.bar(at(9, 40), 106, 110, 104, 108), ziad.bar(at(9, 45), 108, 113, 108, breakout)]
    return bars


def test_orb_long_and_short(tmp_path):
    for bars, side in ((orb_bars(112), "CALL"), (ziad.mirror(orb_bars(112)), "PUT")):
        if side == "PUT":
            bars = [ziad.bar(b.t, b.o + 300, b.h + 300, b.l + 300, b.c + 300) for b in bars]
        state = {}
        out = ziad.signals(state, at(9, 50), bars, [], {}, None)
        assert [(x["setup"], x["side"]) for x in out] == [("B", side)]
        x = out[0]
        d = 1 if side == "CALL" else -1
        assert (x["t1"] - x["entry"]) * d >= 1.5 * (x["entry"] - x["stop"]) * d > 0
        assert ziad.signals(state, at(9, 50), bars, [], {}, None) == []


def test_follow_target_then_breakeven(tmp_path, monkeypatch):
    tr = {"setup": "B", "side": "CALL", "entry": 112, "stop": 108, "t1": 120, "t2": None, "edge": 110,
          "hit1": False, "opened": at(9, 50), "last": at(9, 50)}
    msgs, done = ziad.follow(tr, [ziad.bar(at(9, 51), 112, 121, 112, 120)])
    assert not done and tr["hit1"]
    msgs, done = ziad.follow(tr, [ziad.bar(at(9, 52), 120, 120, 111, 112)])
    assert done and tr["event"] == "be" and tr["points"] == 4.0
    path = str(tmp_path / "z.csv")
    ziad.record(tr, path)
    assert "1 صفقة" in ziad.stats_text(path)


def test_failed_breakout_call():
    today = [ziad.bar(at(9, 30), 110, 112, 108, 110), ziad.bar(at(9, 35), 110, 111, 104, 105),
             ziad.bar(at(9, 40), 105, 106, 101, 102), ziad.bar(at(9, 45), 102, 103, 101, 101.5),
             ziad.bar(at(9, 50), 101, 102, 97, 101.5)]
    x = ziad.setup_c(today, today, 110, [(100, "قاع أمس")])
    assert x and x["stop"] == 96.5 and x["t1"] >= x["entry"] + 1.5 * 5


def test_commands():
    assert ziad.answer("خطة").startswith("📋")
    assert ziad.answer("نصيحه", 3)
    assert ziad.answer("مرحبا") is None


def test_vwap_cross_and_exit():
    today = [ziad.bar(at(9, 30), 100, 101, 99, 100), ziad.bar(at(9, 35), 100, 100, 96, 97),
             ziad.bar(at(9, 40), 97, 98, 95, 96), ziad.bar(at(9, 45), 96, 104, 96, 103)]
    x = ziad.setup_e(today, today, {})
    assert x and x["entry"] == 103 and x["stop"] < 103
    assert ziad.setup_e(ziad.mirror(today), ziad.mirror(today), {}) is None
    tr = dict(x, setup="E", side="CALL", hit1=False, opened=at(9, 50), last=at(9, 49))
    back = today + [ziad.bar(at(9, 50), 103, 103, 97, 97.5)]
    msgs, done = ziad.follow(tr, [], None, back, {})
    assert done and tr["event"] == "cross" and tr["points"] == -5.5
