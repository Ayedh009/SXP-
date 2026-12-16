"""تحليل حركة نافذة الإغلاق 3:48-3:55 (توقيت نيويورك) على SPX وSPY وQQQ، آخر 60 يوم.
يحسب: السعر قبل 3:48، عند 3:55، عند 4:00، وهل الحركة مع اتجاه اليوم أو ضده. ما يرسل رسائل."""
import os
import statistics as st
import sys
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import requests

NY = ZoneInfo("America/New_York")
SYMBOLS = [("^GSPC", "SPX500"), ("SPY", "SPY"), ("QQQ", "QQQ")]
OUT = os.path.join(os.path.dirname(__file__), "..", "stats", "closing_window.md")


def fetch(sym):
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/" + requests.utils.quote(sym),
                     params={"interval": "5m", "range": "60d"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    bars = []
    for t, o, c in zip(res["timestamp"], q["open"], q["close"]):
        if o is None or c is None:
            continue
        bars.append((datetime.fromtimestamp(t, NY), o, c))
    return bars


def analyze(bars):
    days = {}
    for t, o, c in bars:
        days.setdefault(t.date(), {})[t.time()] = (o, c)
    rows = []
    for d in sorted(days):
        b = days[d]
        # نبي اليوم كامل: أول شمعة 9:30 وآخر شمعة 15:55
        if dtime(9, 30) not in b or dtime(15, 55) not in b or dtime(15, 45) not in b:
            continue
        open_day = b[dtime(9, 30)][0]
        p_before = b[dtime(15, 45)][0]      # السعر قبل 3:48 (بداية شمعة 3:45، أقرب نقطة بدقة 5 دقائق)
        p_355 = b[dtime(15, 55)][0]         # السعر عند 3:55
        p_400 = b[dtime(15, 55)][1]         # السعر عند 4:00
        move = p_355 - p_before
        last = p_400 - p_355
        day_dir = p_before - open_day
        hr_ref = b.get(dtime(14, 45))
        hr_dir = p_before - hr_ref[0] if hr_ref else 0
        rows.append({"d": d, "before": p_before, "p355": p_355, "p400": p_400,
                     "move": move, "pct": move / p_before * 100, "last": last,
                     "with_day": move * day_dir > 0, "with_hr": move * hr_dir > 0 if hr_dir else None,
                     "cont": move * last > 0})
    return rows


def summary(name, rows):
    if not rows:
        return "### %s\nما فيه بيانات كافية.\n" % name
    n = len(rows)
    mv = [abs(r["pct"]) for r in rows]
    wd = sum(r["with_day"] for r in rows)
    wh = [r for r in rows if r["with_hr"] is not None]
    whc = sum(r["with_hr"] for r in wh)
    ups = sum(r["move"] > 0 for r in rows)
    big = [r for r in rows if abs(r["pct"]) >= 0.1]
    cont = sum(r["cont"] for r in rows)
    out = ["### %s (%d يوم)" % (name, n),
           "- متوسط حجم الحركة 3:48→3:55: %.3f%% (الوسيط %.3f%%)" % (st.mean(mv), st.median(mv)),
           "- صعود: %d من %d (%.0f%%)" % (ups, n, ups / n * 100),
           "- مع اتجاه اليوم (من الافتتاح): %d (%.0f%%) | ضده: %d" % (wd, wd / n * 100, n - wd),
           "- مع اتجاه آخر ساعة: %d (%.0f%%) | ضده: %d" % (whc, whc / len(wh) * 100 if wh else 0, len(wh) - whc),
           "- أيام الحركة ≥0.1%%: %d من %d" % (len(big), n),
           "- بعد 3:55 تكمل الحركة لحد 4:00 بنفس الاتجاه: %d (%.0f%%)" % (cont, cont / n * 100),
           "", "| اليوم | قبل 3:48 | 3:55 | 4:00 | حركة النافذة % | مع اليوم؟ |", "|---|---|---|---|---|---|"]
    for r in rows[-10:]:
        out.append("| %s | %.2f | %.2f | %.2f | %+.3f | %s |" % (
            r["d"], r["before"], r["p355"], r["p400"], r["pct"], "مع" if r["with_day"] else "ضد"))
    return "\n".join(out) + "\n"


def main():
    parts = ["# حركة نافذة الإغلاق 3:48-3:55 (نيويورك)", "آخر 60 يوم، شموع 5 دقائق. السعر 'قبل 3:48' = بداية شمعة 3:45.", ""]
    for sym, name in SYMBOLS:
        try:
            parts.append(summary(name, analyze(fetch(sym))))
        except Exception as e:  # noqa: BLE001
            parts.append("### %s\nفشل الجلب: %s\n" % (name, e))
    text = "\n".join(parts)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
