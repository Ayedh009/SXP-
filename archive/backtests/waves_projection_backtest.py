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


def quant(vals, q):
    v = sorted(vals)
    if not v:
        return 0.0
    k = (len(v) - 1) * q
    f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)


def fit(cases):
    """نسب تاريخية لنهاية الموجة التالية لكل نوع: ربعي 25، وسيط، ربعي 75 (مجمّعة على كل الفريمات لأن النسب بلا وحدة)."""
    out = {}
    for kind in ("W3", "W5", "C"):
        rows = [c for c in cases if c["kind"] == kind and c["ratio"] > 0]
        if len(rows) >= 40:
            out[kind] = dict(n=len(rows), r=[quant([c["ratio"] for c in rows], q) for q in (0.25, 0.5, 0.75)],
                             t=[quant([c["tr"] for c in rows], q) for q in (0.25, 0.5, 0.75)])
    return out


def holdout(cases, rnd):
    """نصف الحالات يعاير والنصف الثاني يختبر: هل النطاق التاريخي يصيب أكثر من نطاق الكتب (خارج العينة)؟"""
    rows = cases[:]
    rnd.shuffle(rows)
    half = len(rows) // 2
    cal_ = fit(rows[:half])
    res = {}
    for kind, row in cal_.items():
        test = [c for c in rows[half:] if c["kind"] == kind and c["ratio"] > 0]
        if not test:
            continue
        inside = sum(row["r"][0] <= c["ratio"] <= row["r"][2] for c in test)
        res[kind] = dict(n=len(test), emp=pct(inside, len(test)), book=pct(sum(c["band"] for c in test), len(test)),
                         rand=100.0 * sum(c["rand"] for c in test) / len(test))
    return res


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
            pp = piv[k - len(cand["piv"]):k]
            sg = -cand["side"] if cand["kind"] == "C" else cand["side"]
            x = [sg * q.p for q in pp]
            xn = sg * nxt.p
            if cand["kind"] == "W3":
                ratio = (xn - x[2]) / max(x[1] - x[0], 1e-9)
                tr = (nxt.i - pp[2].i) / max(pp[1].i - pp[0].i, 1)
            elif cand["kind"] == "W5":
                ratio = (xn - x[4]) / max(x[3] - x[0], 1e-9)
                tr = (nxt.i - pp[4].i) / max(pp[1].i - pp[0].i, 1)
            else:
                ratio = (x[7] - xn) / max(x[5] - x[6], 1e-9)
                tr = (nxt.i - pp[7].i) / max(pp[6].i - pp[5].i, 1)
            out.append(dict(kind=cand["kind"], frame=frame, ratio=ratio, tr=tr, invalid=invalid, band=band, time=time_ok, reach=reach,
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
    wp.set_cal(None)                      # الأعمدة «النظرية» تقاس بنسب الكتب بدون أي معايرة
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
        daily_bars = bars
    cases += daily_cases
    ratios = fit(cases)
    hold = holdout(cases, random.Random(7))
    intraday = fit([c for c in cases if c["frame"] != "D"])      # الأسبوعي نختبره بنسب ما شافت اليومي
    wk_book = weekly(daily_bars)
    wp.set_cal(intraday)
    wk = weekly(daily_bars)
    wp.set_cal(None)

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
    L += ["", "## نسب تاريخية (تُستخدم في الإسقاط)", "",
          "| النوع | العدد | نسبة الموجة التالية (25% / وسيط / 75%) | نسبة الزمن | المرجع النظري |", "|---|---|---|---|---|"]
    book = {"W3": "1.618 من الموجة 1", "W5": "0.618 من (0→3)", "C": "1.618 من A"}
    for kind, row in ratios.items():
        L.append(f"| {kind} | {row['n']} | {row['r'][0]:.2f} / {row['r'][1]:.2f} / {row['r'][2]:.2f} | "
                 f"{row['t'][0]:.2f} / {row['t'][1]:.2f} / {row['t'][2]:.2f} | {book[kind]} |")
    L += ["", "اختبار خارج العينة (نصف يعاير ونصف يختبر): نسبة نهايات الموجات اللي وقعت داخل النطاق", "",
          "| النوع | حالات الاختبار | نطاق تاريخي (ربعي 25-75، المفروض ~50%) | نطاق الكتب | نطاق عشوائي |", "|---|---|---|---|---|"]
    for kind, h in hold.items():
        L.append(f"| {kind} | {h['n']} | {h['emp']:.0f}% | {h['book']:.0f}% | {h['rand']:.0f}% |")
    L += ["", "## الخطة الأسبوعية على اليومي (بنسب معايرة من الفريمات الصغيرة فقط)", ""]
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
        if wk_book:
            nb = len(wk_book)
            L.append(f"- بنسب الكتب فقط (بدون معايرة): الاتجاه صح {pct(sum(x['direction'] for x in wk_book), nb):.0f}% "
                     f"| داخل النطاق {pct(sum(x['tube'] for x in wk_book), nb):.0f}%")
    else:
        L.append("ما طلعت أسابيع كافية.")
    L += ["", "قراءة النتائج: لو «النطاق» قريب من «عشوائي» فالنسب ما تضيف شي على التخمين، ولا نعتمد عليها. "
              "الإحصاء على مؤشرات وصناديق أمريكية (SPX وES وSPY وQQQ) لزيادة العينة."]
    os.makedirs(STATS, exist_ok=True)
    with open(os.path.join(STATS, "waves_projection_backtest.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    summary["ratios"] = ratios
    summary["hold"] = hold
    with open(os.path.join(STATS, "waves_projection_backtest.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False)
    print("\n".join(L))


if __name__ == "__main__":
    main()
