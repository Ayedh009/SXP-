"""تقرير تجربة الأوردرفلو: هل الدلتا والصفقات الكبيرة تسبق حركة السعر؟"""
import csv
import glob
import os
import statistics as st

FOLDER = os.path.join(os.path.dirname(__file__), "..", "stats", "orderflow")


def load(big):
    rows = []
    for f in glob.glob(os.path.join(FOLDER, "*.csv")):
        if f.endswith("_big.csv") == big:
            with open(f, encoding="utf-8") as fh:
                rows += list(csv.DictReader(fh))
    return sorted(rows, key=lambda r: float(r["t"]))


def price_at(minutes, t):
    for k in range(4):                       # أقرب دقيقة مسجلة خلال 3 دقايق
        p = minutes.get(int(t // 60) * 60 + 60 * k)
        if p:
            return p
    return None


def score(events, minutes, ahead):
    """events: (الوقت، الاتجاه ±1، السعر). يرجع (العدد، نسبة الاتجاه الصح، متوسط الحركة بالنقاط)."""
    moves = []
    for t, sign, price in events:
        later = price_at(minutes, t + ahead * 60)
        if later:
            moves.append((later - price) * sign)
    if not moves:
        return 0, 0, 0
    return len(moves), round(100 * sum(m > 0 for m in moves) / len(moves)), round(st.mean(moves), 2)


def main():
    rows = [r for r in load(False) if r["price"]]
    if not rows:
        print("ما فيه بيانات")
        return
    minutes = {int(r["t"]): float(r["price"]) for r in rows}
    deltas = [float(r["delta_usd"]) for r in rows]
    cut = sorted(map(abs, deltas))[int(len(deltas) * 0.9)]
    strong = [(int(r["t"]) + 60, 1 if d > 0 else -1, float(r["price"])) for r, d in zip(rows, deltas) if abs(d) >= cut and d]
    big = [(float(r["t"]), 1 if r["side"] == "B" else -1, float(r["last"])) for r in load(True)]
    huge = [(float(r["t"]), 1 if r["side"] == "B" else -1, float(r["last"])) for r in load(True) if float(r["usd"]) >= 1e6]
    print(f"دقايق مسجلة: {len(rows)} | صفقات كبيرة: {len(big)} (فوق مليون: {len(huge)})")
    for name, ev in (("أقوى 10% دلتا", strong), ("صفقات ربع مليون+", big), ("صفقات مليون+", huge)):
        for ahead in (5, 15, 30):
            n, right, avg = score(ev, minutes, ahead)
            print(f"{name} بعد {ahead}د: {n} حالة | اتجاه صح {right}% | متوسط {avg:+} نقطة")


if __name__ == "__main__":
    main()
