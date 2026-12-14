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
