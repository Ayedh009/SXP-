# -*- coding: utf-8 -*-
"""يختبر موجات إليوت (W3 و W5 و C) على آخر 60 يوم من شموع 5 دقايق بنفس دوال البوت.

SPX للنهار (تقفل الصفقة نهاية اليوم) و ES ليل ونهار. فريمات 5 و15 دقيقة وساعة.
«ضابط عشوائي»: نفس البيانات بعد خلط شكل الشموع، يعطينا رقم السوق بدون نماذج، فنعرف وش يطلع صدفة.
«عكسها»: نفس الصفقة بنفس المسافات بعكس الاتجاه.
"""
import csv
import os
import random
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import spx_bot as s
import waves

FRAMES = (5, 15, 60)
SHUFFLES = 12
MARKETS = (("SPX", "%5EGSPC", True), ("ES", "ES=F", False))


def shuffled(bars, seed):
    """نفس الأوقات والفجوات، لكن شكل كل شمعة (جسمها وذيولها) مأخوذ عشوائياً من شموع ثانية."""
    rnd = random.Random(seed)
    shapes = [(c.c - c.o, c.h - max(c.o, c.c), min(c.o, c.c) - c.l) for c in bars]
    out, prev = [], bars[0].o
    for k, c in enumerate(bars):
        gap = c.o - bars[k - 1].c if k else 0.0
        o = prev + gap
        body, up, down = rnd.choice(shapes)
        cl = o + body
        out.append(SimpleNamespace(t=c.t, o=o, h=max(o, cl) + up, l=min(o, cl) - down, c=cl))
        prev = cl
    return out


def pick(rows, frame=None, kind=None, quality=None):
    return [r for r in rows if (frame is None or r["frame"] == frame) and (kind is None or r["kind"] == kind)
            and (quality is None or r["quality"] == quality)]


def verdict(st, ctl):
    if not st or st["n"] < 30:
        return "⚪ قليلة"
    if st["avg"] <= 0:
        return "❌ ما يربح"
    return "✅ أعلى من العشوائي" if st["avg"] - (ctl["avg"] if ctl else 0.0) > 2 * st["se"] else "⚪ مثل العشوائي"


def line(label, st, ctl=None):
    if not st:
        return f"| {label} | 0 | - | - | - | - | - | - |"
    mir = "-" if st["mirror"] is None else f"{st['mirror']:+.2f}"
    base = "-" if not ctl else f"{ctl['avg']:+.2f}"
    return (f"| {label} | {st['n']} | {st['win']:.0f}% / {st['be']:.0f}% | {st['sum']:+.1f} | "
            f"{st['avg']:+.2f} ±{st['se']:.2f} | {mir} | {base} | {verdict(st, ctl)} |")


HEAD = ["| | العدد | نجاح / تعادل | مجموع R | متوسط R | عكسها R | ضابط عشوائي R | الحكم |",
        "|---|---|---|---|---|---|---|---|"]


VARIANTS = (
    ("القديم: بدون فريم أعلى، هدف 5 = 0.618×(0→3)", dict(HTF_MODE="off", INTERNAL_MODE="off", W5_TARGET="fib")),
    ("هدف الموجة 5 = طول الموجة 1", dict(HTF_MODE="off", INTERNAL_MODE="off", W5_TARGET="w1")),
    ("+ تأكيد الفريم الأعلى (قواعد 2 و4)", dict(HTF_MODE="require", INTERNAL_MODE="off", W5_TARGET="w1")),
    ("+ التركيب الداخلي 5/3 إلزامي", dict(HTF_MODE="require", INTERNAL_MODE="require", W5_TARGET="w1")),
)


def run_variant(bars, name, intraday, cfg, frames=FRAMES):
    """يشغل البوت بإعداد معين ويرجع الصفقات المنتهية (ويرجع الإعداد الأصلي)."""
    old = {k: getattr(waves, k) for k in cfg}
    for k, v in cfg.items():
        setattr(waves, k, v)
    try:
        waves.REJECTS.update(htf=0, internal=0)
        trades, _ = waves.run_all(bars, name, frames, None, intraday)
        return [t for t in trades if t["R"] is not None], dict(waves.REJECTS)
    finally:
        for k, v in old.items():
            setattr(waves, k, v)


def variants_section(bars, name, intraday):
    out = ["### مقارنة القواعد الجديدة (كل الفريمات)", "",
           "كل صف يضيف شرطاً على اللي قبله. لو الشرط يحسّن المتوسط بدون ما يقتل عدد الصفقات فهو يفيد، وإلا لا.", "",
           "| الإعداد | العدد | نجاح / تعادل | متوسط R | مجموع R | مرفوض بالفريم الأعلى | مرفوض داخلياً |", "|---|---|---|---|---|---|---|"]
    for label, cfg in VARIANTS:
        rows, rej = run_variant(bars, name, intraday, cfg)
        st = waves.summarize(rows)
        if st:
            out.append(f"| {label} | {st['n']} | {st['win']:.0f}% / {st['be']:.0f}% | {st['avg']:+.2f} ±{st['se']:.2f} | "
                       f"{st['sum']:+.1f} | {rej['htf']} | {rej['internal']} |")
        else:
            out.append(f"| {label} | 0 | - | - | - | {rej['htf']} | {rej['internal']} |")
    rows, _ = run_variant(bars, name, intraday, dict(HTF_MODE="off", INTERNAL_MODE="flag", W5_TARGET="w1"))
    out += ["", "### حسب حالة التركيب الداخلي (بدون إلزام)", "",
            "لو «سليم» ما يتفوق على «يخالف» فالتحقق من الداخل ما يضيف شي.", "", *HEAD]
    for stt, lab in (("ok", "سليم"), ("fail", "يخالف"), ("unclear", "غير حاسم")):
        part = [r for r in rows if r.get("internal") == stt]
        out.append(line(f"التركيب الداخلي {lab}", waves.summarize(part)))
    return out + [""]


def main():
    api = s.Yahoo()
    L = ["# اختبار موجات إليوت على آخر 60 يوم", "",
         "R = وحدة المخاطرة (المسافة للوقف). «نجاح / تعادل» = نسبة الصفقات الرابحة مقابل النسبة اللي تعادل الصفر "
         "بنفس العائد/المخاطرة. المتوسط ± الخطأ المعياري (تقريبي لأن الصفقات المتجاورة متشابهة). "
         "«ضابط عشوائي» = نفس الاختبار على بيانات مخلوطة. الحكم ✅ فقط لو المتوسط موجب وأعلى من الضابط بأكثر من خطأين "
         "معياريين وعدد الصفقات 30 فأكثر.", ""]
    dump = []
    for name, symbol, intraday in MARKETS:
        bars = waves.fetch(api, symbol, "60d", ttl=0)
        if len(bars) < 500:
            L += [f"## {name}", "", "البيانات ما وصلت أو قليلة.", ""]
            continue
        days = len({c.t.date() for c in bars})
        L += [f"## {name}", "", f"{len(bars)} شمعة 5 دقايق، {days} يوم ({bars[0].t:%Y-%m-%d} إلى {bars[-1].t:%Y-%m-%d})", ""]
        trades, _ = waves.run_all(bars, name, FRAMES, None, intraday)
        rows = [dict(t, symbol=name) for t in trades if t["R"] is not None]
        dump += [waves.row_of(name, t) for t in trades if t["R"] is not None]
        control = []
        for k in range(SHUFFLES):
            fake, _ = waves.run_all(shuffled(bars, 1000 + k), name, FRAMES, None, intraday)
            control += [t for t in fake if t["R"] is not None]
        L += ["### حسب الفريم والنوع", ""] + HEAD
        for frame in FRAMES:
            for kind, label in waves.KINDS.items():
                L.append(line(f"{waves.LABEL_FRAME[frame]} — {label}", waves.summarize(pick(rows, frame, kind)),
                              waves.summarize(pick(control, frame, kind))))
            L.append(line(f"{waves.LABEL_FRAME[frame]} — الكل", waves.summarize(pick(rows, frame)),
                          waves.summarize(pick(control, frame))))
        L += ["", "### حسب الجودة (كل الفريمات والأنواع)", "",
              "الجودة = عدد إرشادات فيبوناتشي المتحققة. لو الأرقام ما ترتفع مع الجودة فالإرشادات ما تفيد.", ""] + HEAD
        for q in range(4):
            part = [r for r in rows if r["quality"] == q]
            if part:
                L.append(line(f"جودة {q}", waves.summarize(part), waves.summarize([r for r in control if r["quality"] == q])))
        try:
            L += [""] + variants_section(bars, name, intraday)
        except Exception as e:
            L += ["", f"مقارنة القواعد الجديدة فشلت: {type(e).__name__}: {e}", ""]
        L += ["", "### حسب الشهر (ربع ساعة وساعة)", "", "| الشهر | العدد | نجاح | مجموع R | متوسط R | عكسها R |", "|---|---|---|---|---|---|"]
        live = [r for r in rows if r["frame"] in waves.LIVE_FRAMES]
        for month in sorted({r["t"].strftime("%Y-%m") for r in live}):
            st = waves.summarize([r for r in live if r["t"].strftime("%Y-%m") == month])
            if st:
                mir = "-" if st["mirror"] is None else f"{st['mirror']:+.2f}"
                L.append(f"| {month} | {st['n']} | {st['win']:.0f}% | {st['sum']:+.1f} | {st['avg']:+.2f} | {mir} |")
        L.append("")
    L += ["## ملاحظات", "",
          "- 60 يوم فقط، وعدد صفقات الموجة 5 وموجة C قليل. لا يكفي للحكم النهائي، ولهذا التجربة الحية شهر كامل.",
          "- الأهداف والقواعد ثابتة من قبل الاختبار، ما انضبطت على هذي الأرقام.",
          "- النتائج بنقاط المؤشر بدون عمولة أو سبريد، وليست أرباح عقود."]
    os.makedirs("stats", exist_ok=True)
    with open("stats/waves_backtest.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    with open("stats/waves_backtest_trades.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, waves.FIELDS)
        w.writeheader()
        w.writerows(dump)
    print("\n".join(L))


if __name__ == "__main__":
    main()
