# -*- coding: utf-8 -*-
"""التحليل الرقمي: نطاق الحركة والإغلاق المحتمل بالحساب من VIX والوقت الباقي."""
import math

import channel

WORDS = {"رقمي", "الرقمي", "تحليل رقمي", "/digital"}


def is_command(text):
    return (text or "").strip().strip(".!?؟،").split("@")[0] in WORDS


def numbers(ns):
    """sigma: الحركة المعتادة ليوم كامل (انحراف واحد). rest: المعتادة للوقت الباقي."""
    if not getattr(ns, "vix", None):
        return None
    sigma = ns.prev_close * ns.vix / 100 / math.sqrt(252)
    night = bool(getattr(ns, "night", None))
    t = ns.now.hour * 60 + ns.now.minute
    left = 390 if night else min(max(16 * 60 - t, 0), 390)
    return sigma, sigma * math.sqrt(left / 390), left


def message(ns):
    n = numbers(ns)
    if not n:
        return "⏸️ ما وصل رقم VIX، ما أقدر أحسب الحين."
    sigma, rest, left = n
    moved = ns.price - ns.prev_close
    L = [f"🔢 التحليل الرقمي | SPX {ns.price:,.1f}",
         f"حركة اليوم المعتادة: ±{sigma:,.0f} نقطة (VIX {ns.vix:.1f})",
         f"نطاق الإغلاق (حوالي 2 من 3 أيام): {ns.prev_close - sigma:,.0f} – {ns.prev_close + sigma:,.0f}",
         f"تحرك من إغلاق أمس: {moved:+,.0f} ({abs(moved) / sigma * 100:.0f}% من المعتاد)"]
    if getattr(ns, "night", None):
        L.append("الحساب ليلي: نطاق جلسة بكرة من إغلاق أمس")
    elif left:
        L.append(f"الإغلاق من سعر الحين (باقي {left} د): {ns.price - rest:,.0f} – {ns.price + rest:,.0f}")
    r = channel.read(ns)
    w = r and r.get(5)
    if w and w.base:
        i = len(w.cs) - 1
        width = abs(channel.at(w.other, i) - channel.at(w.base, i))
        edge = max(channel.at(w.base, i), channel.at(w.other, i)) if w.dir > 0 else \
            min(channel.at(w.base, i), channel.at(w.other, i))
        L.append(f"قناة 5د: عرضها {width:,.0f} نقطة، طرفها {edge:,.0f}")
    L.append("⚠️ احتمالات حسابية، ما تحدد الاتجاه ولا رقم الإغلاق بالضبط.")
    return "\n".join(L)
