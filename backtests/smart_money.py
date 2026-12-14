"""يختبر قراءة التجميع والتصريف (bots/flow.py): هل السعر يمشي مع القراءة بعدها؟"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))

import flow          # noqa: E402
import spx_bot as s  # noqa: E402


def main():
    api = s.Yahoo()
    spx = api._fetch("^GSPC", "5m", "60d")
    vol = {c.t: c.v for c in api._fetch("SPY", "5m", "60d")}
    bars = [s.Candle(c.t, c.o, c.h, c.l, c.c, vol[c.t]) for c in spx
            if c.t in vol and s.OPEN <= c.t.time() < s.CLOSE]
    res, base, memo = {}, {30: [], 60: []}, {}
    for i in range(flow.WINDOW + flow.BASE, len(bars)):
        now = bars[i]
        later = {m: bars[i + m // 5] for m in base
                 if i + m // 5 < len(bars) and bars[i + m // 5].t.date() == now.t.date()}
        for m, b in later.items():
            base[m].append(b.c > now.c)
        r = flow.read(bars[i - flow.WINDOW - flow.BASE + 1:i + 1], s.atr(bars[i - 60:i + 1]))
        if not flow.watch(memo, r, now.t):     # نفس توقيت الرسائل الحقيقية
            continue
        sg = 1 if flow.BIAS[r["phase"]] == "CALL" else -1
        row = res.setdefault(r["phase"], {30: [], 60: []})
        for m, b in later.items():
            row[m].append((b.c - now.c) * sg)

    days = len({c.t.date() for c in bars})
    hit = lambda xs: 100 * sum(x > 0 for x in xs) / len(xs)
    avg = lambda xs: sum(xs) / len(xs)
    out = {"days": days, "phases": {}}
    md = ["# اختبار قراءة التجميع والتصريف", "",
          f"SPX شموع 5 دقايق، فوليوم SPY، {days} يوم تداول. النسبة = السعر مشى مع القراءة.", "",
          "| القراءة | المرات | بعد 30د | متوسط النقاط | بعد 60د | متوسط النقاط |", "|---|---|---|---|---|---|"]
    for ph, row in res.items():
        if not row[30] or not row[60]:
            continue
        out["phases"][ph] = {"n": len(row[30]), "hit30": hit(row[30]), "hit60": hit(row[60])}
        md.append(f"| {flow.NAMES[ph]} | {len(row[30])} | {hit(row[30]):.0f}% | {avg(row[30]):+.1f} "
                  f"| {hit(row[60]):.0f}% | {avg(row[60]):+.1f} |")
    up30, up60 = (100 * sum(base[m]) / len(base[m]) for m in (30, 60))
    md += ["", f"للمقارنة، نسبة صعود السعر في أي لحظة: بعد 30د {up30:.0f}%، بعد 60د {up60:.0f}%."]
    with open("stats/smart_money.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    with open("stats/smart_money.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
