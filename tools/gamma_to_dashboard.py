#!/usr/bin/env python3
"""ينقل آخر جاما (state/gamma.json) إلى اللوحة: docs/data/gamma.json + خطوط الجدران داخل levels.json.

الخطوط على الشارت تظهر فقط لو الجاما حديثة (أقل من ساعة)، والبطاقة تظهر دائماً مع عمر البيانات.
"""
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "state", "gamma.json")
OUT = os.getenv("DASH_OUT", os.path.join(ROOT, "docs", "data"))
LINES_MAX_AGE = 3600


def copy_trade(src=os.path.join(ROOT, "state", "gamma_trade.json"), out=OUT):
    """صفقة استراتيجية القاما (يكتبها البوت) تنسخ للوحة."""
    if os.path.exists(src):
        shutil.copy(src, os.path.join(out, "gamma_trade.json"))


def copy_opening(root=ROOT, out=OUT):
    """سيناريو الافتتاح: السجل الحي والاختبار التاريخي."""
    for folder, name in (("state", "opening.json"), ("stats", "opening_backtest.json")):
        src = os.path.join(root, folder, name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(out, name))


def level(id_, price, label):
    return {"id": id_, "role": "gex", "label": label, "price": round(float(price), 2)}


def run(src=SRC, out=OUT, now=None):
    now = now or time.time()
    try:
        with open(src, encoding="utf-8") as fh:
            g = json.load(fh)
    except (OSError, ValueError):
        g = {"empty": True}
    with open(os.path.join(out, "gamma.json"), "w", encoding="utf-8") as fh:
        json.dump(g, fh, ensure_ascii=False, separators=(",", ":"))
    added = 0
    path = os.path.join(out, "levels.json")
    if not g.get("empty") and now - g.get("updated", 0) <= LINES_MAX_AGE and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            lv = json.load(fh)
        lv["levels"] = [x for x in lv.get("levels", []) if x.get("role") != "gex"]
        for id_, key, name in (("GEX-C", "call_wall", "جدار الكول"), ("GEX-P", "put_wall", "جدار البوت"),
                               ("GEX-M", "magnet", "مغناطيس الجاما"), ("GEX-0", "zg", "صفر الجاما")):
            if g.get(key):
                lv["levels"].append(level(id_, g[key], f"{name} (جاما)"))
                added += 1
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(lv, fh, ensure_ascii=False, separators=(",", ":"))
    return g, added


if __name__ == "__main__":
    g, n = run()
    copy_trade()
    copy_opening()
    print("gamma", "none" if g.get("empty") else f"updated={g.get('updated')} source={g.get('source')}", "| chart lines", n)

