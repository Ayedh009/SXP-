# -*- coding: utf-8 -*-
"""موجات إليوت (1-2-3-4-5 و ABC) بقواعد صارمة. يسجل نتائجه ويرسل تنبيهات (جاهز، دخول، نتيجة) لكل المحادثات بما فيها القروب.
إيقاف التنبيهات: WAVES_ALERTS=0 . إيقاف رسائل «جاهز» فقط: WAVES_ARMED=0

القمم والقيعان: زجزاج يثبّت القمة أو القاع بعد ما السعر ينعكس 2×ATR، ولا ينظر للمستقبل.
ثلاثة إعدادات، كل واحدة تنتظر إغلاق شمعة خلف مستوى:
  W3  موجة 3: بعد 0-1-2 صحيحة. دخول بإغلاق خلف نهاية الموجة 1، هدف 1.618 من الموجة 1
  W5  موجة 5: بعد 0-1-2-3-4 صحيحة. دخول بإغلاق خلف نهاية الموجة 3، هدف 0.618 من مسافة الموجات 1-3
  C   موجة C: بعد دفعة كاملة 5 موجات ثم A و B. دخول بإغلاق خلف نهاية A عكس الدفعة، هدف 1.618 من A
الأهداف ثابتة من البداية (مساواة C مع A تعطي عائد أقل من المخاطرة غالباً)، وما نغيرها حسب النتائج.

القواعد الصارمة (أي نموذج يكسر واحدة منها يُلغى):
  • الموجة 2 ما ترجع لبداية الموجة 1
  • الموجة 3 ما تكون الأقصر بين 1 و3 و5 (في W3 و W5 نشترط 3 ≥ 1)
  • الموجة 4 ما تدخل منطقة الموجة 1
  • في ABC: B ما تتجاوز نهاية الدفعة، وترجع 38%–89% من A
الإرشادات (فيبوناتشي) ما تلغي النموذج، تنحسب في «الجودة» عشان نشوف بعد شهر هل ترفع النجاح.

التحقق الصارم والدرجات (bots/waves_rules.py، اختباراته tests/test_waves_rules.py):
  • كل نموذج يطلع معه: رقم الموجة ودرجتها، الشروط الصارمة المتحققة، نقطة إبطال العد (بداية الموجة 1)، نطاق الإبطال الصارم
    (نهاية الموجة 1 للـ W5)، وسبب الإلغاء لو انكسر شرط في 2 أو 3 أو 4 (أو B)
  • التركيب الداخلي: ساق دافعة = 5 موجات داخلية، تصحيحية = 3 (أو مثلث). WAVES_INTERNAL=flag (يعلّم) | require (يرفض) | off
  • الفريم الأعلى يؤكد قواعد 2 و4 قبل قبول الترقيم على الأدنى (5→15، 15→60، 60→240). WAVES_HTF=require|flag|off
    ما ينطبق على موجة C (تصحيحية). بيانات الفريم الأعلى القليلة (<40 شمعة) ما تمنع، تتعلّم «غير متاح»
  • الفريمات تتخصص: WAVES_FRAMES=15,60 (مضاعفات 5 دقايق؛ 3 دقايق مو متاحة من مصدر البيانات). الخريطة: WAVES_HTF_MAP=15:60,60:240
  • هدف الموجة 5: نهاية 4 + طول الموجة 1 (WAVES_W5_TARGET=w1)، أو القديم fib = 0.618×(0→3). الامتداد 1.618× يتعلّم، والانقطاع
    (ما تجاوزت قمة 3) يذكر
  • الدرجات: دفعة مكتملة 1-5 = «موجة 1 كبرى»، ثم «2 كبرى» ما ترجع لبدايتها، ثم «3 كبرى» عند تجاوز قمتها، ولو رجعت لبدايتها فهو تصحيح A-B-C

الأوامر: موجات (تشمل حالة العد وسبب الإلغاء) — موجات نتائج
"""
import csv
import json
import os
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import clock
import waves_rules

ZZ_ATR = 2.0                 # انعكاس القمة أو القاع بوحدة ATR
ATR_N = 14
STOP_ATR = 0.25              # الوقف خلف نقطة الإبطال بمقدار 0.25 ATR
MIN_RR = 1.0                 # أقل عائد/مخاطرة لقبول الإعداد
MAX_WAIT = {5: 36, 15: 24, 60: 12}     # أقصى شموع بين تأكيد آخر قمة/قاع وكسر المستوى
MAX_HOLD = {5: 36, 15: 24, 60: 12}     # أقصى شموع بعد الدخول، بعدها يخرج بسعر الإغلاق
LIVE_FRAMES = tuple(int(x) for x in os.getenv("WAVES_FRAMES", "15,60").replace(" ", "").split(",") if x)   # فريمات التحليل، تُخصص بالإعداد
# الفريم الأعلى لتأكيد قواعد الموجتين 2 و4 قبل قبول الترقيم على الفريم الأدنى
HTF_MAP = {5: 15, 15: 60, 60: 240}
for _kv in os.getenv("WAVES_HTF_MAP", "").split(","):
    if ":" in _kv:
        _a, _b = _kv.split(":", 1)
        HTF_MAP[int(_a)] = int(_b)
HTF_MODE = os.getenv("WAVES_HTF", "require")           # require يرفض غير المؤكد | flag يعلّم فقط | off
INTERNAL_MODE = os.getenv("WAVES_INTERNAL", "flag")     # التركيب الداخلي 5/3: flag يعلّم | require يرفض اللي يخالف | off
W5_TARGET = os.getenv("WAVES_W5_TARGET", "w1")          # w1 = نهاية 4 + طول الموجة 1 | fib = نهاية 4 + 0.618×(0→3) (القديم)
REJECTS = {"htf": 0, "internal": 0}
LABEL_FRAME = {5: "5د", 15: "ربع ساعة", 60: "ساعة"}
LABEL_EN = {5: "5m", 15: "15m", 60: "1H"}
KINDS = {"W3": "موجة 3", "W5": "موجة 5", "C": "موجة C"}
SYMBOLS = {"SPX": "%5EGSPC", "ES": "ES=F"}
STATS_DIR = os.getenv("STATS_DIR", "stats")
FIELDS = ["key", "symbol", "frame", "kind", "side", "quality", "trigger", "entry", "stop", "target",
          "exit", "reason", "bars", "R", "pts", "mirror_R", "month"]
INTERVAL = 600               # أقل فاصل بين فحصين (ثانية)
LOCK = threading.RLock()
_LAST = {"t": 0.0}
_CACHE = {}                  # الرمز -> (وقت الجلب، الشموع)


# ───────────────────────── البيانات ─────────────────────────
def resample(bars, minutes):
    """يجمع شموع الخمس دقايق. كل يوم يبدأ من أول شمعة فيه، فشمعة الساعة تبدأ 9:30 لا 9:00."""
    if minutes == 5:
        return [SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c) for c in bars]
    out, key, first = [], None, {}
    for c in bars:
        d = c.t.date()
        anchor = first.setdefault(d, c.t)
        k = (d, int((c.t - anchor).total_seconds() // 60) // minutes)
        if k != key:
            out.append(SimpleNamespace(t=c.t, o=c.o, h=c.h, l=c.l, c=c.c))
            key = k
        else:
            b = out[-1]
            b.h, b.l, b.c = max(b.h, c.h), min(b.l, c.l), c.c
    return out


def closed_only(series, minutes, now):
    """نشيل الشمعة الأخيرة إذا ما أغلقت."""
    if series and series[-1].t + timedelta(minutes=minutes) > now:
        return series[:-1]
    return series


def atr_series(bars, n=ATR_N):
    """متوسط المدى. فجوة الافتتاح ما تدخل في الحساب حتى ما تضخم الرقم."""
    out, trs, prev = [], [], None
    for c in bars:
        if prev is None or prev.t.date() != c.t.date():
            tr = c.h - c.l
        else:
            tr = max(c.h - c.l, abs(c.h - prev.c), abs(c.l - prev.c))
        trs.append(tr)
        window = trs[-n:]
        out.append(sum(window) / len(window))
        prev = c
    return out


def zigzag(bars, atr, mult=ZZ_ATR):
    """قمم وقيعان مؤكدة بالترتيب. كل عنصر: i مكان الشمعة، p السعر، s (+1 قمة، -1 قاع)، at شمعة التأكيد."""
    piv = []
    n = len(bars)
    if n < 3:
        return piv
    hi_i = lo_i = 0
    d = 0                       # 0 لسه ما بدأنا، +1 صعود، -1 هبوط
    ext = 0                     # أعلى قمة (أو أدنى قاع) في الموجة الجارية
    for i in range(1, n):
        c = bars[i]
        thr = mult * atr[i]
        if d == 0:
            if c.h > bars[hi_i].h:
                hi_i = i
            if c.l < bars[lo_i].l:
                lo_i = i
            up = c.h - bars[lo_i].l >= thr
            down = bars[hi_i].h - c.l >= thr
            if up and down:
                up = lo_i < hi_i or (lo_i == hi_i and c.c >= c.o)
                down = not up
            if up:
                piv.append(SimpleNamespace(i=lo_i, p=bars[lo_i].l, s=-1, at=i))
                d, ext = 1, max(range(lo_i, i + 1), key=lambda j: bars[j].h)
            elif down:
                piv.append(SimpleNamespace(i=hi_i, p=bars[hi_i].h, s=1, at=i))
                d, ext = -1, min(range(hi_i, i + 1), key=lambda j: bars[j].l)
        elif d == 1:
            if c.h > bars[ext].h:
                ext = i
            elif bars[ext].h - c.l >= thr:
                piv.append(SimpleNamespace(i=ext, p=bars[ext].h, s=1, at=i))
                d, ext = -1, min(range(ext + 1, i + 1), key=lambda j: bars[j].l)
        else:
            if c.l < bars[ext].l:
                ext = i
            elif c.h - bars[ext].l >= thr:
                piv.append(SimpleNamespace(i=ext, p=bars[ext].l, s=-1, at=i))
                d, ext = 1, max(range(ext + 1, i + 1), key=lambda j: bars[j].h)
    return piv


# ───────────────────────── النماذج ─────────────────────────
def _w3(p):
    if len(p) < 3:
        return None
    p0, p1, p2 = p[-3:]
    s = 1 if p0.s < 0 else -1
    x0, x1, x2 = s * p0.p, s * p1.p, s * p2.p
    w1 = x1 - x0
    if w1 <= 0 or x2 <= x0:                         # الموجة 2 ما ترجع لبداية 1
        return None
    r2 = (x1 - x2) / w1
    q = int(0.382 <= r2 <= 0.786)
    return dict(kind="W3", side=s, level=s * x1, base=s * x2, target=s * (x2 + 1.618 * w1), last=p2, q=q, piv=p[-3:])


def _w5(p):
    if len(p) < 5:
        return None
    s = 1 if p[-5].s < 0 else -1
    x = [s * q.p for q in p[-5:]]
    w1, w3 = x[1] - x[0], x[3] - x[2]
    if w1 <= 0 or w3 < w1 or x[2] <= x[0] or x[3] <= x[1] or x[4] <= x[1]:
        return None
    r2, r4 = (x[1] - x[2]) / w1, (x[3] - x[4]) / w3
    q = int(0.382 <= r2 <= 0.786) + int(0.236 <= r4 <= 0.5) + int(w3 >= 1.618 * w1)
    tgt = x[4] + (w1 if W5_TARGET == "w1" else 0.618 * (x[3] - x[0]))
    return dict(kind="W5", side=s, level=s * x[3], base=s * x[4], target=s * tgt, ext_target=s * (x[4] + 1.618 * w1),
                last=p[-1], q=q, piv=p[-5:])


def _c(p):
    if len(p) < 8:
        return None
    s = 1 if p[-8].s < 0 else -1
    x = [s * q.p for q in p[-8:]]                   # 0..5 الدفعة، 6 = A، 7 = B
    w1, w3, w5, a = x[1] - x[0], x[3] - x[2], x[5] - x[4], x[5] - x[6]
    if min(w1, w3, w5, a) <= 0 or w3 < min(w1, w5):
        return None
    if x[2] <= x[0] or x[3] <= x[1] or x[4] <= x[1] or x[5] <= x[3] or x[7] >= x[5]:
        return None
    rb = (x[7] - x[6]) / a
    if not 0.382 <= rb <= 0.886:
        return None
    q = int(0.5 <= rb <= 0.786) + int(a >= 0.236 * (x[5] - x[0]))
    return dict(kind="C", side=-s, level=s * x[6], base=s * x[7], target=s * (x[7] - 1.618 * a), last=p[-1], q=q, piv=p[-8:])


def candidates(p):
    return [c for c in (_w3(p), _w5(p), _c(p)) if c]


def plan(cand, atr, entry):
    """الوقف والهدف من النموذج. يرجع None إذا العائد/المخاطرة ضعيف."""
    t = cand["side"]
    stop = cand["base"] - t * STOP_ATR * atr
    risk, reward = t * (entry - stop), t * (cand["target"] - entry)
    if risk <= 0 or reward <= 0 or reward / risk < MIN_RR:
        return None
    return stop, cand["target"], reward / risk


# ───────────────────────── المحاكاة ─────────────────────────
def simulate(bars, i, t, entry, stop, target, frame, intraday):
    """يمشي من الشمعة التالية للدخول. إذا لمس الوقف والهدف بنفس الشمعة نحسبها خسارة."""
    risk = abs(entry - stop)
    for j in range(i + 1, len(bars)):
        b, prev = bars[j], bars[j - 1]
        exit_, why = None, None
        if intraday and b.t.date() != prev.t.date():
            exit_, why = prev.c, "نهاية اليوم"
        elif t * (b.o - stop) <= 0:
            exit_, why = b.o, "وقف"
        elif t * (b.o - target) >= 0:
            exit_, why = b.o, "هدف"
        else:
            worst, best = (b.l, b.h) if t > 0 else (b.h, b.l)
            if t * (worst - stop) <= 0:
                exit_, why = stop, "وقف"
            elif t * (best - target) >= 0:
                exit_, why = target, "هدف"
            elif j - i >= MAX_HOLD[frame]:
                exit_, why = b.c, "وقت"
        if exit_ is not None:
            pts = t * (exit_ - entry)
            return dict(exit=exit_, reason=why, bars=j - i, pts=pts, R=pts / risk)
    return dict(exit=None, reason="مفتوحة", bars=len(bars) - 1 - i, pts=None, R=None)


def broken(seg, t, base):
    """السعر كسر نقطة الإبطال (قاع الموجة 2 أو 4، أو قمة B) بعد تثبيتها."""
    if not seg:
        return False
    return min(b.l for b in seg) <= base if t > 0 else max(b.h for b in seg) >= base


def prep_htf(series, minutes):
    """يجهز الفريم الأعلى مرة وحدة: الشموع، القمم والقيعان (زجزاج سببي)، والمتوسط."""
    if len(series) < 40:
        return None
    atr = atr_series(series)
    return dict(bars=series, min=minutes, piv=zigzag(series, atr), atr=atr)


def htf_status(htf, cand, tclose):
    """هل الفريم الأعلى يؤكد قواعد 2 و4 لنفس الاتجاه عند وقت tclose؟ يرجع (True|False|None، نص). None = ما ينطبق أو بيانات قليلة."""
    if cand["kind"] == "C":
        return None, "موجة C تصحيحية: التأكيد من الفريم الأعلى غير مطبق"
    if not htf:
        return None, "بيانات الفريم الأعلى قليلة"
    m = timedelta(minutes=htf["min"])
    k = 0
    while k < len(htf["piv"]) and htf["bars"][htf["piv"][k].at].t + m <= tclose:
        k += 1
    p = htf["piv"][max(k - 8, 0):k]
    same = [c for c in candidates(p) if c["kind"] in ("W3", "W5") and c["side"] == cand["side"]]
    name = LABEL_FRAME.get(htf["min"], f"{htf['min']}د")
    if same:
        c = same[-1]
        seg = [b for b in htf["bars"][c["last"].i + 1:] if b.t + m <= tclose]
        if broken(seg, c["side"], c["base"]):
            return False, f"الفريم الأعلى ({name}): انكسر قاع الموجة {2 if c['kind'] == 'W3' else 4}"
        return True, (f"الفريم الأعلى ({name}) يؤكد الاتجاه: عده الحالي {KINDS[c['kind']]} "
                      f"وقواعد 2 و4 سليمة والقاع ({c['base']:,.1f}) ما انكسر")
    if any(c["side"] == -cand["side"] for c in candidates(p) if c["kind"] in ("W3", "W5")):
        return False, f"الفريم الأعلى ({name}) عكس الاتجاه"
    return False, f"الفريم الأعلى ({name}) ما فيه عد دافع صحيح باتجاهه"


def _vet(cand, bars, atr, i, frame, htf):
    """فلاتر الإشارة: الفريم الأعلى والتركيب الداخلي. يرجع (مقبول، معلومات تنضاف للنموذج)."""
    info = {}
    if HTF_MODE != "off":
        ok, txt = htf_status(htf, cand, bars[i].t + timedelta(minutes=frame))
        info.update(htf=ok, htf_text=txt)
        if HTF_MODE == "require" and ok is False:
            REJECTS["htf"] += 1
            return False, info
    if INTERNAL_MODE != "off":
        sd = waves_rules.cand_internal(cand, bars, atr, zigzag)
        info.update(internal=sd["status"], internal_waves=sd["waves"])
        if INTERNAL_MODE == "require" and sd["status"] == "fail":
            REJECTS["internal"] += 1
            return False, info
    return True, info


def scan(bars, frame, intraday=False, mult=ZZ_ATR, htf=None):
    """يرجع (الصفقات، الجاهزة). الجاهزة نماذج مكتملة تنتظر كسر المستوى عند آخر شمعة."""
    if len(bars) < 40:
        return [], []
    atr = atr_series(bars)
    piv = zigzag(bars, atr, mult)
    done, trades, k = set(), [], 0
    n = len(bars)
    for i in range(n):
        while k < len(piv) and piv[k].at <= i:
            k += 1
        if k < 3:
            continue
        for cand in candidates(piv[max(k - 8, 0):k]):
            key = (cand["kind"], cand["last"].i)
            if key in done or i - cand["last"].at > MAX_WAIT[frame] or i <= cand["last"].i:
                continue
            t = cand["side"]
            if t * (bars[i].c - cand["level"]) <= 0:
                continue
            done.add(key)
            if broken(bars[cand["last"].i + 1:i + 1], t, cand["base"]):
                continue                                # السعر كسر نقطة الإبطال قبل الدخول
            if intraday and i + 1 < n and bars[i + 1].t.date() != bars[i].t.date():
                continue                                # آخر شمعة في الجلسة، ما نفتح صفقة عليها
            made = plan(cand, atr[i], bars[i].c)
            if not made:
                continue
            good, info = _vet(cand, bars, atr, i, frame, htf)
            if not good:
                continue
            stop, target, rr = made
            entry = bars[i].c
            res = simulate(bars, i, t, entry, stop, target, frame, intraday)
            mirror = simulate(bars, i, -t, entry, 2 * entry - stop, 2 * entry - target, frame, intraday)
            trades.append(dict(kind=cand["kind"], frame=frame, side=t, quality=cand["q"], t=bars[i].t,
                               entry=entry, stop=stop, target=target, rr=rr, mirror_R=mirror["R"], piv=cand["piv"],
                               level=cand["level"], cand=cand, count=waves_rules.best_count(piv[max(k - 8, 0):k]),
                               ext_target=cand.get("ext_target"), **info, **res))
    armed = []
    if k >= 3:
        for cand in candidates(piv[max(k - 8, 0):k]):
            key = (cand["kind"], cand["last"].i)
            if key in done or n - 1 - cand["last"].at > MAX_WAIT[frame]:
                continue
            t = cand["side"]
            if broken(bars[cand["last"].i + 1:], t, cand["base"]):
                continue
            made = plan(cand, atr[-1], cand["level"])
            if made:
                good, info = _vet(cand, bars, atr, n - 1, frame, htf)
                if good:
                    armed.append(dict(cand, stop=made[0], target=made[1], rr=made[2], frame=frame,
                                      count=waves_rules.best_count(piv[max(k - 8, 0):k]),
                                      degree=waves_rules.degree_state(piv[:k]), **info))
    return trades, armed


# ───────────────────────── الإحصاء ─────────────────────────
def summarize(rows):
    """rows: صفقات منتهية (فيها R و mirror_R و rr). يرجع إحصاء مختصر أو None."""
    rows = [r for r in rows if r.get("R") is not None]
    if not rows:
        return None
    n = len(rows)
    wins = sum(r["R"] > 0 for r in rows)
    mean = sum(r["R"] for r in rows) / n
    mirror = [r["mirror_R"] for r in rows if r.get("mirror_R") is not None]
    sd = (sum((r["R"] - mean) ** 2 for r in rows) / max(n - 1, 1)) ** 0.5
    return dict(n=n, wins=wins, win=wins / n * 100, avg=mean, sum=mean * n, se=sd / n ** 0.5,
                mirror=sum(mirror) / len(mirror) if mirror else None,
                be=100 / (1 + sum(r["rr"] for r in rows) / n))


def row_of(symbol, tr):
    month = tr["t"].strftime("%Y-%m")
    return dict(key=f"{symbol}|{tr['frame']}|{tr['kind']}|{tr['t'].isoformat()}", symbol=symbol,
                frame=tr["frame"], kind=tr["kind"], side="CALL" if tr["side"] > 0 else "PUT",
                quality=tr["quality"], trigger=tr["t"].isoformat(), entry=round(tr["entry"], 2),
                stop=round(tr["stop"], 2), target=round(tr["target"], 2), exit=round(tr["exit"], 2),
                reason=tr["reason"], bars=tr["bars"], R=round(tr["R"], 3), pts=round(tr["pts"], 2),
                mirror_R="" if tr["mirror_R"] is None else round(tr["mirror_R"], 3), month=month)


def run_all(bars5, symbol, frames, now=None, intraday=False):
    """كل الفريمات على شموع الخمس. now: نحذف الشمعة الجارية في التشغيل الحي."""
    out, armed = [], []
    for frame in frames:
        series = resample(bars5, frame)
        if now is not None:
            series = closed_only(series, frame, now)
        hm = HTF_MAP.get(frame)
        hs = None
        if hm and HTF_MODE != "off":
            hser = resample(bars5, hm)
            hs = prep_htf(closed_only(hser, hm, now) if now is not None else hser, hm)
        trades, ready = scan(series, frame, intraday, htf=hs)
        for it in trades + ready:
            it["series"] = series
        out += trades
        armed += ready
    return out, armed


# ───────────────────────── التسجيل الحي ─────────────────────────
def _path(name):
    return os.path.join(STATS_DIR, name)


def _log(symbol):
    return _path(f"waves_{symbol.lower()}.csv")


def _read(symbol):
    try:
        with open(_log(symbol), encoding="utf-8", newline="") as fh:
            return [r for r in csv.DictReader(fh) if r.get("key")]
    except OSError:
        return []


def _append(symbol, rows):
    os.makedirs(STATS_DIR, exist_ok=True)
    new = not os.path.exists(_log(symbol))
    with open(_log(symbol), "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def _start(symbol, now):
    """بداية التجربة الحية لهذا الرمز. الصفقات قبلها تُهمل، حتى تكون النتائج على الوقت الحقيقي فقط."""
    path = _path(f"waves_{symbol.lower()}_start.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            return datetime.fromisoformat(fh.read().strip())
    except (OSError, ValueError):
        os.makedirs(STATS_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(now.isoformat())
        return now


def fetch(api, symbol, rng="1mo", ttl=300):
    """شموع الخمس دقايق من Yahoo. ما نخرب سطر التوقيت اللي تحت الرسائل."""
    hit = _CACHE.get((symbol, rng))
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    saved = dict(clock.LAST)
    try:
        cs = api._fetch(symbol, "5m", rng)
    finally:
        clock.LAST.clear()
        clock.LAST.update(saved)
    bars = [c for c in cs if int(c.t.timestamp()) % 300 == 0]
    _CACHE[(symbol, rng)] = (time.time(), bars)
    return bars


_BASIS = {"v": None}


def bars_for(api, symbol, ttl=300):
    """شموع الرمز. ES يتحول لمعيار SPX (نطرح الأساس = ES − SPX عند آخر شمعة مشتركة) لأنه يتداول SPX."""
    import waves_plan
    bars = fetch(api, SYMBOLS[symbol], ttl=ttl)
    if symbol != "ES" or not bars:
        waves_plan.BASIS["v"] = _BASIS["v"] = None
        return bars
    spx = fetch(api, SYMBOLS["SPX"], ttl=ttl)
    basis = None
    if spx:
        last = spx[-1]
        match = next((b for b in reversed(bars) if b.t == last.t), None)
        if match is not None and abs(match.c - last.c) < 200:
            basis = match.c - last.c
    waves_plan.BASIS["v"] = _BASIS["v"] = basis
    if basis is None:
        return bars
    return [SimpleNamespace(t=b.t, o=b.o - basis, h=b.h - basis, l=b.l - basis, c=b.c - basis) for b in bars]


def label(symbol):
    b = _BASIS["v"]
    return f"SPX (محسوب من ES، الأساس {b:+.1f})" if symbol == "ES" and b is not None else symbol


def which(ns):
    return "ES" if getattr(ns, "night", None) else "SPX"


# ───────────────────────── الرسم ─────────────────────────
def explain(item, symbol="SPX"):
    """سطر مختصر: وين وصلنا ووين المتوقع (التفاصيل الكاملة في waves_plan.details)."""
    import waves_plan
    known, pts = waves_plan.enrich(item, symbol)
    done = {"W3": "موجة 1 و2 مكتملة", "W5": "موجات 1 إلى 4 مكتملة", "C": "دفعة 5 موجات ثم A وB مكتملة"}[item["kind"]]
    main = [p for p in pts if p["group"] == "main"]
    nxt = " ثم ".join(f"{p['name']} عند {p['price']:,.1f}" for p in main)
    return f"📐 الحين: {done}\nالمتوقع: {nxt}"


def draw_png(item, symbol):
    import waves_plan
    return waves_plan.draw(item, symbol)


def _chats(chat=None):
    if chat:
        return [str(chat)]
    return [c.strip() for c in os.getenv("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]


def send_photo(png, caption, chat=None, reply_to=None):
    """يرسل الصورة لكل المحادثات (أو محادثة وحدة). يرجع رقم آخر رسالة."""
    import requests
    token, sent = os.getenv("TELEGRAM_TOKEN", ""), None
    extra = {}
    if reply_to:
        extra["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    for cid in _chats(chat):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                              data={"chat_id": cid, "caption": clock.stamped(caption)[:1000], **extra},
                              files={"photo": ("waves.png", png, "image/png")}, timeout=40)
            if r.ok:
                sent = r.json()["result"]["message_id"]
        except Exception as e:
            print("waves photo:", type(e).__name__, e)
    return sent


def diagnosis(bars5, now=None):
    """حالة العد الحالية لكل فريم: أفضل عد، شروطه، أو سبب الإلغاء، والدرجة الكبرى."""
    L = []
    for frame in LIVE_FRAMES:
        series = resample(bars5, frame)
        if now is not None:
            series = closed_only(series, frame, now)
        if len(series) < 40:
            L.append(f"⏱ {LABEL_FRAME.get(frame, frame)}: شموع قليلة")
            continue
        piv = zigzag(series, atr_series(series))
        c = waves_rules.best_count(piv[-8:])
        d = waves_rules.degree_state(piv)
        L.append(f"⏱ {LABEL_FRAME.get(frame, frame)}:\n" + waves_rules.describe(c, frame, d))
    return "\n".join(L)


def send_charts(api, ns, chat=None, send=None):
    """أمر «موجات»: صورة لكل نموذج جاهز حالياً."""
    if not ns:
        return
    symbol = which(ns)
    bars = bars_for(api, symbol)
    _, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
    if send:
        try:
            send("〰️ حالة العد الموجي — " + label(symbol) + "\n" + diagnosis(bars, ns.now) +
                 f"\n(مرفوض بسبب الفريم الأعلى: {REJECTS['htf']} | بسبب التركيب الداخلي: {REJECTS['internal']})", chat)
        except Exception as e:
            print("waves diagnosis:", type(e).__name__, e)
    for a in armed:
        try:
            import waves_plan
            sent = send_photo(draw_png(a, symbol), _msg_armed(symbol, a) + "\n" + explain(a, symbol), chat)
            if sent and send:
                send(waves_plan.details(a, symbol), chat, sent)
        except Exception as e:
            print("waves chart:", type(e).__name__, e)


def _alerts_path():
    return _path("waves_alerts.json")


def _load_alerts():
    try:
        with open(_alerts_path(), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    for k, v in (("entry", {}), ("silent", []), ("armed", []), ("exit", []), ("info", {}), ("log", [])):
        d.setdefault(k, v)
    return d


def _save_alerts(d):
    d["silent"], d["armed"], d["exit"] = d["silent"][-400:], d["armed"][-400:], d["exit"][-400:]
    d["log"] = d["log"][-80:]
    if len(d["info"]) > 100:
        d["info"] = dict(list(d["info"].items())[-100:])
    if len(d["entry"]) > 400:
        d["entry"] = dict(list(d["entry"].items())[-400:])
    os.makedirs(STATS_DIR, exist_ok=True)
    with open(_alerts_path(), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False)


def _key(symbol, tr):
    return f"{symbol}|{tr['frame']}|{tr['kind']}|{tr['t'].isoformat()}"


def _side(t):
    return "🟢 كول CALL" if t > 0 else "🔴 بوت PUT"


def parent_note(a):
    """لو نموذج موجة 3 يبدأ من نفس قاع الموجة 4 في عد موجة 5 جارٍ: هو موجة 3 فرعية داخل 5، والعد واحد مو اثنين."""
    c, cand = a.get("count"), a.get("cand") or a
    if (a["kind"] == "W3" and c and c.get("ok") and c["kind"] == "W5" and c.get("p4") is not None
            and abs(cand["piv"][0].p - c["p4"]) < 1e-6):
        return c
    return None


def median_target(a):
    """هدف الموجة 3 بوسيط التاريخ (نفس رقم المسار المتوقع)، أو None لو ما فيه معايرة."""
    if a["kind"] != "W3":
        return None
    try:
        import waves_plan
        row = waves_plan.cal("W3")
    except Exception:
        return None
    if not row:
        return None
    t = a["side"]
    x = [t * q.p for q in (a.get("cand") or a)["piv"]]
    return t * (x[2] + row["r"][1] * (x[1] - x[0]))


def _wave_lines(it):
    """أسطر الموجة: رقمها ودرجتها، الشروط الصارمة، نقطة الإبطال، الفريم الأعلى، التركيب الداخلي، ملاحظات الهدف."""
    L = []
    c = it.get("count")
    par = parent_note(it)
    if par:
        L.append(f"🔢 هذا النموذج موجة 3 فرعية داخل الموجة 5 الجارية (بدأت من قاع الموجة 4 عند {par['p4']:,.1f})")
        L.append(f"✅ الشروط الصارمة للعد الأكبر: " + "، ".join(t for t, ok in par["checks"] if ok))
        L.append(f"⛔ إبطال العد الأكبر: {par['invalid']:,.1f} | هدف الموجة 5 (نهاية 4 + طول 1): {par['target']:,.1f}"
                 f"، امتداد 1.618× عند {par['ext_target']:,.1f}")
        if it.get("degree"):
            L.append("🧭 الدرجة الكبرى: " + it["degree"]["text"])
    elif c:
        L.append(waves_rules.describe(c, it["frame"], it.get("degree")))
    if it.get("htf_text"):
        L.append(("✅ " if it.get("htf") else "⚠️ " if it.get("htf") is False else "ℹ️ ") + it["htf_text"])
    st = it.get("internal")
    if st == "ok":
        L.append("✅ التركيب الداخلي: دفعية 5 موجات وتصحيحية 3 موجات")
    elif st == "fail":
        bad = [f"{waves_rules.WAVE_NAME[n]}: {r['text']}" for n, r in it.get("internal_waves", []) if r["status"] == "fail"]
        L.append("⚠️ التركيب الداخلي يخالف: " + "، ".join(bad[:2]))
    elif st == "unclear":
        L.append("ℹ️ التركيب الداخلي غير حاسم (شموع قليلة داخل الموجات)")
    if it["kind"] == "W5":
        ext = it.get("ext_target")
        L.append("🎯 الهدف = نهاية الموجة 4 + طول الموجة 1"
                 + (f"؛ امتداد 1.618× عند {ext:,.1f}" if ext else "")
                 + "؛ لو ما تجاوزت قمة الموجة 3 فهي منقطعة وتنتهي الدفعة")
    return "\n".join(L)


def _target_line(a):
    """وقف وهدف: لموجة 3 نعرض هدف الوسيط التاريخي وهدف فيبوناتشي الممتد، والعائد/المخاطرة لكل منهما."""
    risk = abs(a["level"] - a["stop"]) or 1e-9
    med = median_target(a)
    if med is not None and a["side"] * (med - a["level"]) > 0:
        r_med = abs(med - a["level"]) / risk
        return (f"وقف {a['stop']:,.1f} | هدف متوقع (وسيط التاريخ) {med:,.1f} → عائد/مخاطرة {r_med:.1f}\n"
                f"هدف ممتد (1.618×) {a['target']:,.1f} → عائد/مخاطرة {a['rr']:.1f} (لو تمددت الموجة)")
    return f"وقف {a['stop']:,.1f} | هدف {a['target']:,.1f} | عائد/مخاطرة {a['rr']:.1f}"


def _msg_armed(symbol, a):
    way = "فوق" if a["side"] > 0 else "تحت"
    return (f"〰️ موجات إليوت (تجريبي) — {label(symbol)}\n"
            f"👀 نموذج {KINDS[a['kind']]} جاهز على {LABEL_FRAME[a['frame']]}\n"
            f"ينتظر إغلاق شمعة {way} {a['level']:,.1f}\n"
            + _target_line(a) + "\n" + _wave_lines(a))


def _msg_entry(symbol, tr):
    return (f"〰️ موجات إليوت (تجريبي) — {label(symbol)}\n"
            f"{_side(tr['side'])} — {KINDS[tr['kind']]} — {LABEL_FRAME[tr['frame']]}\n"
            f"الدخول {tr['entry']:,.1f} | الوقف {tr['stop']:,.1f} | الهدف {tr['target']:,.1f}\n"
            f"عائد/مخاطرة {tr['rr']:.1f} | جودة {tr['quality']}\n" + _wave_lines(tr))


def _msg_exit(symbol, row):
    won = float(row["R"]) > 0
    return (f"〰️ موجات إليوت (تجريبي) — {label(symbol)}\n"
            f"{'✅ ربحت' if won else '❌ خسرت'} {row['side']} {KINDS[row['kind']]}: "
            f"{row['reason']} عند {float(row['exit']):,.1f}\n"
            f"{float(row['pts']):+.1f} نقطة ({float(row['R']):+.2f}R) بعد {row['bars']} شمعة")


def _announce(send, text, item, symbol):
    """صورة الموجات مع وصف مختصر، ثم رسالة بتفاصيل الحساب والمصادر. لو فشل الرسم يرسل النص لحاله."""
    import waves_plan
    try:
        sent = send_photo(draw_png(item, symbol), text + "\n" + explain(item, symbol))
        if sent:
            try:
                send(waves_plan.details(item, symbol), reply_to=sent)
            except Exception as e:
                print("waves details:", type(e).__name__, e)
            return sent
    except Exception as e:
        print("waves chart:", type(e).__name__, e)
    return send(text)


def _log_alert(st, kind, text, ns):
    """سجل مختصر للتنبيهات تقرأه لوحة الويب (آخر 80 تنبيه)."""
    lines = [l for l in text.splitlines() if l.strip()][1:4]
    st["log"].append(dict(t=ns.now.isoformat(), kind=kind, text=" | ".join(lines)))


def _send_alerts(send, symbol, ns, trades, armed, fresh, start):
    """ينبّه: نموذج جاهز، ثم الدخول، ثم النتيجة. كل تنبيه مرة واحدة فقط، ورسائل قديمة ما تنرسل."""
    if send is None or os.getenv("WAVES_ALERTS", "1") == "0":
        return
    st = _load_alerts()
    first = not os.path.exists(_alerts_path())
    akey = lambda x: f"{symbol}|{x['frame']}|{x['kind']}|{x['side']}|{x['level']:.1f}"
    now_keys = {akey(a) for a in armed}
    fired = {akey(tr) for tr in trades}
    for k, inf in list(st["info"].items()):                  # نموذج أُرسل «جاهز» ثم اختفى بدون دخول = ملغي أو انتهت مهلته
        if not k.startswith(symbol + "|") or k in now_keys or k in fired:
            if k in fired:
                st["info"].pop(k, None)
            continue
        st["info"].pop(k, None)
        px = getattr(ns, "price", None)
        why = waves_rules.broke_live(inf["kind"], inf["side"], inf["base"],
                                     px if px else inf["base"] + inf["side"], px if px else inf["base"] - inf["side"]) \
            if px else None
        why = why or "انتهت مهلة الانتظار أو انكسر شرط (2 أو 3 أو 4) على الشموع"
        txt = (f"〰️ موجات إليوت (تجريبي) — {label(symbol)}\n🚫 أُلغي نموذج {KINDS[inf['kind']]} على {LABEL_FRAME[inf['frame']]}\n"
               f"السبب: {why}")
        _log_alert(st, "cancel", txt, ns)
        send(txt)
    if os.getenv("WAVES_ARMED", "1") != "0":
        for a in armed:
            k = akey(a)
            if k in st["armed"]:
                continue
            st["armed"].append(k)
            st["info"][k] = dict(kind=a["kind"], side=a["side"], frame=a["frame"], base=a["base"])
            _log_alert(st, "armed", _msg_armed(symbol, a), ns)
            _announce(send, _msg_armed(symbol, a), a, symbol)
    for tr in trades:
        k = _key(symbol, tr)
        if k in st["entry"] or k in st["silent"]:
            continue
        fresh_enough = (ns.now - tr["t"]).total_seconds() <= tr["frame"] * 60 * 2 + 600
        if tr["t"] < start or first or not fresh_enough:
            st["silent"].append(k)          # قديمة أو قبل التشغيل: نسجلها بدون إرسال
            continue
        _log_alert(st, "entry", _msg_entry(symbol, tr), ns)
        st["entry"][k] = _announce(send, _msg_entry(symbol, tr), tr, symbol) or 0
    for row in fresh:
        if row["key"] in st["exit"]:
            continue
        st["exit"].append(row["key"])
        if row["key"] in st["entry"]:       # ما نرسل نتيجة لدخول ما أرسلناه
            _log_alert(st, "exit", _msg_exit(symbol, row), ns)
            send(_msg_exit(symbol, row), reply_to=st["entry"][row["key"]] or None)
    _save_alerts(st)


def _set_live(ns):
    """سعر الليل الحي (SPX تقريباً من العقود) يغذي افتتاح أول يوم في خطة الأسبوع."""
    try:
        import waves_plan
        if ns and getattr(ns, "night", None) and not ns.stale and ns.price:
            waves_plan.LIVE["price"] = float(ns.price)
    except Exception:
        pass


def tick(api, ns, send=None):
    """ينادى كل دورة. يسجل الصفقات اللي انتهت، ويحدّث تقرير الشهر، ويرسل التنبيهات عبر send(text, chat=None, reply_to=None)."""
    _set_live(ns)
    if send is not None and os.getenv("WAVES_WEEKLY", "1") != "0":
        try:                       # خطة الأسبوع ومقارنة الأسبوع المنتهي (ما تحتاج السوق مفتوح)
            import waves_plan
            waves_plan.weekly_tick(api, send, lambda png, cap: send_photo(png, cap),
                                   lambda: fetch(api, SYMBOLS["SPX"]))
        except Exception as e:
            print("waves weekly:", type(e).__name__, e)
    if not ns or ns.stale or time.time() - _LAST["t"] < INTERVAL:
        return
    _LAST["t"] = time.time()
    symbol = which(ns)
    bars = bars_for(api, symbol, ttl=INTERVAL - 30)
    with LOCK:
        start = _start(symbol, ns.now)
        known = {r["key"] for r in _read(symbol)}
        trades, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
        fresh = []
        for tr in trades:
            if tr["R"] is None or tr["t"] < start:
                continue
            row = row_of(symbol, tr)
            if row["key"] not in known:
                fresh.append(row)
        if fresh:
            _append(symbol, fresh)
            write_monthly()
        _send_alerts(send, symbol, ns, trades, armed, fresh, start)


def _all_rows():
    rows = []
    for symbol in SYMBOLS:
        for r in _read(symbol):
            try:
                r["R"], r["mirror_R"] = float(r["R"]), (float(r["mirror_R"]) if r["mirror_R"] != "" else None)
                r["rr"] = abs(float(r["target"]) - float(r["entry"])) / max(abs(float(r["entry"]) - float(r["stop"])), 1e-9)
            except (ValueError, KeyError):
                continue
            rows.append(r)
    return rows


def _fmt(label, s):
    if not s:
        return f"{label}: بدون صفقات"
    mir = "" if s["mirror"] is None else f" | عكسها {s['mirror']:+.2f}R"
    return (f"{label}: {s['n']} صفقة | نجاح {s['win']:.0f}% (التعادل {s['be']:.0f}%) | "
            f"المجموع {s['sum']:+.1f}R | المتوسط {s['avg']:+.2f}R{mir}")


def write_monthly():
    """stats/waves_monthly.md: نتائج كل شهر لكل نوع موجة."""
    rows = _all_rows()
    L = ["# موجات إليوت: النتائج الحية الشهرية", "",
         "تجربة بدون إشارات. R = وحدة المخاطرة (المسافة للوقف). «عكسها» = نفس الصفقة بعكس الاتجاه، لو الموجات "
         "ما فيها قيمة تطلع قريبة منها.", ""]
    if not rows:
        L.append("ما فيه صفقات منتهية للحين.")
    for month in sorted({r["month"] for r in rows}, reverse=True):
        L += [f"## {month}", "", "| الرمز | النوع | العدد | النجاح | التعادل | المجموع R | المتوسط R | عكسها R |",
              "|---|---|---|---|---|---|---|---|"]
        for symbol in SYMBOLS:
            for kind, name in KINDS.items():
                s = summarize([r for r in rows if r["month"] == month and r["symbol"] == symbol and r["kind"] == kind])
                if s:
                    mir = "-" if s["mirror"] is None else f"{s['mirror']:+.2f}"
                    L.append(f"| {symbol} | {name} | {s['n']} | {s['win']:.0f}% | {s['be']:.0f}% | "
                             f"{s['sum']:+.1f} | {s['avg']:+.2f} | {mir} |")
        L.append("")
    os.makedirs(STATS_DIR, exist_ok=True)
    with open(_path("waves_monthly.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


# ───────────────────────── الأوامر ─────────────────────────
def parse(text):
    """يرجع "show" أو "stats" أو None."""
    t = (text or "").strip(" .!؟?،").lower().split("@")[0]
    words = t.split()
    if t in ("خطة الاسبوع", "خطة الأسبوع", "الاسبوع", "الأسبوع", "خطه الاسبوع", "موجات الاسبوع", "موجات الأسبوع", "/week"):
        return "week"
    if not words or words[0] not in ("موجات", "الموجات", "امواج", "الامواج", "/waves"):
        return None
    return "stats" if " ".join(words[1:]) in ("نتائج", "النتائج") else "show"


def stats_text():
    rows = _all_rows()
    L = ["〰️ موجات إليوت: نتائج التجربة الحية (بدون إشارات)"]
    if not rows:
        return L[0] + "\nما فيه صفقات منتهية للحين. الحساب شغال بالخلفية."
    for symbol in SYMBOLS:
        mine = [r for r in rows if r["symbol"] == symbol]
        if not mine:
            continue
        L.append(f"\n{symbol}:")
        for kind, name in KINDS.items():
            s = summarize([r for r in mine if r["kind"] == kind])
            if s:
                L.append("• " + _fmt(name, s))
    L.append("\nالتفاصيل الشهرية: stats/waves_monthly.md")
    return "\n".join(L)


def send_week(api, chat=None, send=None):
    """أمر «خطة الأسبوع»: يرسل خطة الأسبوع الجاري بالرسم، وينشئها إذا ما فيه."""
    import waves_plan
    from datetime import datetime as _dt
    now = _dt.now(waves_plan.NY)
    plan, item, bars = waves_plan.build_plan(api, now)
    if plan["status"] != "ok":
        return send("🗓️ ما وصلت بيانات يومية كافية الحين.", chat) if send else None
    if plan["kind"] == "R":
        send_photo(waves_plan.draw_range(plan, bars), waves_plan.plan_text(plan), chat)
        send_photo(waves_plan.draw_days(plan, bars), waves_plan.days_text(plan), chat)
        send_photo(waves_plan.draw_intraday(plan, bars), waves_plan.intraday_text(plan), chat)
        return
    png = waves_plan.draw(item, "SPX", "| orange = this week", overlay=waves_plan._overlay_plan(plan))
    sent = send_photo(png, waves_plan.plan_text(plan) + "\n" + waves_plan._calib(item), chat)
    if sent and send:
        send(waves_plan.details(item, "SPX"), chat, sent)


def answer(api, ns, cmd):
    _set_live(ns)
    if cmd == "week":
        return "🗓️ خطة الأسبوع: أجهزها وأرسلها بالصورة…"
    if cmd == "stats":
        with LOCK:
            return stats_text()
    if not ns:
        return "⏸️ ما فيه بيانات الحين، أعد المحاولة بعد دقيقة."
    symbol = which(ns)
    bars = bars_for(api, symbol)
    _, armed = run_all(bars, symbol, LIVE_FRAMES, ns.now, intraday=symbol == "SPX")
    L = ["〰️ موجات إليوت (تجربة، بدون إشارات)"]
    for frame in LIVE_FRAMES:
        mine = [a for a in armed if a["frame"] == frame]
        if not mine:
            L.append(f"• {LABEL_FRAME[frame]}: ما فيه نموذج مكتمل ينتظر الكسر")
        for a in mine:
            way = "فوق" if a["side"] > 0 else "تحت"
            L.append(f"• {LABEL_FRAME[frame]} — {KINDS[a['kind']]}: إغلاق {way} {a['level']:,.1f} | "
                     f"وقف {a['stop']:,.1f} | هدف {a['target']:,.1f} (جودة {a['q']})")
    with LOCK:
        rows = _all_rows()
    s = summarize(rows)
    if s:
        L.append("\n" + _fmt("نتائج التجربة", s))
    return "\n".join(L)
