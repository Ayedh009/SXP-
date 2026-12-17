# -*- coding: utf-8 -*-
"""قروب الصفقات فقط: رسالة دخول لكل صفقة، وكل تحديث لها يكون رد على نفس الرسالة.
يتفعّل بالسر TRADES_CHAT_ID، وبدونه لا يفعل شيئاً."""
import os

CHAT = os.getenv("TRADES_CHAT_ID", "").strip()

FINAL = {"TP2": "🎯🎯 تحقق الهدف الثاني — انتهت الصفقة بربح ✅",
         "SL": "🛑 ضرب وقف الخسارة — انتهت الصفقة",
         "TP1_BE": "↩️ رجع لسعر الدخول بعد الهدف الأول — خروج تعادل",
         "EOD": "🔔 انتهت الجلسة — أُغلقت الصفقة"}


def sync(trades, ns, send, chat=None):
    """تقارن حالة كل صفقة بما أُرسل للقروب وترسل الجديد فقط."""
    chat = chat or CHAT
    if not chat or not ns.closed:
        return
    k = ns.closed[-1]
    for tr in trades:
        if tr.get("g_done"):
            continue
        long = tr["side"] == "CALL"
        sgn = 1 if long else -1

        def reply(text):
            return send(text, chat, tr["g_id"])

        def points(price):
            return f"{(price - tr['entry']) * sgn:+.2f} نقطة"

        if "g_id" not in tr:
            if tr["done"]:      # صفقة انتهت قبل تفعيل القروب
                tr["g_done"] = True
                continue
            mid = send(f"{'🟢' if long else '🔴'} صفقة {tr['side']} ({tr['kind']})\n"
                       f"الدخول: {tr['entry']:.2f}\n"
                       f"وقف الخسارة: {tr['sl0']:.2f}\n"
                       f"الهدف الأول: {tr['tp1']:.2f}\n"
                       f"الهدف الثاني: {tr['tp2']:.2f}", chat)
            if not mid:
                continue        # نعيد المحاولة في الدورة القادمة
            tr["g_id"] = mid
            tr["g_last"] = k.t.isoformat()

        if tr["tp1_hit"] and not tr.get("g_tp1") and tr.get("result") != "TP2":
            if reply(f"🎯 تحقق الهدف الأول ✅ ({points(tr['tp1'])})\n"
                     f"انقل الوقف إلى الدخول {tr['entry']:.2f}"):
                tr["g_tp1"] = True

        if tr["done"]:
            res = tr.get("result")
            exit_price = {"TP2": tr["tp2"], "SL": tr["sl0"],
                          "TP1_BE": tr["entry"]}.get(res, k.c)
            if reply(f"{FINAL.get(res, 'أُغلقت الصفقة')}\nالنتيجة: {points(exit_price)}"):
                tr["g_done"] = True
            continue

        if tr.get("warned") and not tr.get("g_warn"):
            if reply("⚠️ تحذير انعكاس — الصفقة قد تنقلب قبل الهدف.\n"
                     "فكّر في تخفيف المخاطرة أو الخروج."):
                tr["g_warn"] = True

        # تحديث مع كل شمعة 5 دقائق جديدة
        stamp = k.t.isoformat()
        if not ns.stale and stamp > tr["g_last"]:
            target = tr["tp2"] if tr["tp1_hit"] else tr["tp1"]
            stop = tr["entry"] if tr["tp1_hit"] else tr["sl0"]
            if reply(f"📍 السعر: {k.c:.2f} ({points(k.c)})\n"
                     f"باقي للهدف {'الثاني' if tr['tp1_hit'] else 'الأول'}: "
                     f"{max((target - k.c) * sgn, 0):.2f} | "
                     f"باقي للوقف: {max((k.c - stop) * sgn, 0):.2f}"):
                tr["g_last"] = stamp
