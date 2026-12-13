"""أوقات طوكيو ولندن، وإحصائيات حركة الليل من بيانات ES الفعلية.

تشغيله لحاله يكتب stats/night_sessions.md، وبوت الليل يستخدم نفس الأرقام.
"""
import statistics as st
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import spx_bot as s

TOKYO, LONDON = ZoneInfo("Asia/Tokyo"), ZoneInfo("Europe/London")
# ساعة التنبيه -> نص ساعة دخول الليل في جداول الخطأ
POINTS = [("7 مساءً", dtime(19, 0)), ("9 مساءً", dtime(21, 0)), ("12 بالليل", dtime(0, 0)),
          ("3 الفجر", dtime(3, 0)), ("6 الصبح", dtime(6, 0)), ("8:45 الصبح", dtime(8, 45))]


def trade_date(t):
    """الليلة تنحسب على يوم التداول اللي بعدها."""
    d = t.date() + timedelta(days=1 if t.hour >= 17 else 0)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def tokyo_open(day):
    before = day - timedelta(days=1)          # مساء أمس في نيويورك = صباح اليوم في طوكيو
    return datetime.combine(before + timedelta(days=1), dtime(9, 0), TOKYO).astimezone(s.NY)


def london_open(day):
    return datetime.combine(day, dtime(8, 0), LONDON).astimezone(s.NY)


def pct(a, b):
    return 100 * (b / a - 1)


def build(hourly, five):
    """hourly: شموع ساعة لسنتين. five: شموع 5 دقايق لـ60 يوم. كلها ES بتوقيت نيويورك."""
    nights = {}
    for c in hourly:
        nights.setdefault(trade_date(c.t), {})[c.t] = c
    rows = {"asia": [], "london": [], "pre": []}
    follow, day_follow, prev_close = [], [], None
    for day in sorted(nights):
        bars = nights[day]
        eight = datetime.combine(day, dtime(8, 0), s.NY)
        nine = eight + timedelta(hours=1)
        marks = [tokyo_open(day), london_open(day), eight, nine]
        if all(m in bars for m in marks):
            for key, a, b in (("asia", 0, 1), ("london", 1, 2), ("pre", 2, 3)):
                part = [c for t, c in bars.items() if marks[a] <= t < marks[b]]
                start = bars[marks[a]].o
                rows[key].append((pct(start, bars[marks[b]].o),
                                  100 * (max(c.h for c in part) - min(c.l for c in part)) / start))
            asia, lon = rows["asia"][-1][0], rows["london"][-1][0]
            follow.append((asia > 0) == (lon > 0))
        rth = [c for t, c in bars.items() if t.date() == day and 9 <= t.hour < 16]
        if rth and nine in bars:
            if prev_close:
                day_follow.append((bars[nine].o > prev_close) == (rth[-1].c > bars[nine].o))
            prev_close = rth[-1].c

    # خطأ تقدير الافتتاح: سعر ES وقت التنبيه مقابل سعره بعد أول 5 دقايق من الافتتاح
    fives = {}
    for c in five:
        fives.setdefault(trade_date(c.t), {})[c.t.time()] = c
    errors = {}
    for name, at in POINTS:
        near = [dtime(at.hour, at.minute + m) for m in (0, 5, 10) if at.minute + m < 60]
        miss = sorted(abs(pct(b[x].o, b[dtime(9, 30)].c)) for b in fives.values() if dtime(9, 30) in b
                      for x in [next((n for n in near if n in b), None)] if x is not None)
        if len(miss) >= 15:
            errors[name] = (st.median(miss), miss[int(0.8 * (len(miss) - 1))], len(miss))

    out = {"errors": errors}
    for key, vals in rows.items():
        if vals:
            out[key] = {"n": len(vals), "move": st.median(abs(m) for m, _ in vals),
                        "range": st.median(r for _, r in vals),
                        "up": 100 * sum(m > 0 for m, _ in vals) / len(vals)}
    out["london_follows"] = 100 * sum(follow) / len(follow) if follow else None
    out["day_follows"] = 100 * sum(day_follow) / len(day_follow) if day_follow else None
    return out


def load():
    api = s.Yahoo()
    return build(api._fetch("ES=F", "60m", "730d"), api._fetch("ES=F", "5m", "60d"))


def session_line(stats, key, price):
    x = stats.get(key)
    if not x:
        return ""
    return (f"عادتها: مداها حوالي {price * x['range'] / 100:,.0f} نقطة، وصافي حركتها "
            f"{price * x['move'] / 100:,.0f} نقطة، وتطلع فوق {x['up']:.0f}% من الليالي")


def open_error(stats, at):
    """أقرب نقطة قياس سابقة للوقت الحالي: (وسيط الخطأ، خطأ 8 من 10) بالنسبة المئوية."""
    minutes = lambda t: (t.hour * 60 + t.minute - 17 * 60) % 1440
    past = [(n, t) for n, t in POINTS if minutes(t) <= minutes(at)] or POINTS[:1]
    return stats.get("errors", {}).get(past[-1][0])


def report(stats):
    names = {"asia": "طوكيو (من فتحها إلى فتح لندن)", "london": "لندن (من فتحها إلى 8 الصبح)",
             "pre": "قبل الافتتاح (8 إلى 9 الصبح)"}
    out = ["# حركة الليل على ES", "", "الأوقات بتوقيت نيويورك. النسب من سعر بداية الفترة.", "",
           "| الفترة | ليالي | وسيط المدى | وسيط صافي الحركة | نسبة الصعود |", "|---|---|---|---|---|"]
    for key, name in names.items():
        x = stats.get(key)
        if x:
            out.append(f"| {name} | {x['n']} | {x['range']:.2f}% | {x['move']:.2f}% | {x['up']:.0f}% |")
    out += ["", f"- لندن تمشي بنفس اتجاه طوكيو: {stats['london_follows']:.0f}% من الليالي",
            f"- النهار يكمل اتجاه الليل: {stats['day_follows']:.0f}% من الأيام", "",
            "## خطأ تقدير الافتتاح (آخر 60 يوم)", "",
            "| وقت التقدير | ليالي | وسيط الخطأ | 8 من 10 أقل من |", "|---|---|---|---|"]
    for name, (mid, high, n) in stats["errors"].items():
        out.append(f"| {name} | {n} | {mid:.2f}% | {high:.2f}% |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    with open("stats/night_sessions.md", "w", encoding="utf-8") as fh:
        fh.write(report(load()))
