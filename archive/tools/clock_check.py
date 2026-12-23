"""يقيس تأخر بيانات Yahoo الفعلي لـ SPX و ES ويكتب النتيجة في stats/clock_check.md."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))

import clock         # noqa: E402
import spx_bot as s  # noqa: E402

out = []
for symbol in ("^GSPC", "ES=F"):
    clock.PRIMARY = symbol
    s.Yahoo()._fetch(symbol, "5m", "1d")
    out.append(f"## {symbol}{clock.footer()}")
with open("stats/clock_check.md", "w", encoding="utf-8") as fh:
    fh.write("\n\n".join(out) + "\n")
