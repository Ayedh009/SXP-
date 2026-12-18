# -*- coding: utf-8 -*-
"""يقيس دقة إسقاط الموجات تاريخياً بنفس دوال البوت (bots/waves_plan.py).

١) النقطة التالية بعد كل نموذج (موجة 3 بعد 0-1-2، موجة 5 بعد 0-1-2-3-4، موجة C بعد A وB):
   هل نهاية الموجة الفعلية وقعت داخل نطاق السعر؟ هل وقتها داخل نطاق الوقت؟ هل السعر لمس السعر الرئيسي قبل ما ينكسر النموذج؟
   «نطاق عشوائي»: نفس عرض النطاق لكن مكانه عشوائي بين 0.3 و3 أضعاف طول الموجة السابقة، يعطي ما يطلع صدفة.
٢) الخطة الأسبوعية على اليومي: كل جمعة نبني الخطة بالبيانات المتاحة وقتها، ونقارنها بإغلاق الأسبوع التالي.
   الاتجاه مقابل: عملة (50%)، واستمرار حركة آخر 5 أيام.
المخرجات: stats/waves_projection_backtest.md و .json (البوت يقرأ الـ json ويكتب النسب في رسائله).
"""
import json
import os
import random
import sys
from datetime import timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s
import waves
import waves_plan as wp

MARKETS = ("%5EGSPC", "ES=F", "SPY", "QQQ")
FRAMES = (15, 60)
STATS = os.getenv("STATS_DIR", "stats")


def pct(a, n):
    return 100.0 * a / n if n else 0.0


def evaluate(bars, frame, rnd, out):
    """يضيف إلى out حالات: dict(kind, frame, ...)."""
    if len(bars) < 80:
        return
    atr = waves.atr_series(bars)
    piv = waves.zigzag(bars, atr)
    for k in range(3, len(piv)):
        sub = piv[max(k - 8, 0):k]
        for cand in waves.candidates(sub):
            if cand["last"] is not piv[k - 1]:
                continue
            nxt = piv[k]
            seen = bars[:piv[k - 1].at + 1]
            item = dict(cand, series=seen, frame=frame, stop=cand["base"])
            try:
                _, pts = wp.project(item)
            except Exception:
                continue
            pt = pts[0]
            ref = piv[k - 1].p
            a_price, a_idx = nxt.p, nxt.i
            seg = bars[cand["last"].i + 1:nxt.i + 1]
            invalid = bool(seg) and waves.broken(seg, cand["side"], cand["base"])
            reach = (max(b.h for b in seg) >= pt["price"]) if pt["price"] > ref else (min(b.l for b in seg) <= pt["price"])
            band = pt["plo"] <= a_price <= pt["phi"]
            time_ok = pt["ilo"] <= a_idx <= pt["ihi"]
            leg = abs(pt["price"] - ref) or 1.0
            hits, width = 0, pt["phi"] - pt["plo"]
            for _ in range(20):
                dist = rnd.uniform(0.3, 3.0) * leg
                c = ref + dist if pt["price"] > ref else ref - dist
                hits += (c - width / 2 <= a_price <= c + width / 2)
            out.append(dict(kind=cand["kind"], frame=frame, invalid=invalid, band=band, time=time_ok, reach=reach,
                            rand=hits / 20.0, err=(a_price - pt["price"]) / leg))


def weekly(bars_daily):
    """كل جمعة نبني خطة بالبيانات المتاحة ونقارنها بالأسبوع التالي (5 شموع يومية)."""
    res = []
    for i in range(300, len(bars_daily) - 5):
        if bars_daily[i].t.weekday() != 4:
            continue
        seen = bars_daily[:i + 1]
        item = wp.item_from_bars(seen)
        if not item:
            continue
        ref = seen[-1].c
        monday = bars_daily[i].t.date() + timedelta(days=3)
        try:
            plan = wp.plan_from_item(item, ref, monday, 5)
        except Exception:
            continue
        week = bars_daily[i + 1:i + 6]
        close = week[-1].c
        mom = ref - bars_daily[i - 5].c
        exp = plan["end_price"] - ref
        inv = any((b.c <= plan["stop"] if plan["side"] > 0 else b.c >= plan["stop"]) for b in week)
        res.append(dict(direction=(close - ref) * exp > 0, tube=plan["end_lo"] <= close <= plan["end_hi"], inv=inv,
                        mom=(close - ref) * mom > 0, kind=plan["kind"],
                        err=abs(close - plan["end_price"]) / max(abs(exp), 1.0)))
    return res


def main():
    api = s.Yahoo()
    rnd = random.Random(1)
    cases = []
    for sym in MARKETS:
        try:
            raw = waves.fetch(api, sym, "60d", ttl=0)
        except Exception as e:
            print("skip", sym, type(e).__name__, e)
            continue
        for fr in FRAMES:
            series = waves.resample(raw, fr)
            evaluate(series, fr, rnd, cases)
    daily_cases, wk = [], []
    for sym in ("%5EGSPC",):
        cs = api._fetch(sym, "1d", "10y")
        bars = [SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c) for c in cs]
        evaluate(bars, "D", rnd, daily_cases)
        wk = weekly(bars)
    cases += daily_cases

    summary, L = {}, ["# دقة إسقاط الموجات تاريخياً", "",
                      "كل صف: نقطة الموجة التالية (3 بعد 0-1-2، 5 بعد 0-1-2-3-4، C بعد A وB). «النطاق» = نهاية الموجة الفعلية داخل نطاق السعر "
                      "المتوقع. «الوقت» = داخل نطاق الوقت. «لمس الرئيسي» = السعر وصل للسعر الرئيسي قبل كسر النموذج. "
                      "«عشوائي» = احتمال إصابة نطاق بنفس العرض في مكان عشوائي (الحد الأدنى للمقارنة).", "",
                      "| النوع | الفريم | العدد | النطاق | عشوائي | لمس الرئيسي | الوقت | متوسط خطأ السعر (من طول الموجة) |",
                      "|---|---|---|---|---|---|---|---|"]
    for kind in ("W3", "W5", "C"):
        for fr in (15, 60, "D"):
            rows = [c for c in cases if c["kind"] == kind and c["frame"] == fr]
            if not rows:
                continue
            n = len(rows)
            ok = [c for c in rows if not c["invalid"]]
            m = len(ok) or 1
            band = pct(sum(c["band"] for c in ok), m)
            tim = pct(sum(c["time"] for c in ok), m)
            reach = pct(sum(c["reach"] for c in rows), n)
            rand = 100.0 * sum(c["rand"] for c in ok) / m
            err = sum(abs(c["err"]) for c in ok) / m
            summary[f"{kind}|{fr}"] = dict(n=n, band=band, time=tim, reach=reach, rand=rand)
            L.append(f"| {kind} | {wp.FR_FRAME[fr]} | {n} | {band:.0f}% | {rand:.0f}% | "
                     f"{reach:.0f}% | {tim:.0f}% | {err:.2f} |")
    L += ["", "## الخطة الأسبوعية على اليومي", ""]
    if wk:
        n = len(wk)
        d, t, i, mo = (sum(x[k] for x in wk) for k in ("direction", "tube", "inv", "mom"))
        L += [f"أسابيع: {n}", f"- الاتجاه صح: {d} ({pct(d, n):.0f}%) | عملة 50% | استمرار حركة آخر 5 أيام: {mo} ({pct(mo, n):.0f}%)",
              f"- الإغلاق داخل النطاق المتوقع: {t} ({pct(t, n):.0f}%)",
              f"- الإبطال انكسر: {i} ({pct(i, n):.0f}%)"]
        for kind in ("W3", "W5", "C"):
            sub = [x for x in wk if x["kind"] == kind]
            if sub:
                L.append(f"- {kind}: {len(sub)} أسبوع، الاتجاه صح {pct(sum(x['direction'] for x in sub), len(sub)):.0f}%")
        summary["weekly"] = dict(n=n, direction=pct(d, n), tube=pct(t, n), momentum=pct(mo, n))
    else:
        L.append("ما طلعت أسابيع كافية.")
    L += ["", "قراءة النتائج: لو «النطاق» قريب من «عشوائي» فالنسب ما تضيف شي على التخمين، ولا نعتمد عليها. "
              "الإحصاء على مؤشرات وصناديق أمريكية (SPX وES وSPY وQQQ) لزيادة العينة."]
    os.makedirs(STATS, exist_ok=True)
    with open(os.path.join(STATS, "waves_projection_backtest.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    with open(os.path.join(STATS, "waves_projection_backtest.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False)
    print("\n".join(L))


if __name__ == "__main__":
    main()
