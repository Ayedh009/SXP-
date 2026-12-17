# -*- coding: utf-8 -*-
"""صفقات الليل مع الموجة والقناة: دخول، متابعة الهدف والوقف، وملخص الصبح."""
from datetime import datetime, timedelta, time as dtime

import channel
import trades_group
import spx_bot as s

COOLDOWN = 30           # دقيقة بين صفقة وصفقة
RESULT = {"TP2": "هدف ثاني ✅", "TP1_BE": "هدف أول ثم تعادل ↩️", "SL": "وقف 🛑", "EOD": "انتهى الليل"}


def _private(text):
    """رسائل الصفقات: للخاص فقط لما يكون فيه قروب صفقات."""
    chats = [c for c in s.TG_CHATS if not (trades_group.CHAT and c.startswith("-"))]
    for c in chats:
        s.tg_send(text, c)


def _close(tr, result, price):
    sgn = 1 if tr["side"] == "CALL" else -1
    tr.update(done=True, result=result, points=round((price - tr["entry"]) * sgn, 2))
    _private(f"{RESULT[result]} — صفقة {tr['side']} من {tr['entry']:,.1f} ({tr['points']:+.1f} نقطة)")


def _track(tr, candles):
    long = tr["side"] == "CALL"
    for c in candles:
        if tr["done"] or c.t <= datetime.fromisoformat(tr["seen"]):
            continue
        tr["seen"] = c.t.isoformat()
        stop = tr["entry"] if tr["tp1_hit"] else tr["sl0"]
        if (c.l <= stop) if long else (c.h >= stop):
            _close(tr, "TP1_BE" if tr["tp1_hit"] else "SL", stop)
        elif (c.h >= tr["tp2"]) if long else (c.l <= tr["tp2"]):
            _close(tr, "TP2", tr["tp2"])
        elif not tr["tp1_hit"] and ((c.h >= tr["tp1"]) if long else (c.l <= tr["tp1"])):
            tr["tp1_hit"] = True
            _private(f"🎯 هدف أول — صفقة {tr['side']}، انقل الوقف إلى {tr['entry']:,.1f}")


def step(state, ns, now):
    """تُستدعى مع كل فحص: تغير القناة، متابعة الصفقات، وإشارة جديدة."""
    trades = state.setdefault("night_trades", [])
    r = channel.read(ns)
    k = ns.closed[-1]
    fresh = now - k.t <= timedelta(minutes=12)      # ما ندخل على بيانات متأخرة
    for tr in trades:
        if not tr["done"]:
            _track(tr, ns.closed)
    closing = dtime(8, 45) <= now.time() < dtime(9, 30)
    if closing:
        for tr in trades:
            if not tr["done"]:
                _close(tr, "EOD", k.c)
    if fresh:
        turn = channel.change(state.setdefault("channel3", {}), r)
        if turn:
            s.tg_send(turn)
    open_now = any(not t["done"] for t in trades)
    last = state.get("last_signal")
    cooled = not last or k.t - datetime.fromisoformat(last) >= timedelta(minutes=COOLDOWN)
    sig = channel.signal(r)
    if (fresh and not closing and not open_now and cooled and sig
            and now - sig.bar <= timedelta(minutes=6)
            and state.get("signal_bar") != sig.bar.isoformat()):
        state["signal_bar"] = sig.bar.isoformat()
        side, entry, stop = sig.side, sig.entry, sig.stop
        sgn = 1 if side == "CALL" else -1
        risk = abs(entry - stop)
        tr = {"side": side, "kind": "كسر علم 3د", "entry": entry, "sl0": stop,
              "tp1": entry + sgn * risk, "tp2": entry + sgn * 2 * risk,
              "seen": k.t.isoformat(), "tp1_hit": False, "done": False, "warned": False}
        trades.append(tr)
        state["last_signal"] = k.t.isoformat()
        _private(f"{'🟢' if side == 'CALL' else '🔴'} {side} — كسر علم 3د (تقريبية)\n"
                 f"{channel.agree(r, side)}\n"
                 f"الدخول: {entry:,.1f} | الوقف: {stop:,.1f}\n"
                 f"الأهداف: {tr['tp1']:,.1f} ثم {tr['tp2']:,.1f}")
    trades_group.sync(trades, ns, s.tg_send)
    state["night_trades"] = trades[-20:]

    # توجه الليل كل ساعة
    hour = f"{now:%Y-%m-%d %H}"
    if fresh and r and state.get("hour") != hour:
        state["hour"] = hour
        change = ns.price - ns.prev_close
        s.tg_send(f"🧭 SPX تقريباً {ns.price:,.1f} ({change:+.0f} عن الإغلاق)\n{channel.line(r)}")


def summary(state, since):
    rows = [t for t in state.get("night_trades", []) if datetime.fromisoformat(t["seen"]) >= since]
    if not rows:
        return "صفقات الليل: ما طلعت صفقة"
    total = sum(t.get("points", 0) for t in rows)
    return "\n".join([f"صفقات الليل: {len(rows)} | المجموع {total:+.1f} نقطة"] +
                     [f"• {t['side']} {t['entry']:,.1f}: {RESULT.get(t.get('result'), 'مفتوحة')}" for t in rows])
