#!/usr/bin/env python3
"""سلم الجاما للصفحة الرئيسية: كل السترايكات من سلسلة ياهو (^SPX) -> docs/data/gex_ladder.json.

العقود المفتوحة تتحدث مرة باليوم، والسعر من levels.json. تقديري، وما يدخل في أي إشارة.
المغناطيس = أكبر جاما صافية موجبة (كول ناقص بوت) ضمن 1% من السعر.
"""
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bots"))
import gex   # noqa: E402

OUT = os.getenv("DASH_OUT", os.path.join(ROOT, "docs", "data"))
SPAN = 60          # عدد السترايكات المحفوظة حول السعر (الصفحة تعرض لين 50)


def num(v):
    try:
        x = float(v)
        return x if x == x else 0.0        # NaN
    except (TypeError, ValueError):
        return 0.0


def fetch(now):
    """(تاريخ الانتهاء، [{k, right, oi, iv, volume}]) لأقرب انتهاء ما خلص."""
    import yfinance
    t = yfinance.Ticker("^SPX")
    dates = {datetime.strptime(e, "%Y-%m-%d").date(): e for e in t.options}
    exp = gex.pick_expiry([{"exp": d} for d in dates], now)
    chain = t.option_chain(dates[exp])
    rows = []
    for right, frame in (("C", chain.calls), ("P", chain.puts)):
        for r in frame.to_dict("records"):
            rows.append({"k": num(r.get("strike")), "right": right, "oi": num(r.get("openInterest")),
                         "iv": num(r.get("impliedVolatility")), "volume": num(r.get("volume"))})
    return exp, rows


def build(rows, exp, price, now):
    good = lambda v: 0.03 <= v <= 2.0
    # لو IV طرف خربان ناخذ IV الطرف الثاني لنفس السترايك
    ivs = {}
    for r in rows:
        if good(r["iv"]):
            ivs.setdefault(r["k"], {})[r["right"]] = r["iv"]
    table = {}
    for r in rows:
        k, right = r["k"], r["right"]
        if k % 5 or abs(k - price) > price * 0.05:
            continue
        side = ivs.get(k, {})
        iv = side.get(right) or side.get("P" if right == "C" else "C")
        x = table.setdefault(k, {"k": k, "c": 0.0, "p": 0.0, "cv": 0, "pv": 0})
        if iv:
            x[right.lower()] += gex._exposure({"exp": exp, "right": right, "k": k, "oi": r["oi"],
                                               "iv": iv, "gamma": 0.0}, price, now)
        x["cv" if right == "C" else "pv"] += int(r["volume"])
    near = sorted(sorted(table.values(), key=lambda x: abs(x["k"] - price))[:SPAN], key=lambda x: -x["k"])
    if not near or not any(x["c"] or x["p"] for x in near):
        raise ValueError("ما فيه عقود مفتوحة كافية")
    close = [x for x in near if abs(x["k"] - price) <= price * 0.01]
    positive = [x for x in close if x["c"] + x["p"] > 0]
    magnet = max(positive, key=lambda x: x["c"] + x["p"])["k"] if positive else None
    busy = max(near, key=lambda x: max(x["cv"], x["pv"]))
    interest = None
    if max(busy["cv"], busy["pv"]) > 0:
        interest = {"k": busy["k"], "side": "كول" if busy["cv"] >= busy["pv"] else "بوت"}
    for x in near:
        x["c"], x["p"] = round(x["c"]), round(x["p"])
    return {"generated": int(now.timestamp()), "exp": str(exp), "price": round(price, 2),
            "magnet": magnet, "interest": interest, "rows": near}


def compare(data):
    """للمراجعة بسجل التشغيل: أرقامنا مقابل أعلى خمسة من القناة."""
    try:
        with open(os.path.join(ROOT, "state", "gamma.json"), encoding="utf-8") as fh:
            g = json.load(fh)
    except (OSError, ValueError):
        return
    ours = {x["k"]: x for x in data["rows"]}
    for name, key, side in (("call", "top_c", "c"), ("put", "top_p", "p")):
        for k, v in g.get(key, []):
            mine = ours.get(k, {}).get(side, 0)
            print(f"{name} {k:.0f}: channel {v / 1e6:+.0f}M | ours {mine / 1e6:+.0f}M")


def main():
    now = datetime.now(gex.NY)
    with open(os.path.join(OUT, "levels.json"), encoding="utf-8") as fh:
        price = json.load(fh)["price"]
    exp, rows = fetch(now)
    data = build(rows, exp, price, now)
    with open(os.path.join(OUT, "gex_ladder.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    print("ladder", data["exp"], "price", data["price"], "magnet", data["magnet"],
          "interest", data["interest"] and data["interest"]["k"], "rows", len(data["rows"]))
    compare(data)


if __name__ == "__main__":
    main()
