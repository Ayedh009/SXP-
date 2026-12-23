"""فحص بوت الليل على بيانات حقيقية: هل يقرأ السعر اللحظي؟ (ما يرسل شي لتلقرام)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import clock            # noqa: E402
import night_bot as n   # noqa: E402

ns = n.snapshot()
text = "ما رجعت بيانات" if not ns else f"SPX {ns.price:,.1f} | متأخر: {ns.stale}{clock.footer()}"
with open("stats/source_check.md", "w", encoding="utf-8") as fh:
    fh.write("# فحص مصدر الليل\n" + text + "\n")

# سبب رفض المصدر اللحظي (إن وجد)
extra = []
try:
    live = n.live_candles()
    es = [c for c in n.api.candles("ES=F", "MINUTE_5", 2000) if int(c.t.timestamp()) % 300 == 0]
    by_t = {c.t: c for c in live}
    both = [(by_t[c.t], c) for c in es[:-2] if c.t in by_t]
    extra.append(f"Hyperliquid: {len(live)} شمعة، آخرها {live[-1].t:%m-%d %H:%M} بسعر {live[-1].c:,.1f}")
    extra.append(f"Yahoo ES: آخرها {es[-1].t:%m-%d %H:%M} بسعر {es[-1].c:,.1f}")
    for part, rows in (("أقدم 12 مشتركة", both[:12]), ("آخر 12 مشتركة", both[-12:])):
        diffs = sorted(a.c - b.c for a, b in rows)
        extra.append(f"{part}: {len(rows)} | الفرق الوسيط {diffs[len(diffs) // 2]:+.1f}" if rows else f"{part}: 0")
except Exception as e:
    extra.append(f"خطأ: {type(e).__name__}: {str(e)[:200]}")
with open("stats/source_check.md", "a", encoding="utf-8") as fh:
    fh.write("\n## تشخيص\n" + "\n".join(extra) + "\n")
