"""يقارن مصدر Hyperliquid (xyz:SP500) مع ES=F من Yahoo: التأخير والفرق."""
import os
import statistics as st
import sys
import time

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s  # noqa: E402

now = int(time.time())
out = ["# فحص مصدر الليل"]
try:
    r = requests.post("https://api.hyperliquid.xyz/info", timeout=30, json={
        "type": "candleSnapshot",
        "req": {"coin": "xyz:SP500", "interval": "5m", "startTime": (now - 7 * 86400) * 1000,
                "endTime": now * 1000}})
    r.raise_for_status()
    hl = {int(x["t"]) // 1000: x for x in r.json()}
    es = {int(c.t.timestamp()): c for c in s.Yahoo()._fetch("ES=F", "5m", "5d")}
    both = sorted(t for t in hl if t in es and t % 300 == 0)
    diff = [float(hl[t]["c"]) - es[t].c for t in both]
    move = [abs((float(hl[b]["c"]) - float(hl[a]["c"])) - (es[b].c - es[a].c)) for a, b in zip(both, both[1:])]
    last = max(hl)
    out += [f"شموع HL: {len(hl)} | آخر شمعة عمرها {now - last} ث | سعرها {hl[last]['c']} | صفقاتها {hl[last]['n']}",
            f"ES من Yahoo: آخر شمعة عمرها {now - max(es)} ث",
            f"شموع مشتركة: {len(both)}",
            f"الفرق HL - ES: وسيط {st.median(diff):+.2f} | آخر ساعة {st.median(diff[-12:]):+.2f}",
            f"فرق حركة الشمعة: وسيط {st.median(move):.2f} | 95% أقل من {sorted(move)[int(len(move) * .95)]:.2f}",
            f"فوليوم آخر 12 شمعة: HL {[round(float(hl[t]['v']), 1) for t in both[-12:]]}"]
except Exception as e:
    out.append(f"فشل: {type(e).__name__}: {str(e)[:300]}")
open("stats/source_check.md", "w", encoding="utf-8").write("\n".join(out) + "\n")
