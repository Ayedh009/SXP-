# -*- coding: utf-8 -*-
"""
بوت تيليجرام لتداول SPX500 (بيانات Yahoo Finance المجانية)
- تقرير ساعي أثناء الجلسة الأمريكية
- تنبيهات الإغلاق قبل 30 و20 و15 و10 دقيقة مع توقع سعر الإغلاق واسترايك مرشح
  (حد الميل يتدرج حسب الوقت المتبقي)
- إشارات: Call/Put من الأوردربلوك والفجوات، وإشارة Rejection Block (RB)
- إشارة اختراق الشمعة الأولى (9:30-9:35): إغلاق شمعة 5 دقائق فوق القمة = كول، تحت القاع = بوت
- سياق QQQ و SPY مع كل إشارة (حتى الفجوات): نسبة التغير + نصيحة كول/بوت/محايد (تنبيه فقط ولا يلغي أي إشارة)
  + إشعار فوري عند تغير اتجاه أحدهما أو تغير الحالة العامة
- إشارة Σ (سيغما) على فريم 5 دقائق: شمعة رفض بذيل طويل مع احتمال + نافذة زمنية + حركة متوقعة
- درجة لكل إشارة (ضعيفة / متوسطة / قوية) من تقاطع RB و OB و FVG وخط الكنترول
- وقف وأهداف موحدة (1R و2R) لكل الصفقات، مع تسجيل توافق الفريم الكبير وسحب السيولة وQQQ/SPY
- سحب السيولة قبل RB، تنبيه إعادة اختبار الصندوق، رسالة إلغاء، تحذير انعكاس
- سجل صفقات + سجل توقعات الإغلاق + سجل Σ (مجلد stats) + أمر /stats + ملخص نهاية اليوم
- تنبيه عند حدوث عطل بدل الصمت، ودمج التنبيهات المتقاربة في رسالة واحدة
- سيناريو عند الطلب: أرسل كول أو بوت أو تحليل (في الخاص أو القروب)
- أوامر يدوية: /report  /status  /stats  /help

المتغيرات البيئية المطلوبة:
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID  (يقبل عدة معرّفات مفصولة بفاصلة)
المتطلبات: pip install requests
"""

import os
import csv
import json
import time
import math
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, time as dtime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import requests

import ask
import clock
import dayplan
import flow
import futures
import follow
import trades_group
import channel
import chart
import digital
import liquidity
import madaa
import miniapp
import waves
import zones
import gamma_feed
import help_text
import opening
import orderflow
import bigopt
import ziad
import gex
import sweep
import hero
import reports

# ───────────────────────── الإعدادات ─────────────────────────
NY = ZoneInfo("America/New_York")
UTC = timezone.utc
# توقيت شارتك المحلي: يُعرض بجانب توقيت نيويورك لتسهيل مطابقة الشموع فقط
LOCAL = ZoneInfo(os.getenv("LOCAL_TZ", "America/Chicago"))
LOCAL_NAME = os.getenv("LOCAL_TZ_NAME", "شيكاغو")

SPX_EPIC, VIX_EPIC = "^GSPC", "^VIX"

OPEN = dtime(9, 30)
CLOSE = dtime(16, 0)
END_WINDOW = dtime(16, 31)   # آخر وقت يعمل فيه البوت بعد الإغلاق (لملخص نهاية اليوم)

# (ساعة، دقيقة، النوع)
SCHEDULE = [
    (9, 30, "report"), (10, 0, "report"), (11, 0, "report"),
    (12, 0, "report"), (13, 0, "report"), (14, 0, "report"),
    (15, 0, "report"),
    (15, 30, "close30"), (15, 40, "close20"),
    (15, 45, "close15"), (15, 50, "close10"),
    (16, 20, "eod"),      # ملخص نهاية اليوم وتسجيل النتائج
]

# ── تنبيهات الإغلاق: الدقائق المتبقية لكل نوع ──
CLOSE_MIN = {"close30": 30, "close20": 20, "close15": 15, "close10": 10}
# حد الميل (بوحدة ATR لشمعة 5 دقائق) يتدرج حسب الوقت المتبقي:
# أقل من هذا الحد = "لا ميل واضح" بدون توصية
CLOSE_THR = {30: 0.25, 20: 0.20, 15: 0.17, 10: 0.14}
CLOSE_SHORT = (20, 10)     # هذه التنبيهات تُرسل بصيغة مختصرة
CANDLE_ALERTS = False      # رسالة «باقي دقيقتين على إغلاق» موقوفة بطلب المستخدم
STRIKE_STEP = 5            # فارق الاسترايك في عقود SPX

# ── وقف وأهداف صفقات OB/FVG (مثل RB: هدفان 1R و2R) ──
OB_STOP_ATR = 0.25         # الوقف = خلف حافة المنطقة (أو ذيل شمعة التأكيد) + 0.25 ATR
OB_MAX_RISK_ATR = 1.2      # أقصى مسافة للوقف عن الدخول
OB_MIN_RISK_ATR = 0.5      # أقل مسافة للوقف عن الدخول

MODEL_VER = "2"            # نسخة النظام الحالي: تُسجَّل في السجلات لفصلها عن القديم
PRED_VER_30 = "3"          # توقع باقي 30 دقيقة: رجوع للمتوسط بدون زخم (backtests/close_forecast.py)

STATE_FILE = os.getenv("STATE_FILE", "state.json")
STATS_DIR = os.getenv("STATS_DIR", "stats")
TRADES_CSV = os.path.join(STATS_DIR, "trades.csv")
PRED_CSV = os.path.join(STATS_DIR, "close_predictions.csv")
SIGMA_CSV = os.path.join(STATS_DIR, "sigma_log.csv")
ASK_CSV = os.path.join(STATS_DIR, "asks.csv")
# يظهر في أول كل رسالة حتى تعرف أي نظام أرسلها
SYSTEM_TAG = "🔵 نظام SPX الأساسي"
LOOP_SECONDS = 45          # دورة المراقبة
CANDLE_WARN_MIN = 2        # تنبيه قبل إغلاق الشمعة بكم دقيقة
CANDLE_FRAMES = ((15, "ربع ساعة"), (60, "ساعة"), (240, "4 ساعات"))
HEAVY_REFRESH = 600        # تحديث البيانات الثقيلة كل 10 دقائق
SIGNAL_COOLDOWN_MIN = 30   # أقل فاصل بين إشارتي أوردربلوك/فجوة في نفس الاتجاه
ERROR_ALERT_GAP = 1800     # أقل فاصل (ثانية) بين تنبيهي عطل متشابهين

# ── إعدادات Rejection Block (عدّل الأرقام هنا لو أردت إشارات أكثر أو أقل) ──
RB_WICK_RATIO = 0.5        # الذيل الطويل >= 50% من مدى الشمعة
RB_BODY_RATIO = 0.35       # الجسم <= 35% من مدى الشمعة
RB_MIN_RANGE_ATR = 0.8     # مدى شمعة الرفض >= 0.8 من ATR (لتجاهل الشموع الصغيرة)
RB_SWING_LOOKBACK = 10     # الرفض عند قاع/قمة محلية آخر 10 شموع
RB_STOP_ATR = 0.25         # الوقف = خلف حافة الصندوق + 0.25 ATR
RB_MIN_RISK_ATR = 0.5      # أقل مسافة للوقف عن الدخول = 0.5 ATR

# ── إعدادات إشارة Σ (سيغما) — تعمل على شموع 5 دقائق فقط ──
SIGMA_ENABLED = True
SIGMA_MIN_PROB = 45        # لا تُرسل الإشارة لو الاحتمال التقديري أقل من هذا الرقم
SIGMA_MAX_PROB = 85        # سقف الاحتمال المعروض

# ── إعدادات اختراق الشمعة الأولى (ORB) ──
ORB_ENABLED = True         # False لإيقاف الإشارة

# ── إعدادات سياق QQQ و SPY ──
CTX_ENABLED = True         # False لإيقاف إضافة QQQ/SPY للرسائل
CTX_SYMBOLS = ("QQQ", "SPY")
CTX_CACHE_SEC = 60         # تحديث نسب QQQ/SPY كل دقيقة تقريباً
CTX_DEADBAND = 0.03        # أقل من ±0.03% لا يغيّر اتجاه السهم (لمنع الإشعارات المتكررة)
CTX_CHANGE_ALERT = True    # إشعار عند تغير اتجاه QQQ أو SPY

TG_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "")
# يمكن وضع أكثر من معرّف مفصولين بفاصلة: 123456789,-1001234567890
TG_CHATS = [c.strip() for c in TG_CHAT.split(",") if c.strip()]

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("spxbot")


# ───────────────────────── جلب البيانات ─────────────────────────
@dataclass
class Candle:
    t: datetime   # وقت فتح الشمعة بتوقيت نيويورك
    o: float
    h: float
    l: float
    c: float
    v: float


class Yahoo:
    """مصدر Yahoo Finance المجاني (بدون حساب)."""
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
    MAP = {"MINUTE": ("1m", "2d"), "MINUTE_5": ("5m", "5d"), "HOUR": ("60m", "1mo"),
           "HOUR_4": ("60m", "3mo"), "DAY": ("1d", "1mo")}

    def _fetch(self, symbol, interval, rng):
        last_err = None
        for host in ("query1", "query2"):
            for attempt in range(2):
                try:
                    r = requests.get(
                        f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}",
                        params={"interval": interval, "range": rng},
                        headers=self.UA, timeout=20)
                    if r.status_code == 429:
                        time.sleep(3)
                        continue
                    r.raise_for_status()
                    res = r.json()["chart"]["result"][0]
                    ts = res.get("timestamp") or []
                    q = res["indicators"]["quote"][0]
                    out = []
                    for i, t in enumerate(ts):
                        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                        if None in (o, h, l, c):
                            continue
                        out.append(Candle(
                            datetime.fromtimestamp(t, tz=UTC).astimezone(NY),
                            o, h, l, c, float((q["volume"][i] or 0))))
                    if interval == "5m" and out:
                        clock.note(symbol, out[-1].t.timestamp(),
                                   res.get("meta", {}).get("regularMarketTime") or out[-1].t.timestamp())
                    return out
                except Exception as e:
                    last_err = e
                    time.sleep(1)
        raise RuntimeError(f"فشل جلب البيانات من Yahoo: {last_err}")

    def candles(self, symbol, resolution, n):
        interval, rng = self.MAP[resolution]
        cs = self._fetch(symbol, interval, rng)
        if resolution == "HOUR_4":   # تجميع كل 4 شموع ساعة في اليوم
            agg, by_day = [], {}
            for c in cs:
                by_day.setdefault(c.t.date(), []).append(c)
            for day in sorted(by_day):
                g = by_day[day]
                for i in range(0, len(g), 4):
                    ch = g[i:i + 4]
                    agg.append(Candle(ch[0].t, ch[0].o, max(x.h for x in ch),
                                      min(x.l for x in ch), ch[-1].c,
                                      sum(x.v for x in ch)))
            cs = agg
        return cs[-n:]


# ───────────────────────── تيليجرام ─────────────────────────
def tg_send(text, chat=None, reply_to=None, markup=None, tag=None):
    """chat=None: إرسال لكل المعرّفات في TELEGRAM_CHAT_ID. أو معرّف واحد محدد."""
    targets = [str(chat)] if chat else TG_CHATS
    sent_id = None
    extra = {}
    if reply_to:
        extra["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    if markup:
        extra["reply_markup"] = markup
    for cid in targets:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                data={"chat_id": cid, "text": clock.stamped(f"{tag or SYSTEM_TAG}\n{text}"),
                      "disable_web_page_preview": True, **extra},
                timeout=15,
            )
            if not r.ok:
                log.warning("تيليجرام رفض الإرسال إلى %s: %s", cid, r.text[:200])
            else:
                sent_id = r.json()["result"]["message_id"]
        except Exception:
            log.exception("فشل إرسال رسالة تيليجرام إلى %s", cid)
    return sent_id


def ziad_send(text, chat, reply_to=None):
    return tg_send(text, chat, reply_to, tag=ziad.TAG)


# ───────────────────────── أدوات حسابية ─────────────────────────
def atr(cs, n=14):
    if len(cs) < 2:
        return 0.0
    trs = []
    for i in range(1, len(cs)):
        trs.append(max(cs[i].h - cs[i].l,
                       abs(cs[i].h - cs[i - 1].c),
                       abs(cs[i].l - cs[i - 1].c)))
    trs = trs[-n:]
    return sum(trs) / len(trs)


def ema(vals, n):
    k = 2.0 / (n + 1)
    e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def htf_bias(cs):
    """+1 صاعد، -1 هابط، 0 محايد (للمعلومة فقط، لا يمنع أي إشارة)"""
    closes = [c.c for c in cs]
    if len(closes) < 30:
        return 0
    e_now, e_prev = ema(closes, 20), ema(closes[:-3], 20)
    if closes[-1] > e_now and e_now > e_prev:
        return 1
    if closes[-1] < e_now and e_now < e_prev:
        return -1
    return 0


def bias_text(b):
    return {1: "صاعد 🟢", -1: "هابط 🔴", 0: "محايد ⚪"}[b]


def group_4h(hours):
    out, key = [], None
    for c in hours:
        kk = (c.t.date(), (c.t.hour * 60 + c.t.minute - 570) // 240)
        if kk != key:
            out.append(Candle(c.t, c.o, c.h, c.l, c.c, c.v))
            key = kk
        else:
            b = out[-1]
            b.h, b.l, b.c = max(b.h, c.h), min(b.l, c.l), c.c
    return out


def main_trend(hours, daily, now, k=2):
    """المسار الرئيسي: اليومي و4 ساعات متفقين (أفضل ما طلع في اختبار السنتين مع الساعة).
    منطقة التصحيح فيبوناتشي بين آخر قمة وقاع على 4 ساعات، ويلغى المسار بإغلاق ساعة
    خلف القمة (للهابط) أو القاع (للصاعد). يعتمد على الشموع المغلقة فقط.
    يرجع dir = 0 إذا المسار غير واضح."""
    done = [c for c in hours if OPEN <= c.t.time() < CLOSE and
            (c.t + timedelta(hours=1) <= now or c.t.date() < now.date() or now.time() >= CLOSE)]
    if not done:
        return None
    last_day = done[-1].t.date()
    today = [c for c in done if c.t.date() == last_day]
    days = [c for c in daily if c.t.date() < last_day][-150:]
    days.append(Candle(today[0].t, today[0].o, max(c.h for c in today),
                       min(c.l for c in today), today[-1].c, 0.0))
    four = group_4h(done[-500:])
    e1, e4, ed = htf_bias(done[-120:]), htf_bias(four[-120:]), htf_bias(days[-120:])
    if not ed or ed != e4:
        return {"dir": 0, "why": "اليومي و4 ساعات مختلفين"}

    bars = four[-120:]
    hi = lo = None                              # (رقم الشمعة، السعر)
    highs, lows = [], []
    for i in range(len(bars)):
        j = i - k
        if j >= k:
            win = bars[j - k:i + 1]
            if bars[j].h >= max(x.h for x in win):
                hi = (j, bars[j].h)
                highs.append(bars[j].h)
            if bars[j].l <= min(x.l for x in win):
                lo = (j, bars[j].l)
                lows.append(bars[j].l)
    down = ed < 0
    pivot = hi if down else lo
    if not pivot:
        return {"dir": 0, "why": "ما فيه قمة وقاع واضحين"}
    flip, price = pivot[1], done[-1].c
    if (price > flip) if down else (price < flip):
        return {"dir": 0, "why": f"انكسرت {'آخر قمة' if down else 'آخر قاع'} {f(flip)}"}
    after = bars[pivot[0]:]
    end = min(x.l for x in after) if down else max(x.h for x in after)
    fib = [end + r * (flip - end) for r in (0.382, 0.5, 0.618)]
    # دعم سابق انكسر وصار مقاومة (أو العكس)، أقرب واحد للسعر
    if down:
        old = [x for x in lows if price < x < flip]
        retest = min(old) if old else None
    else:
        old = [x for x in highs if flip < x < price]
        retest = max(old) if old else None
    return {"dir": ed, "strong": e1 == ed, "flip": flip, "f382": fib[0],
            "zlo": min(fib[1], fib[2]), "zhi": max(fib[1], fib[2]), "retest": retest}


def short_signal(ns, side, name, score, entry, sl, tp1, tp2, mkt):
    """رسالة دخول مختصرة (سطر التوقيت ينضاف تلقائياً عند الإرسال)."""
    d = (getattr(ns, "trend", None) or {}).get("dir")
    if not d:
        trend = "🧭 المسار غير واضح"
    elif (side == "CALL") == (d > 0):
        trend = "✅ مع المسار الرئيسي"
    else:
        trend = f"⚠️ تصحيح عكس المسار {'الهابط' if d < 0 else 'الصاعد'}"
    wave = channel.agree(channel.read(ns), side)
    if wave:
        trend = f"{wave}\n{trend}"
    market = {1: " | QQQ/SPY معها", -1: " | QQQ/SPY عكسها", 0: " | QQQ/SPY محايد"}.get(mkt, "")
    return (f"{'🟢' if side == 'CALL' else '🔴'} {side} — {name} | {strength(score)} ({score}/4)\n"
            f"{trend}{market}\n"
            f"الدخول: {f(entry)} | الوقف: {f(sl)}\n"
            f"الأهداف: {f(tp1)} ثم {f(tp2)}")


def trend_text(tr, side, price):
    """وصف الإشارة بالنسبة للمسار: مع المسار، أو صفقة تصحيح. side=None للتقرير."""
    if not tr or not tr["dir"]:
        why = f" ({tr['why']})" if tr else ""
        return f"🧭 المسار الرئيسي: غير واضح{why}"
    down = tr["dir"] < 0
    name = "هابط 🔴" if down else "صاعد 🟢"
    power = "قوي: الساعة و4 ساعات واليومي معه" if tr["strong"] else "الساعة مو معه: تصحيح أو تذبذب"
    zone = f"{f(tr['zlo'])} – {f(tr['zhi'])}"
    flip = f"إغلاق ساعة {'فوق' if down else 'تحت'} {f(tr['flip'])}"
    levels = (f"📐 فيبوناتشي: 38.2% عند {f(tr['f382'])} | منطقة 50-61.8%: {zone}")
    if tr["retest"] is not None:
        levels += (f"\n📌 إعادة اختبار: {f(tr['retest'])} "
                   f"({'دعم سابق صار مقاومة' if down else 'مقاومة سابقة صارت دعم'})")
    in_zone = tr["zlo"] <= price <= tr["zhi"]
    past = price > tr["zhi"] if down else price < tr["zlo"]
    if side is None:
        head = f"🧭 المسار الرئيسي: {name} ({power})"
    elif (side == "CALL") != down:
        head = f"✅ مع المسار الرئيسي: {name} ({power})"
    else:
        head = f"🔄 صفقة تصحيح — عكس المسار الرئيسي {name} ⚠️"
    out = f"{head}\n{levels}\n🔁 يلغى المسار عند {flip}"
    if in_zone:
        out += "\n📍 السعر الآن في منطقة 50-61.8%، ممكن التصحيح ينتهي هنا"
    elif past:
        out += "\n❗ السعر تعدى منطقة 61.8%، راقب نقطة إلغاء المسار"
    return out


def pred_ver(alert):
    """نسخة معادلة توقع الإغلاق لكل تنبيه، عشان ما نخلط نتائج القديم بالجديد."""
    return (PRED_VER_30 if str(alert) == "30" else MODEL_VER) + "t"    # t: قاعدة يوم الاتجاه


def slope(vals):
    """ميل الانحدار الخطي (نقاط لكل شمعة)"""
    n = len(vals)
    if n < 2:
        return 0.0
    xm, ym = (n - 1) / 2.0, sum(vals) / n
    den = sum((i - xm) ** 2 for i in range(n))
    return sum((i - xm) * (v - ym) for i, v in enumerate(vals)) / den if den else 0.0


def control_series(cs):
    """خط الكنترول = متوسط (VWAP الجلسة ، منتصف مدى اليوم المتراكم)"""
    out, pv, vol = [], 0.0, 0.0
    hi, lo = -1e18, 1e18
    vw_list = []
    for c in cs:
        tp = (c.h + c.l + c.c) / 3.0
        w = c.v if c.v > 0 else 1.0
        pv += tp * w
        vol += w
        hi, lo = max(hi, c.h), min(lo, c.l)
        vw = pv / vol
        vw_list.append(vw)
        out.append((vw + (hi + lo) / 2.0) / 2.0)
    return out, (vw_list[-1] if vw_list else 0.0)


@dataclass
class Zone:
    kind: str    # OB_D طلب، OB_S عرض، FVG_B صاعدة، FVG_S هابطة
    lo: float
    hi: float
    t: datetime

    @property
    def id(self):
        return f"{self.kind}-{self.t.isoformat()}-{self.lo:.2f}"

    @property
    def bullish(self):
        return self.kind in ("OB_D", "FVG_B")

    @property
    def name(self):
        return {"OB_D": "أوردربلوك طلب", "OB_S": "أوردربلوك عرض",
                "FVG_B": "فجوة سعرية صاعدة", "FVG_S": "فجوة سعرية هابطة"}[self.kind]


def find_obs(cs, a):
    d, s = [], []
    for i in range(len(cs) - 1):
        x, y = cs[i], cs[i + 1]
        later = cs[i + 2:]
        if x.c < x.o and y.c > y.o and (y.c - y.o) >= 1.2 * a and y.c > x.h:
            if not any(z.c < x.l for z in later):          # لم يُكسر
                d.append(Zone("OB_D", x.l, x.h, x.t))
        if x.c > x.o and y.c < y.o and (y.o - y.c) >= 1.2 * a and y.c < x.l:
            if not any(z.c > x.h for z in later):
                s.append(Zone("OB_S", x.l, x.h, x.t))
    return d[-4:] + s[-4:]


def find_fvgs(cs, a):
    out = []
    for i in range(2, len(cs)):
        c0, c2 = cs[i - 2], cs[i]
        later = cs[i + 1:]
        if c2.l > c0.h and (c2.l - c0.h) >= 0.2 * a:
            if not any(z.l <= c0.h for z in later):         # لم تُملأ
                out.append(Zone("FVG_B", c0.h, c2.l, c2.t))
        if c2.h < c0.l and (c0.l - c2.h) >= 0.2 * a:
            if not any(z.h >= c0.l for z in later):
                out.append(Zone("FVG_S", c2.h, c0.l, c2.t))
    return out[-6:]


def rb_side(cs, i, a):
    """هل الشمعة رقم i شمعة رفض (Rejection)؟
    يرجع "UP" (ذيل سفلي طويل عند قاع محلي) أو "DOWN" (ذيل علوي طويل عند قمة محلية)
    أو None. المنطقة تكون جسم الشمعة (من الفتح إلى الإغلاق)."""
    if i < RB_SWING_LOOKBACK:
        return None
    k = cs[i]
    rng = k.h - k.l
    if rng <= 0 or rng < RB_MIN_RANGE_ATR * a:
        return None
    top, bot = max(k.o, k.c), min(k.o, k.c)
    body = top - bot
    if body > RB_BODY_RATIO * rng:
        return None
    lower, upper = bot - k.l, k.h - top
    prev = cs[i - RB_SWING_LOOKBACK:i]
    if lower >= RB_WICK_RATIO * rng and lower > upper and k.l <= min(c.l for c in prev):
        return "UP"
    if upper >= RB_WICK_RATIO * rng and upper > lower and k.h >= max(c.h for c in prev):
        return "DOWN"
    return None


def sweep_info(cs, i, prev_high, prev_low, side):
    """هل سبق شمعة الرفض سحب سيولة؟ = ذيل الشمعة كسر قاعاً/قمة سابقة
    (آخر 10 شموع أو قاع/قمة اليوم السابق) وجسمها أُغلق عائداً داخلها.
    يرجع (اسم المستوى، قيمته) أو None."""
    k = cs[i]
    prev = cs[i - RB_SWING_LOOKBACK:i]
    top, bot = max(k.o, k.c), min(k.o, k.c)
    if side == "UP":
        levels = [("قاع سابق", min(c.l for c in prev))]
        if prev_low is not None:
            levels.append(("قاع اليوم السابق", prev_low))
        for name, lv in levels:
            if k.l < lv < bot:
                return name, lv
    else:
        levels = [("قمة سابقة", max(c.h for c in prev))]
        if prev_high is not None:
            levels.append(("قمة اليوم السابق", prev_high))
        for name, lv in levels:
            if k.h > lv > top:
                return name, lv
    return None


def overlaps(lo1, hi1, lo2, hi2, pad=0.0):
    return lo1 <= hi2 + pad and hi1 >= lo2 - pad


def strength(score):
    if score >= 3:
        return "قوية 🔥"
    if score == 2:
        return "متوسطة 🟡"
    return "ضعيفة ⚪"


def flags_text(fl):
    def m(ok):
        return "✅" if ok else "▫️"
    return (f"RB {m(fl['RB'])} | OB {m(fl['OB'])} | FVG {m(fl['FVG'])} | "
            f"الكنترول {m(fl['CTRL'])}")


def vix_reading(v):
    if v is None:
        return "غير متاح"
    if v < 15:
        return "هدوء وتفاؤل"
    if v < 20:
        return "طبيعي"
    if v < 30:
        return "قلق مرتفع"
    return "ذعر وتذبذب حاد"


def f(x):
    return f"{x:,.2f}"


def hm(dt, tz=NY):
    """HH:MM بتوقيت tz (الافتراضي نيويورك)"""
    return dt.astimezone(tz).strftime("%H:%M")


def fmt_delay(sec):
    sec = max(sec, 0)
    return f"{sec:.0f} ث" if sec < 90 else f"{sec / 60:.1f} د"


def stamp(ns, t, label="آخر شمعة", full=True):
    """يوضّح على أي شمعة بُنيت الرسالة ومتى أُرسلت وعمر البيانات.
    t = وقت فتح الشمعة (نيويورك). full=False يعرض سطر الشمعة فقط."""
    end = t + timedelta(minutes=5)
    sent = datetime.now(NY)
    is_closed = end <= sent
    line = (f"🕯 {label}: {hm(t)} → {hm(end)} نيويورك "
            f"({LOCAL_NAME} {hm(t, LOCAL)}) — {'مغلقة' if is_closed else 'جارية'}")
    if not full:
        return line
    second = f"🕒 أُرسلت {sent.strftime('%H:%M:%S')}"
    if is_closed:
        second += f" (بعد إغلاقها بـ {fmt_delay((sent - end).total_seconds())})"
    return line + "\n" + second


# ───────────────────────── سياق QQQ و SPY ─────────────────────────
def _sgn(prev, v):
    """اتجاه السهم مع منطقة حياد: داخل ±CTX_DEADBAND يبقى الاتجاه السابق."""
    if v > CTX_DEADBAND:
        return 1
    if v < -CTX_DEADBAND:
        return -1
    return prev


def ctx_dir_text(d):
    return {1: "صاعد 🟢", -1: "هابط 🔴", 0: "محايد / متذبذب ⚪"}[d]


def ctx_word(s):
    return {1: "صاعد 🟢", -1: "هابط 🔴", 0: "محايد ⚪"}[s]


def ctx_advice(d):
    if d == 1:
        return "💡 النصيحة: كول 🟢 — وتجنب البوت"
    if d == -1:
        return "💡 النصيحة: بوت 🔴 — وتجنب الكول"
    return "💡 النصيحة: محايد ⚪ (متذبذب) — QQQ و SPY غير متفقين أو شبه ثابتين"


# ───────────────────────── الاسترايك ─────────────────────────
def floor_k(x):
    return int(math.floor(x / STRIKE_STEP) * STRIKE_STEP)


def ceil_k(x):
    return int(math.ceil(x / STRIKE_STEP) * STRIKE_STEP)


def round_k(x):
    return int(round(x / STRIKE_STEP) * STRIKE_STEP)


def strike_levels(side, price, pred, a, minutes_left):
    """ثلاثة استرايكات لعقد ينتهي بالإغلاق:
    آمن  = داخل المال بمقدار نصف الحركة المتوقعة المتبقية
    متوازن = عند السعر تقريباً (أول استرايك داخل المال)
    جريء = خارج المال عند سعر الإغلاق المتوقع"""
    sigma = a * math.sqrt(max(minutes_left / 5.0, 1.0))
    if side == "CALL":
        mid = floor_k(price)
        return {"safe": floor_k(price - 0.5 * sigma), "mid": mid,
                "bold": max(mid + STRIKE_STEP, round_k(pred))}
    mid = ceil_k(price)
    return {"safe": ceil_k(price + 0.5 * sigma), "mid": mid,
            "bold": min(mid - STRIKE_STEP, round_k(pred))}


def strike_lines(side, price, ks):
    def rel(k):
        itm = (k < price) if side == "CALL" else (k > price)
        return f"{'داخل المال' if itm else 'خارج المال'} {abs(price - k):.1f} نقطة"
    nm = "كول" if side == "CALL" else "بوت"
    return [f"🎯 الاسترايك المرشح ({nm} — عقد ينتهي بالإغلاق):",
            f"• آمن: {ks['safe']} ({rel(ks['safe'])})",
            f"• متوازن ⭐: {ks['mid']} ({rel(ks['mid'])})",
            f"• جريء: {ks['bold']} ({rel(ks['bold'])})",
            "ℹ️ سعر العقد غير متاح من المصدر المجاني؛ قارنه في منصتك قبل الدخول."]


def strike_pays(side, final, k):
    """هل كان العقد سينتهي رابحاً عند الإغلاق؟"""
    return final > k if side == "CALL" else final < k


# ───────────────────────── السجلات (CSV) ─────────────────────────
TRADE_HEADER = ["date", "open_time_ny", "close_time_ny", "side", "kind", "score",
                "entry", "stop", "tp1", "tp2", "exit", "result", "r_multiple",
                "ver", "htf", "sweep", "mkt"]
PRED_HEADER = ["date", "alert", "alert_time_ny", "price", "predicted", "side",
               "final_close", "result", "ver", "k_safe", "k_mid", "k_bold",
               "pay_safe", "pay_mid", "pay_bold"]
SIGMA_HEADER = ["date", "time_ny", "side", "entry", "target", "prob", "exp_move",
                "win_lo_min", "win_hi_min", "score", "sweep", "result"]


def _upgrade_csv(path, header):
    """لو السجل القديم رأسه مختلف: يُعاد كتابته بالرأس الجديد (الأعمدة الجديدة فارغة)."""
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        os.remove(path)
        return
    if rows[0] == header:
        return
    old = rows[0]
    out = [header]
    for r in rows[1:]:
        d = dict(zip(old, r))
        out.append([d.get(h, "") for h in header])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(out)


def csv_append(path, header, row):
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if os.path.exists(path):
            _upgrade_csv(path, header)
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(header)
            w.writerow(row)
    except Exception:
        log.exception("تعذر الكتابة في السجل %s", path)


def csv_read(path):
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))
    except FileNotFoundError:
        return []
    except Exception:
        log.exception("تعذر قراءة السجل %s", path)
        return []


def _enc(d):
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in d.items()}


def _dec(d, keys):
    out = dict(d)
    for k in keys:
        if out.get(k):
            out[k] = datetime.fromisoformat(out[k])
    return out


def _fl(x):
    try:
        return float(x)
    except Exception:
        return 0.0


def _tally(rows):
    w = sum(1 for t in rows if t.get("result") == "TP2")
    be = sum(1 for t in rows if t.get("result") == "TP1_BE")
    sl = sum(1 for t in rows if t.get("result") == "SL")
    return w, be, sl


def _fmt_tally(rows):
    w, be, sl = _tally(rows)
    return f"{w}✅ {be}↩️ {sl}❌"


RESULT_AR = {"TP2": "حقق الهدف الثاني ✅", "TP1_BE": "حقق الهدف الأول ثم خرج عند الدخول ↩️ (0R)",
             "SL": "ضُرب الوقف ❌", "EOD": "أُغلقت بنهاية الجلسة ⏹"}
SIGMA_RESULT_AR = {"HIT": "حققت الحركة المتوقعة ✅", "MISS": "لم تحقق الحركة في النافذة ❌",
                   "EOD": "انتهت الجلسة قبل الحسم ⏹"}


# ───────────────────────── البوت ─────────────────────────
class Bot:
    def __init__(self):
        self.trend_dir = 0
        self.walls = {}          # تنبيهات جدار الجاما
        self.candle_seen = set()
        self.api = Yahoo()
        self.lock = threading.Lock()
        self.heavy = None
        self.heavy_t = 0
        self.fired = set()
        self.signaled = set()
        self.touched = set()
        self.fvg_seen = set()
        self.cross_seen = set()
        self.rb_seen = set()
        self.rb_boxes = []
        self.sigma_seen = set()
        self.sigmas = []
        self.orb_seen = set()
        self.hero_hist, self.hero_day = None, None
        self.ctx = None          # آخر نسب QQQ/SPY
        self.ctx_t = 0
        self.ctx_fail_t = 0
        self.ctx_sign = {}       # اتجاه كل سهم عند آخر فحص (لإشعار التغير)
        self.preds = []
        self.last_signal = {}
        self.trades = []
        self.outbox = []
        self.follows = follow.load()
        self.flow_memo = {}
        self.err_sent = {}
        self.day = None
        self.count = 0
        self.load_state()

    # ---- حفظ/استرجاع الحالة (للتنقل بين مرحلتي GitHub Actions) ----
    def save_state(self):
        try:
            data = {
                "day": str(self.day), "count": self.count,
                "fired": [[str(d), h, m] for d, h, m in self.fired],
                "trend_dir": self.trend_dir,
                "candle_seen": list(self.candle_seen),
                "signaled": list(self.signaled), "touched": list(self.touched),
                "fvg_seen": list(self.fvg_seen),
                "cross_seen": [t.isoformat() for t in self.cross_seen],
                "rb_seen": list(self.rb_seen),
                "rb_boxes": [_enc(b) for b in self.rb_boxes],
                "sigma_seen": list(self.sigma_seen),
                "sigmas": [_enc(s) for s in self.sigmas],
                "orb_seen": list(self.orb_seen),
                "flow_memo": self.flow_memo,
                "ctx_sign": dict(self.ctx_sign),
                "preds": [_enc(p) for p in self.preds],
                "last_signal": {k: v.isoformat() for k, v in self.last_signal.items()},
                "trades": [_enc(tr) for tr in self.trades],
                "locks": ask.LOCKS,
                "walls": self.walls,
            }
            with open(STATE_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
        except Exception:
            log.exception("تعذر حفظ الحالة")

    def load_state(self):
        try:
            if not os.path.exists(STATE_FILE):
                return
            with open(STATE_FILE, encoding="utf-8") as fh:
                d = json.load(fh)
            self.trend_dir = d.get("trend_dir", 0)      # المسار يستمر بين الأيام
            today = datetime.now(NY).date()
            if d.get("day") != str(today):
                return
            self.walls = d.get("walls", {})
            self.day, self.count = today, d["count"]
            self.candle_seen = set(d.get("candle_seen", []))
            self.fired = {(datetime.fromisoformat(a).date(), h, m) for a, h, m in d["fired"]}
            self.signaled, self.touched = set(d["signaled"]), set(d["touched"])
            self.fvg_seen = set(d["fvg_seen"])
            self.cross_seen = {datetime.fromisoformat(t) for t in d["cross_seen"]}
            self.rb_seen = set(d.get("rb_seen", []))
            self.rb_boxes = [_dec(b, ["rej_t", "conf_t"]) for b in d.get("rb_boxes", [])]
            self.sigma_seen = set(d.get("sigma_seen", []))
            self.sigmas = [_dec(s, ["t0"]) for s in d.get("sigmas", [])]
            self.orb_seen = set(d.get("orb_seen", []))
            self.flow_memo = dict(d.get("flow_memo", {}))
            self.ctx_sign = dict(d.get("ctx_sign", {}))
            self.preds = [_dec(p, ["t"]) for p in d.get("preds", [])]
            self.last_signal = {k: datetime.fromisoformat(v) for k, v in d["last_signal"].items()}
            self.trades = [_dec(tr, ["from", "tp1_t"]) for tr in d["trades"]]
            ask.LOCKS.update(d.get("locks", {}))
            log.info("تم استرجاع حالة اليوم")
        except Exception:
            log.exception("تعذر استرجاع الحالة")

    # ---- الرسائل: دمج التنبيهات المتقاربة في رسالة واحدة ----
    def q(self, text, trade=False):
        self.outbox.append((text, trade))

    def flush(self):
        if not self.outbox:
            return
        items, self.outbox = self.outbox, []
        sep = "\n\n──────────────\n\n"

        def send(texts, chats):
            cur = ""
            for m in texts:
                if cur and len(cur) + len(sep) + len(m) > 3800:
                    for c in chats:
                        tg_send(cur, c)
                    cur = m
                else:
                    cur = cur + sep + m if cur else m
            if cur:
                for c in chats:
                    tg_send(cur, c)

        # لما يكون فيه قروب للصفقات: رسائل الصفقات ما تروح للقروب الأساسي (الخاص فقط)
        split = bool(trades_group.CHAT)
        send([t for t, trade in items if not (trade and split)], TG_CHATS)
        send([t for t, trade in items if trade and split],
             [c for c in TG_CHATS if not c.startswith("-")])

    def alert_error(self, where, e):
        key = f"{where}:{type(e).__name__}"
        if time.time() - self.err_sent.get(key, 0) < ERROR_ALERT_GAP:
            return
        self.err_sent[key] = time.time()
        tg_send(f"⚠️ عطل في البوت — {where}\n"
                f"النوع: {type(e).__name__}\n"
                f"التفاصيل: {str(e)[:300]}\n"
                f"الوقت (نيويورك): {datetime.now(NY).strftime('%Y-%m-%d %H:%M')}\n"
                "البوت يعيد المحاولة تلقائياً؛ إذا استمر العطل راجع تبويب Actions.")

    # ---- بيانات ثقيلة تُحدَّث كل 10 دقائق ----
    def _heavy(self):
        if self.heavy and time.time() - self.heavy_t < HEAVY_REFRESH:
            return self.heavy
        h = SimpleNamespace(daily=[], h1=[], h4=[], vix=None, vix_chg=None)
        h.daily = self.api.candles(SPX_EPIC, "DAY", 16)
        h.h1 = self.api.candles(SPX_EPIC, "HOUR", 120)
        h.h4 = self.api.candles(SPX_EPIC, "HOUR_4", 120)
        h.trend = None
        try:
            h.trend = main_trend(self.api._fetch(SPX_EPIC, "60m", "3mo"),
                                 self.api._fetch(SPX_EPIC, "1d", "1y"), datetime.now(NY))
            self.check_trend_change(h.trend)
        except Exception:
            log.warning("تعذر حساب المسار")
        try:
            v = self.api.candles(VIX_EPIC, "DAY", 3)
            if v:
                h.vix = v[-1].c
                if len(v) > 1 and v[-2].c:
                    h.vix_chg = (v[-1].c - v[-2].c) / v[-2].c * 100
        except Exception:
            log.warning("تعذر جلب VIX")
        self.heavy, self.heavy_t = h, time.time()
        return h

    def check_trend_change(self, tr):
        """تنبيه لما ينقلب المسار الرئيسي من صاعد لهابط أو العكس."""
        if not tr or not tr["dir"]:
            return
        old, self.trend_dir = self.trend_dir, tr["dir"]
        if not old or old == tr["dir"]:
            return
        self.q("🔁 تغير المسار الرئيسي (اليومي و4 ساعات)\n" +
               trend_text(tr, None, self.api._fetch(SPX_EPIC, "5m", "1d")[-1].c))

    # ---- تنبيه قبل إغلاق شموع ربع ساعة / ساعة / 4 ساعات ----
    def check_candle_close(self, ns):
        """قبل الإغلاق بدقيقتين: المستويات اللي يفرق الإغلاق فوقها أو تحتها.
        الفريمات اللي تقفل بنفس الوقت تنجمع في رسالة واحدة."""
        now = ns.now
        start = now.replace(hour=OPEN.hour, minute=OPEN.minute, second=0, microsecond=0)
        end = now.replace(hour=CLOSE.hour, minute=CLOSE.minute, second=0, microsecond=0)
        if ns.day != now.date() or not start < now < end:
            return
        passed = (now - start).total_seconds() / 60.0
        closing = []                     # (الدقائق، الاسم، وقت الإغلاق بالدقائق من الافتتاح)
        for size, name in CANDLE_FRAMES:
            stop = min((int(passed // size) + 1) * size, int((end - start).total_seconds() // 60))
            if stop - CANDLE_WARN_MIN <= passed < stop:
                closing.append((size, name, stop))
        if not closing:
            return
        close_at = start + timedelta(minutes=closing[0][2])
        key = close_at.strftime("%Y-%m-%d %H:%M")
        if key in self.candle_seen:
            return
        self.candle_seen.add(key)

        def bucket(t, size):
            return (t.date(), (t.hour * 60 + t.minute - 570) // size)

        bars = [c for c in ns.c5 if OPEN <= c.t.time() < CLOSE]
        price = ns.price
        levels = [("خط الكنترول", ns.control), ("قمة أمس", ns.prev_high), ("قاع أمس", ns.prev_low),
                  ("البيفوت", ns.pivot), ("المقاومة اليومية", ns.r1), ("الدعم اليومي", ns.s1)]
        tr = getattr(ns, "trend", None)
        if tr and tr["dir"]:
            levels += [("إلغاء المسار", tr["flip"]), ("فيبو 38.2%", tr["f382"]),
                       ("فيبو المنطقة", tr["zlo"]), ("فيبو المنطقة", tr["zhi"]),
                       ("إعادة اختبار", tr["retest"])]
        levels = [(n, v) for n, v in levels if v is not None]
        above = min((x for x in levels if x[1] > price), key=lambda x: x[1], default=None)
        below = max((x for x in levels if x[1] < price), key=lambda x: x[1], default=None)

        out = [f"⏳ باقي دقيقتين على إغلاق: {' + '.join(n for _, n, _ in closing)}",
               f"الإغلاق الساعة {hm(close_at, ZoneInfo('America/Chicago'))} شيكاغو",
               f"السعر الآن: {f(price)}"]
        late = not bars or bars[-1].t < close_at - timedelta(minutes=10)
        if late:
            out.append(f"⚠️ البيانات متأخرة {ns.data_age:.0f} دقيقة، تأكد من السعر في الشارت")
        for size, name, _ in closing:
            now_key = bucket(close_at - timedelta(minutes=1), size)
            cur = [c for c in bars if bucket(c.t, size) == now_key]
            old = [c for c in bars if bucket(c.t, size) < now_key]
            if not old:
                continue
            last = bucket(old[-1].t, size)
            prev = [c for c in old if bucket(c.t, size) == last]
            hi, lo = max(c.h for c in prev), min(c.l for c in prev)
            color = ""
            if cur:
                op = cur[0].o
                color = f" — افتتاحها {f(op)} وهي الحين {'خضراء 🟢' if price >= op else 'حمراء 🔴'}"
            out += ["", f"▪️ {name}{color}",
                    f"🟢 إغلاق فوق {f(hi)} = قوة صعود",
                    f"🔴 إغلاق تحت {f(lo)} = قوة هبوط"]
            if price > hi:
                out.append("👀 السعر فوق القمة الحين، راقب هل يثبت للإغلاق")
            elif price < lo:
                out.append("👀 السعر تحت القاع الحين، راقب هل يثبت للإغلاق")
            else:
                out.append("↔️ الإغلاق بينهما = تردد")
        out.append("")
        if above:
            out.append(f"🎯 أقرب مستوى مهم فوق: {f(above[1])} ({above[0]})")
        if below:
            out.append(f"🎯 أقرب مستوى مهم تحت: {f(below[1])} ({below[0]})")
        if tr and tr["dir"]:
            out.append(f"🧭 المسار الرئيسي: {'هابط 🔴' if tr['dir'] < 0 else 'صاعد 🟢'}")
        else:
            out.append("🧭 المسار الرئيسي: غير واضح")
        self.q("\n".join(out))

    # ---- سياق QQQ و SPY ----
    def market_ctx(self):
        """نسبة تغير QQQ و SPY عن إغلاق أمس + الاتجاه العام.
        الاتجاه العام: كلاهما صاعد = كول، كلاهما هابط = بوت، غير ذلك = محايد/متذبذب.
        يُحدَّث كل CTX_CACHE_SEC ثانية، وعند الفشل يُستخدم آخر قيمة (حتى 15 دقيقة)."""
        now_t = time.time()
        if self.ctx and now_t - self.ctx_t < CTX_CACHE_SEC:
            return self.ctx
        stale_ok = self.ctx if (self.ctx and now_t - self.ctx_t < 900) else None
        if now_t - self.ctx_fail_t < 120:       # لا نكرر المحاولة الفاشلة كل دورة
            return stale_ok
        try:
            today = datetime.now(NY).date()
            chg = {}
            for sym in CTX_SYMBOLS:
                cs = self.api.candles(sym, "DAY", 3)
                if len(cs) < 2 or cs[-1].t.date() != today or not cs[-2].c:
                    raise RuntimeError(f"بيانات {sym} اليومية غير مكتملة")
                chg[sym] = (cs[-1].c - cs[-2].c) / cs[-2].c * 100.0
        except Exception as e:
            self.ctx_fail_t = now_t
            log.warning("تعذر جلب QQQ/SPY: %s", e)
            return stale_ok
        qv, sv = chg["QQQ"], chg["SPY"]
        qs = _sgn(self.ctx_sign.get("QQQ", 0), qv)
        ss = _sgn(self.ctx_sign.get("SPY", 0), sv)
        d = qs if (qs == ss and qs != 0) else 0
        lead = None
        if d == 1:
            lead = "QQQ" if qv >= sv else "SPY"
        elif d == -1:
            lead = "QQQ" if qv <= sv else "SPY"
        self.ctx = {"q": qv, "s": sv, "qs": qs, "ss": ss, "dir": d, "lead": lead}
        self.ctx_t = now_t
        return self.ctx

    def ctx_block(self, ns, side=None, compact=False):
        """QQQ/SPY + سطر الجاما (جدران الأوبشن) يُضافان للإشارة. تنبيه فقط ولا يلغي الإشارة."""
        base = self._ctx_block(ns, side, compact)
        if side in ("CALL", "PUT"):
            try:
                gl = gex.signal_line(side, getattr(ns, "price", None))
                if compact:
                    gl = "\n".join(gl.split("\n")[:2])
                base += gl
            except Exception:
                pass
        return base

    def _ctx_block(self, ns, side=None, compact=False):
        """نص QQQ/SPY يُضاف للإشارة. side = CALL أو PUT (أو None لنص بدون مقارنة).
        يرجع نصاً يبدأ بسطر جديد، أو نصاً فارغاً لو البيانات غير متاحة.
        تنبيه فقط: لا يلغي الإشارة ولا يمنعها."""
        c = getattr(ns, "ctx", None)
        if not c:
            return ""
        d = c["dir"]
        want = {"CALL": 1, "PUT": -1}.get(side, 0)
        head = f"🌐 QQQ {c['q']:+.2f}% | SPY {c['s']:+.2f}%"
        if compact:
            short = {1: "كول 🟢", -1: "بوت 🔴", 0: "محايد ⚪"}[d]
            mark = "" if (d == 0 or want == 0) else ("✅" if want == d else "⚠️")
            return ("\n" + f"{head} → {short} {mark}").rstrip()
        lead = ""
        if d == 1:
            lead = f" — {c['lead']} يقود الصعود"
        elif d == -1:
            lead = f" — {c['lead']} يقود الهبوط"
        lines = [head, f"الاتجاه العام: {ctx_dir_text(d)}{lead}", ctx_advice(d)]
        if want != 0:
            if d == 0:
                lines.append("⚪ لا تأكيد من QQQ/SPY لهذه الإشارة")
            elif want == d:
                lines.append("✅ الإشارة متوافقة مع اتجاه QQQ/SPY")
            else:
                lines.append("⚠️ الإشارة عكس اتجاه QQQ/SPY — تنبيه فقط، الإشارة سارية")
        return "\n" + "\n".join(lines)

    def mkt_align(self, ns, side):
        """1 = الصفقة مع اتجاه QQQ/SPY، -1 = عكسه، 0 = محايد، None = غير متاح (للسجل)."""
        c = getattr(ns, "ctx", None)
        if not c:
            return None
        want = 1 if side == "CALL" else -1
        return c["dir"] * want

    def check_ctx_change(self, ns):
        """إشعار عند: تحوّل QQQ أو SPY من صاعد إلى هابط (أو العكس)،
        أو تغير الحالة العامة (كول / بوت / محايد)."""
        c = getattr(ns, "ctx", None)
        if not c or not CTX_CHANGE_ALERT:
            return
        new = {"QQQ": c["qs"], "SPY": c["ss"]}
        old = self.ctx_sign
        self.ctx_sign = new
        if not old:          # أول قراءة في اليوم: نسجّلها بصمت
            return
        flips = [n for n in ("QQQ", "SPY") if old.get(n, 0) * new[n] == -1]
        old_dir = old.get("QQQ", 0) if old.get("QQQ", 0) == old.get("SPY", 0) else 0
        if not flips and old_dir == c["dir"]:
            return
        pct = {"QQQ": c["q"], "SPY": c["s"]}
        L = ["🔄 تغيّر اتجاه QQQ / SPY", "━━━━━━━━━━━━━━"]
        for n in ("QQQ", "SPY"):
            if old.get(n, 0) != new[n]:
                L.append(f"• {n}: {ctx_word(old.get(n, 0))} ← {ctx_word(new[n])} "
                         f"({pct[n]:+.2f}%)")
        if old_dir != c["dir"]:
            L.append(f"الحالة العامة: {ctx_dir_text(old_dir)} ← {ctx_dir_text(c['dir'])}")
        L += ["", f"🌐 QQQ {c['q']:+.2f}% | SPY {c['s']:+.2f}%", ctx_advice(c["dir"]),
              f"🕒 {ns.now.strftime('%H:%M:%S')} نيويورك ({LOCAL_NAME} {hm(ns.now, LOCAL)})",
              "ℹ️ تنبيه فقط ولا يلغي أي إشارة قائمة."]
        self.q("\n".join(L))

    # ---- لقطة السوق ----
    def snapshot(self, last_session=False):
        """last_session=True: إذا ما فيه بيانات اليوم نستخدم آخر جلسة (للرد على طلبك)."""
        now = datetime.now(NY)
        c5 = self.api.candles(SPX_EPIC, "MINUTE_5", 1000)
        if not c5:
            return None
        closed = [c for c in c5 if c.t + timedelta(minutes=5) <= now]
        sess = [c for c in c5 if OPEN <= c.t.time() < CLOSE]
        day = now.date()
        if last_session and sess and not any(c.t.date() == day for c in sess):
            day = sess[-1].t.date()
        today = [c for c in sess if c.t.date() == day]
        if not today or len(closed) < 20:
            return None
        pdates = sorted({c.t.date() for c in sess if c.t.date() < day})
        prev = [c for c in sess if pdates and c.t.date() == pdates[-1]]
        hv = self._heavy()

        ns = SimpleNamespace()
        ns.now, ns.c5, ns.closed, ns.today = now, c5, closed, today
        ns.day, ns.last_bar = day, c5[-1]
        ns.stale = day != now.date() or not OPEN <= now.time() < CLOSE
        ns.price = c5[-1].c
        ns.last_t = c5[-1].t
        ns.data_age = max((now - c5[-1].t).total_seconds() / 60.0, 0.0)
        try:                        # شموع الدقيقة للقنوات
            ns.m1 = self.api.candles(SPX_EPIC, "MINUTE", 900)
        except Exception:
            log.exception("شموع الدقيقة")
            ns.m1 = []
        ns.atr5 = atr(closed[-60:]) or 0.5
        ns.atr1h = atr(hv.h1[-30:]) if hv.h1 else ns.atr5 * 3
        ns.vix, ns.vix_chg = hv.vix, hv.vix_chg
        ns.bias1h, ns.bias4h = htf_bias(hv.h1), htf_bias(hv.h4)
        ns.ctx = self.market_ctx() if CTX_ENABLED else None
        ns.trend = getattr(hv, "trend", None)

        ns.day_high = max(c.h for c in today)
        ns.day_low = min(c.l for c in today)
        ns.mid = (ns.day_high + ns.day_low) / 2.0
        rng = ns.day_high - ns.day_low

        rngs = [d.h - d.l for d in hv.daily[:-1]][-14:]
        ns.adr = sum(rngs) / len(rngs) if rngs else (
            (prev and max(c.h for c in prev) - min(c.l for c in prev)) or rng or 1.0)
        ns.range_today = rng
        ns.consumed = rng / ns.adr * 100 if ns.adr else 0
        ns.remaining = max(ns.adr - rng, 0.0)

        if prev:
            H, L, C = max(c.h for c in prev), min(c.l for c in prev), prev[-1].c
            ns.pivot = (H + L + C) / 3.0
            ns.r1, ns.s1 = 2 * ns.pivot - L, 2 * ns.pivot - H
            ns.prev_close = C
            ns.prev_high, ns.prev_low = H, L
        else:
            ns.pivot = ns.r1 = ns.s1 = None
            ns.prev_close = today[0].o
            ns.prev_high = ns.prev_low = None
        ns.change_pct = (ns.price - ns.prev_close) / ns.prev_close * 100

        ctrl, vwap = control_series(today)
        ns.ctrl_series, ns.control, ns.vwap = ctrl, ctrl[-1], vwap

        half = (ns.day_high - ns.day_low) / 2.0
        ns.buy_tp = (ns.mid + 0.5 * half, ns.day_high)   # جني أرباح الشراء
        ns.sell_tp = (ns.day_low, ns.mid - 0.5 * half)   # جني أرباح البيع

        zc = closed[-300:]
        ns.zones = find_obs(zc, ns.atr5) + find_fvgs(zc, ns.atr5)
        return ns

    # ---- التقرير الساعي ----
    def report_text(self, ns):
        if ns.price > ns.control and ns.bias1h >= 0:
            direction = "صاعد 🟢"
        elif ns.price < ns.control and ns.bias1h <= 0:
            direction = "هابط 🔴"
        else:
            direction = "متذبذب ⚪"
        d = (ns.trend or {}).get("dir")
        main = "هابط 🔴" if d and d < 0 else "صاعد 🟢" if d else "غير واضح"
        L = [f"📊 {ns.now:%H:%M} نيويورك | SPX {f(ns.price)} ({ns.change_pct:+.2f}%)",
             f"الآن: {direction} | المسار الرئيسي: {main}"]
        if ns.pivot is not None:
            L.append(f"مقاومة {f(ns.r1)} | دعم {f(ns.s1)}")
        L.append(f"قمة {f(ns.day_high)} | قاع {f(ns.day_low)}")
        L.append(channel.line(channel.read(ns)))
        vix = f" | VIX {ns.vix:.2f}" if ns.vix is not None else ""
        L.append(f"باقي من حركة اليوم: {f(ns.remaining)} نقطة{vix}")
        return "\n".join(L)

    # ---- تنبيهات الإغلاق (30 / 20 / 15 / 10 دقيقة) ----
    def close_text(self, ns, minutes_left):
        last6 = [c.c for c in ns.closed if c.t.date() == ns.now.date()][-6:]
        s = slope(last6)
        steps = max(minutes_left / 5.0, 1.0)
        # عند باقي 30 دقيقة الزخم كان يضر الاتجاه في الاختبار، فنعتمد على الرجوع للمتوسط فقط
        momentum = 0.0 if minutes_left == 30 else s * steps * 0.5
        pred = ns.price + momentum + 0.15 * (ns.vwap - ns.price)
        lim = 1.5 * ns.atr5 * math.sqrt(steps)
        pred = max(ns.price - lim, min(ns.price + lim, pred))

        thr = 0.1 * ns.atr5
        if s > thr:
            direction = "صعود 🟢"
        elif s < -thr:
            direction = "هبوط 🔴"
        else:
            direction = "عرضي ⚪"
        diff = pred - ns.price
        min_diff = CLOSE_THR.get(minutes_left, 0.17) * ns.atr5   # الحد المتدرج
        if diff > min_diff:
            rec, side = "CALL 🟢", "CALL"
        elif diff < -min_diff:
            rec, side = "PUT 🔴", "PUT"
        else:
            rec, side = "لا ميل واضح — يُفضّل الانتظار ⚪", "NONE"

        # يوم الاتجاه القوي: السعر أبعد من 4 ATR عن المتوسط ومع المسار الرئيسي = لا توصية عكسه
        note = None
        tr = getattr(ns, "trend", None)
        dist = (ns.price - ns.vwap) / ns.atr5 if ns.atr5 else 0.0
        against = (side != "NONE" and abs(dist) > 4 and tr is not None and tr["dir"] * dist > 0
                   and (1 if side == "CALL" else -1) * dist < 0)
        if against:
            rec, side = "يوم اتجاه قوي، ما أوصي بعكسه ⚪", "NONE"
        # ما يمر يوم بدون توصية: آخر تنبيه يعطي توصية مع اتجاه اليوم
        given = any(p["side"] != "NONE" and p["t"].date() == ns.now.date() for p in self.preds)
        if minutes_left == min(CLOSE_THR) and side == "NONE" and not given and dist:
            side = "CALL" if dist > 0 else "PUT"
            rec = f"{side} {'🟢' if side == 'CALL' else '🔴'} (مع اتجاه اليوم، ضعيفة)"
            note = "ℹ️ ما طلعت توصية قبلها اليوم، فهذي مع اتجاه السعر عن متوسط اليوم وليست من توقع الإغلاق."

        ks = None
        if side != "NONE":
            # في توصية الاتجاه نحسب الاسترايك من السعر الحالي، لأن توقع الإغلاق عكسها
            ks = strike_levels(side, ns.price, ns.price if note else pred, ns.atr5, minutes_left)
        cside = side if side != "NONE" else None
        if note:
            pred, diff = ns.price, 0.0
        liq = liquidity.load(ns.now)
        extra = ([note] if note else []) + (["", "💧 سيولتك اليوم:", *liquidity.lines(liq, ns.price)] if liq else [])

        L = [f"⚡ باقي {minutes_left} دقيقة | SPX {f(ns.price)}",
             f"المتوقع للإغلاق: {f(pred)} ({diff:+.2f})",
             f"التوصية: {rec}"] + extra
        if ks:
            L += [""] + strike_lines(side, ns.price, ks)
        info = {"alert": str(minutes_left), "t": ns.now, "price": ns.price,
                "pred": pred, "side": side,
                "k_safe": ks["safe"] if ks else None,
                "k_mid": ks["mid"] if ks else None,
                "k_bold": ks["bold"] if ks else None}
        return "\n".join(L), info

    # ---- الدرجة: تقاطع RB و OB و FVG وخط الكنترول مع نطاق الإشارة ----
    def confluence(self, ns, lo, hi, bullish):
        pad = 0.15 * ns.atr5
        fl = {"RB": False, "OB": False, "FVG": False, "CTRL": False}
        for z in ns.zones:
            if z.bullish == bullish and overlaps(lo, hi, z.lo, z.hi, pad):
                fl["OB" if z.kind.startswith("OB") else "FVG"] = True
        for b in self.rb_boxes:
            if b["active"] and (b["side"] == "UP") == bullish and \
                    overlaps(lo, hi, b["lo"], b["hi"], pad):
                fl["RB"] = True
        if overlaps(lo, hi, ns.control, ns.control, pad + 0.2 * ns.atr5):
            fl["CTRL"] = True
        return sum(fl.values()), fl

    # ---- تنبيهات لحظية ----
    def check_alerts(self, ns):
        now = ns.now
        if self.day != now.date():       # يوم جديد
            self.day, self.count = now.date(), 0
            self.signaled.clear(); self.touched.clear()
            self.fvg_seen.clear(); self.cross_seen.clear()
            self.rb_seen.clear(); self.rb_boxes.clear(); self.preds.clear()
            self.sigma_seen.clear(); self.sigmas.clear()
            self.orb_seen.clear(); self.ctx_sign.clear()
            self.trades.clear(); self.fired.clear(); self.last_signal.clear()
            self.outbox.clear()

        closed = ns.closed
        k = closed[-1]
        live = now.time() < CLOSE

        if live:
            # 0) تغير اتجاه QQQ / SPY
            self.check_ctx_change(ns)

            # 1) فجوة جديدة
            for z in ns.zones:
                if z.kind.startswith("FVG") and z.t >= closed[-2].t and z.id not in self.fvg_seen:
                    self.fvg_seen.add(z.id)
                    cb = self.ctx_block(ns, "CALL" if z.bullish else "PUT")
                    self.q(f"📦 تكوّنت {z.name}\nالنطاق: {f(z.lo)} – {f(z.hi)}\n"
                           f"الفريم: 5 دقائق | السعر الآن: {f(ns.price)}"
                           f"{cb}\n"
                           + stamp(ns, z.t, "شمعة تكوّن الفجوة"))

            # 2) اقتراب السعر من أوردربلوك
            for z in ns.zones:
                if not z.kind.startswith("OB") or z.id in self.touched:
                    continue
                near = ns.price <= z.hi + 0.15 * ns.atr5 and ns.price >= z.lo - 0.15 * ns.atr5
                if near and z.t < k.t:
                    self.touched.add(z.id)
                    side = "شراء 🟢" if z.bullish else "بيع 🔴"
                    cb = self.ctx_block(ns, "CALL" if z.bullish else "PUT")
                    self.q(f"🧱 السعر عند منطقة {z.name} ({side})\n"
                           f"النطاق: {f(z.lo)} – {f(z.hi)}\nالسعر الآن: {f(ns.price)}"
                           f"{cb}\n"
                           + stamp(ns, ns.last_t, "آخر شمعة في البيانات"))

            # 3) اختراق خط الكنترول (إغلاق شمعة)
            tc = [c for c in ns.today if c.t + timedelta(minutes=5) <= now]
            if len(tc) >= 2 and len(ns.ctrl_series) >= len(tc):
                cs_ = ns.ctrl_series[len(tc) - 1]
                ps_ = ns.ctrl_series[len(tc) - 2]
                up = tc[-2].c <= ps_ and tc[-1].c > cs_
                dn = tc[-2].c >= ps_ and tc[-1].c < cs_
                key = tc[-1].t
                if (up or dn) and key not in self.cross_seen:
                    self.cross_seen.add(key)
                    cb = self.ctx_block(ns, "CALL" if up else "PUT")
                    self.q(("⚡ إغلاق شمعة فوق خط الكنترول — انحياز صاعد 🟢\n" if up else
                            "⚡ إغلاق شمعة تحت خط الكنترول — انحياز هابط 🔴\n")
                           + f"الكنترول: {f(cs_)} | الإغلاق: {f(tc[-1].c)}"
                           + f"{cb}\n"
                           + stamp(ns, tc[-1].t, "شمعة الاختراق"))

            # 4) Rejection Block (شمعة رفض + شمعة تأكيد)
            self.check_rb(ns)

            # 4-ب) إشارة Σ سيغما (شمعة رفض 5 دقائق عند إغلاقها)
            if SIGMA_ENABLED:
                self.check_sigma(ns)

            # 4-ج) اختراق الشمعة الأولى (9:30-9:35)
            if ORB_ENABLED:
                self.check_orb(ns)
                self.check_flag(ns)

        # 5) متابعة الصناديق (إعادة اختبار / إلغاء) والصفقات المفتوحة
        self.rb_lifecycle(ns)
        self.track_trades(ns)
        self.track_sigmas(ns)

        # 6) صفقة جديدة من أوردربلوك/فجوة (بدون حد لعدد الصفقات)
        if not live:
            return
        for z in sorted(ns.zones, key=lambda z: abs(ns.price - (z.lo + z.hi) / 2)):
            if z.id in self.signaled or z.t >= k.t:
                continue
            mid = (z.lo + z.hi) / 2
            if z.bullish and k.l <= z.hi and k.c > k.o and k.c > mid:
                self.open_trade("CALL", z, k, ns)
                break
            if (not z.bullish) and k.h >= z.lo and k.c < k.o and k.c < mid:
                self.open_trade("PUT", z, k, ns)
                break

    # ---- الصفقات ----
    def add_trade(self, side, kind, score, entry, sl, tp1, tp2, t, ref, box=None,
                  htf=0, sweep=False, mkt=None):
        self.count += 1
        tr = {"side": side, "kind": kind, "score": score, "entry": entry,
              "sl": sl, "sl0": sl, "risk": abs(entry - sl) or 1.0,
              "tp1": tp1, "tp2": tp2, "from": t, "ref": ref, "box": box,
              "htf": int(htf), "sweep": bool(sweep), "mkt": mkt,
              "tp1_hit": False, "done": False, "warned": False}
        self.trades.append(tr)
        return tr

    def close_trade(self, tr, result, exit_price, t):
        tr["done"] = True
        tr["result"] = result
        long = tr["side"] == "CALL"
        r = (exit_price - tr["entry"]) / tr["risk"] * (1 if long else -1)
        tr["r"] = round(r, 2)
        mk = tr.get("mkt")
        csv_append(TRADES_CSV, TRADE_HEADER, [
            tr["from"].strftime("%Y-%m-%d"), tr["from"].strftime("%H:%M"),
            t.astimezone(NY).strftime("%H:%M"), tr["side"], tr["kind"], tr["score"],
            f"{tr['entry']:.2f}", f"{tr['sl0']:.2f}", f"{tr['tp1']:.2f}",
            f"{tr['tp2']:.2f}", f"{exit_price:.2f}", result, f"{r:.2f}",
            MODEL_VER, tr.get("htf", 0), "1" if tr.get("sweep") else "0",
            "" if mk is None else mk])

    def check_rb(self, ns):
        """إشارة Rejection Block: شمعة رفض (ذيل طويل عند قاع/قمة محلية)
        ثم شمعة تأكيد تغلق خارج جسمها. المنطقة = جسم شمعة الرفض."""
        cs = ns.closed
        n = len(cs)
        a = ns.atr5
        for j in range(max(n - 3, RB_SWING_LOOKBACK + 1), n):
            conf, rej = cs[j], cs[j - 1]
            if conf.t.date() != ns.now.date() or not (OPEN <= conf.t.time() < CLOSE):
                continue
            side = rb_side(cs, j - 1, a)
            if not side:
                continue
            top, bot = max(rej.o, rej.c), min(rej.o, rej.c)
            up = side == "UP"
            ok = (conf.c > conf.o and conf.c > top) if up else (conf.c < conf.o and conf.c < bot)
            key = f"RB-{side}-{rej.t.isoformat()}"
            if not ok or key in self.rb_seen:
                continue
            self.rb_seen.add(key)

            box = {"key": key, "side": side, "lo": bot, "hi": top,
                   "ext": rej.l if up else rej.h, "rej_t": rej.t, "conf_t": conf.t,
                   "active": True, "retested": False}
            self.rb_boxes.append(box)

            sw = sweep_info(cs, j - 1, ns.prev_high, ns.prev_low, side)
            score, fl = self.confluence(ns, bot, top, up)

            # الوقف خلف حافة الصندوق + ATR، والأهداف 1R و 2R
            entry = conf.c
            if up:
                sl = min(bot - RB_STOP_ATR * a, entry - RB_MIN_RISK_ATR * a)
            else:
                sl = max(top + RB_STOP_ATR * a, entry + RB_MIN_RISK_ATR * a)
            risk = abs(entry - sl)
            sgn = 1 if up else -1
            tp1, tp2 = entry + sgn * risk, entry + sgn * 2 * risk
            tside = "CALL" if up else "PUT"
            htf_v = ns.bias1h if up else -ns.bias1h
            self.add_trade(tside, "RB", score, entry, sl, tp1, tp2, conf.t,
                           ref=bot if up else top, box=key,
                           htf=htf_v, sweep=bool(sw),
                           mkt=self.mkt_align(ns, tside))

            rng = rej.h - rej.l
            if up:
                wick_pct = (bot - rej.l) / rng * 100
                title = "🔲 Rejection Block صعودي (RB ↑) 🟢"
                extreme = f"قاع الذيل (مكان الرفض): {f(rej.l)}"
                role = "تعمل المنطقة كدعم"
                inval = f"إغلاق شمعة تحت {f(bot)} يُلغيها"
                htf = ns.bias1h
            else:
                wick_pct = (rej.h - top) / rng * 100
                title = "🔲 Rejection Block هبوطي (RB ↓) 🔴"
                extreme = f"قمة الذيل (مكان الرفض): {f(rej.h)}"
                role = "تعمل المنطقة كمقاومة"
                inval = f"إغلاق شمعة فوق {f(top)} يُلغيها"
                htf = -ns.bias1h
            sweep_txt = (f"💧 سبقه سحب سيولة ({sw[0]} عند {f(sw[1])})" if sw
                         else "💧 بدون سحب سيولة")
            cb = self.ctx_block(ns, tside)
            self.q(short_signal(ns, tside, "RB", score, entry, sl, tp1, tp2,
                                     self.mkt_align(ns, tside)), trade=True)

    # ---- إشارة اختراق الشمعة الأولى (Opening Range Breakout) ----
    def check_orb(self, ns):
        """الشمعة الأولى 9:30-9:35 تحدد القمة والقاع.
        أول شمعة 5 دقائق تُغلق فوق القمة = إشارة CALL، وأول إغلاق تحت القاع = إشارة PUT.
        مرة واحدة لكل اتجاه في اليوم. الوقف خلف الجهة المقابلة للشمعة الأولى
        (بحدود 0.5 – 1.2 ATR) والأهداف 1R و 2R مثل باقي الإشارات."""
        first = next((c for c in ns.today if c.t.time() == OPEN), None)
        if first is None or first.t + timedelta(minutes=5) > ns.now:
            return                      # الشمعة الأولى لم تُغلق بعد
        hi, lo = first.h, first.l
        a = ns.atr5
        cs = ns.closed
        for c in cs[-2:]:               # آخر شمعتين مغلقتين فقط (لتفادي الإشارات القديمة)
            if c.t.date() != ns.now.date() or c.t <= first.t or not (OPEN <= c.t.time() < CLOSE):
                continue
            if c.c > hi:
                side = "CALL"
            elif c.c < lo:
                side = "PUT"
            else:
                continue
            key = f"ORB-{side}"
            if key in self.orb_seen:
                continue
            self.orb_seen.add(key)
            long = side == "CALL"
            # لو سبق هذه الشمعة إغلاق خارج النطاق بنفس الجهة فهذا ليس أول اختراق
            if any(first.t < x.t < c.t and ((x.c > hi) if long else (x.c < lo)) for x in cs):
                continue

            entry = c.c
            if long:
                sl = lo - OB_STOP_ATR * a
                sl = min(sl, entry - OB_MIN_RISK_ATR * a)
                sl = max(sl, entry - OB_MAX_RISK_ATR * a)
                ref = hi
            else:
                sl = hi + OB_STOP_ATR * a
                sl = max(sl, entry + OB_MIN_RISK_ATR * a)
                sl = min(sl, entry + OB_MAX_RISK_ATR * a)
                ref = lo
            risk = abs(entry - sl)
            sgn = 1 if long else -1
            tp1, tp2 = entry + sgn * risk, entry + sgn * 2 * risk
            score, fl = self.confluence(ns, entry, entry, long)
            htf = ns.bias1h if long else -ns.bias1h
            self.add_trade(side, "ORB", score, entry, sl, tp1, tp2, c.t, ref=ref,
                           htf=htf, sweep=False, mkt=self.mkt_align(ns, side))

            emoji = "🟢" if long else "🔴"
            cb = self.ctx_block(ns, side)
            self.q(short_signal(ns, side, "كسر الشمعة الأولى", score, entry, sl, tp1, tp2,
                                self.mkt_align(ns, side)), trade=True)

    def check_flag(self, ns):
        """كسر علم على 3 دقايق مع قناة 5 دقايق."""
        sig = channel.signal(channel.read(ns))
        if not sig or ns.stale or ns.now - sig.bar > timedelta(minutes=6):
            return
        key = f"flag:{sig.bar.isoformat()}"
        last = self.last_signal.get(sig.side)
        if key in self.orb_seen or (last and sig.bar - last < timedelta(minutes=SIGNAL_COOLDOWN_MIN)):
            return
        self.orb_seen.add(key)
        self.last_signal[sig.side] = sig.bar
        long = sig.side == "CALL"
        risk = abs(sig.entry - sig.stop)
        sgn = 1 if long else -1
        tp1, tp2 = sig.entry + sgn * risk, sig.entry + sgn * 2 * risk
        score, _ = self.confluence(ns, sig.entry, sig.entry, long)
        self.add_trade(sig.side, "FLAG", score, sig.entry, sig.stop, tp1, tp2, sig.bar, ref=sig.stop,
                       htf=ns.bias1h if long else -ns.bias1h, mkt=self.mkt_align(ns, sig.side))
        self.q(short_signal(ns, sig.side, "كسر علم 3د", score, sig.entry, sig.stop, tp1, tp2,
                            self.mkt_align(ns, sig.side)), trade=True)

    # ---- إشارة Σ (سيغما) على فريم 5 دقائق ----
    def check_sigma(self, ns):
        """Σ تظهر فور إغلاق شمعة رفض (ذيل طويل عند قاع/قمة محلية) على فريم 5 دقائق،
        بدون انتظار شمعة تأكيد. تحمل: الاتجاه، احتمال تقديري، نافذة زمنية بالدقائق،
        وحركة متوقعة بالنقاط. تُفحص آخر شمعتين مغلقتين فقط."""
        cs = ns.closed
        n = len(cs)
        a = ns.atr5
        for i in range(max(n - 2, RB_SWING_LOOKBACK + 1), n):
            rej = cs[i]
            if rej.t.date() != ns.now.date() or not (OPEN <= rej.t.time() < CLOSE):
                continue
            side = rb_side(cs, i, a)
            if not side:
                continue
            key = f"SIG-{side}-{rej.t.isoformat()}"
            if key in self.sigma_seen:
                continue
            self.sigma_seen.add(key)

            up = side == "UP"
            top, bot = max(rej.o, rej.c), min(rej.o, rej.c)
            rng = rej.h - rej.l
            wick = (bot - rej.l) if up else (rej.h - top)
            wick_pct = wick / rng * 100 if rng else 0.0

            sw = sweep_info(cs, i, ns.prev_high, ns.prev_low, side)
            score, fl = self.confluence(ns, bot, top, up)

            # الاحتمال التقديري: قاعدة 45% + نقاط من جودة الشمعة والتقاطعات
            prob = 45.0
            prob += min(max(wick_pct - 50.0, 0.0) * 0.3, 8.0)     # طول الذيل
            if sw:
                prob += 8.0                                       # سحب سيولة
            prob += 6.0 * (int(fl["OB"]) + int(fl["FVG"]) + int(fl["CTRL"]))
            htf = ns.bias1h if up else -ns.bias1h
            prob += 5.0 if htf > 0 else (-5.0 if htf < 0 else 0.0)
            vols = [c.v for c in cs[max(i - 20, 0):i] if c.v > 0]
            if vols and rej.v > 1.3 * (sum(vols) / len(vols)):
                prob += 4.0                                       # حجم مرتفع
            prob = int(round(max(35.0, min(float(SIGMA_MAX_PROB), prob))))
            if prob < SIGMA_MIN_PROB:
                continue

            # الحركة المتوقعة بالنقاط (من طول الذيل و ATR، ولا تتجاوز المدى المتبقي لليوم)
            exp = 0.5 * wick + 0.5 * a
            exp = max(0.5 * a, min(2.0 * a, exp))
            exp = min(exp, max(ns.remaining, 0.5 * a))
            exp = round(exp, 1)

            # النافذة الزمنية بالدقائق (سرعة تقديرية = نصف ATR لكل شمعة 5د)
            center = exp / (0.5 * a) * 5.0
            lo = max(5, int(center * 0.5))
            hi = min(60, max(lo + 10, int(center * 1.5)))

            entry = rej.c
            target = entry + exp if up else entry - exp
            t0 = rej.t + timedelta(minutes=5)           # لحظة إغلاق شمعة الرفض
            self.sigmas.append({
                "key": key, "side": "CALL" if up else "PUT", "entry": entry,
                "target": target, "exp": exp, "prob": prob, "lo": lo, "hi": hi,
                "t0": t0, "score": score, "sweep": bool(sw), "done": False,
                "result": ""})

            emoji = "🟢" if up else "🔴"
            side_ar = "كول" if up else "بوت"
            sweep_txt = (f"💧 سحب سيولة ({sw[0]} عند {f(sw[1])})" if sw
                         else "💧 بدون سحب سيولة")
            ext = f"{'قاع' if up else 'قمة'} الذيل: {f(rej.l if up else rej.h)}"
            cb = self.ctx_block(ns, "CALL" if up else "PUT")
            self.q(
                f"Σ سيغما {side_ar} {emoji} — {prob}% — خلال {lo}-{hi} د — "
                f"متوقع {exp:g}$\n━━━━━━━━━━━━━━\n"
                f"{trend_text(getattr(ns, 'trend', None), "CALL" if up else "PUT", ns.price)}\n\n"
                f"الاتجاه: {'CALL' if up else 'PUT'} | الفريم: 5 دقائق\n"
                f"سعر الدخول (إغلاق شمعة الرفض): {f(entry)}\n"
                f"الهدف المتوقع: {f(target)} ({exp:+.1f} نقطة)\n"
                f"النافذة: من {lo} إلى {hi} دقيقة بعد الإغلاق\n"
                f"{ext} | طول الذيل: {wick_pct:.0f}% من الشمعة\n"
                f"{sweep_txt}\n"
                f"التقاطعات: {flags_text(fl)}\n"
                f"السعر الآن: {f(ns.price)}"
                f"{cb}\n\n"
                f"{stamp(ns, rej.t, 'شمعة Σ')}\n\n"
                "⚠️ الاحتمال تقدير مبني على جودة الشمعة والتقاطعات وليس نسبة مثبتة؛ "
                "قارنه بنتائج /stats مع الوقت. وليست نصيحة مالية."
            , trade=True)

    def finish_sigma(self, s, result, t):
        s["done"] = True
        s["result"] = result
        csv_append(SIGMA_CSV, SIGMA_HEADER, [
            s["t0"].strftime("%Y-%m-%d"), (s["t0"] - timedelta(minutes=5)).strftime("%H:%M"),
            s["side"], f"{s['entry']:.2f}", f"{s['target']:.2f}", s["prob"],
            f"{s['exp']:.1f}", s["lo"], s["hi"], s["score"],
            "1" if s["sweep"] else "0", result])

    def track_sigmas(self, ns):
        """يحسم كل إشارة Σ: تحققت الحركة المتوقعة داخل النافذة العليا أم لا."""
        for s in self.sigmas:
            if s["done"]:
                continue
            long = s["side"] == "CALL"
            end = s["t0"] + timedelta(minutes=s["hi"])
            hit_candle = None
            for c in ns.c5:
                if c.t < s["t0"] or c.t >= end or c.t.time() >= CLOSE:
                    continue
                if (long and c.h >= s["target"]) or ((not long) and c.l <= s["target"]):
                    hit_candle = c
                    break
            if hit_candle is not None:
                self.finish_sigma(s, "HIT", hit_candle.t)
                mins = max((hit_candle.t + timedelta(minutes=5) - s["t0"]).total_seconds() / 60.0, 5.0)
                self.q(f"Σ ✅ تحققت الحركة المتوقعة — {s['side']}\n"
                       f"الدخول: {f(s['entry'])} → الهدف: {f(s['target'])} "
                       f"({s['exp']:+.1f} نقطة)\n"
                       f"خلال أقل من {mins:.0f} دقيقة (النافذة المتوقعة {s['lo']}-{s['hi']} د)\n"
                       + stamp(ns, hit_candle.t, "عند شمعة", full=False), trade=True)
            elif ns.now >= end + timedelta(minutes=5):
                self.finish_sigma(s, "MISS", ns.now)

    def rb_lifecycle(self, ns):
        """لكل صندوق RB فعّال: تنبيه إعادة اختبار (مرة واحدة)، أو إلغاء عند
        إغلاق شمعة خارج الصندوق من الجهة المعاكسة."""
        for b in self.rb_boxes:
            if not b["active"]:
                continue
            up = b["side"] == "UP"
            name = "RB ↑" if up else "RB ↓"
            for c in ns.closed:
                if c.t <= b["conf_t"] or c.t.date() != ns.now.date():
                    continue
                if (up and c.c < b["lo"]) or ((not up) and c.c > b["hi"]):
                    b["active"] = False
                    extra = ""
                    for tr in self.trades:
                        if tr.get("box") == b["key"] and not tr["done"]:
                            tr["warned"] = True
                            extra = (f"\n⚠️ الصفقة ما زالت مفتوحة ووقفها عند {f(tr['sl'])} "
                                     "— فكّر في إغلاقها يدوياً.")
                    self.q(f"❌ إلغاء {name}\n"
                           f"أُغلقت شمعة {'تحت' if up else 'فوق'} الصندوق "
                           f"({f(b['lo'])} – {f(b['hi'])}) عند {f(c.c)}\n"
                           "الإشارة لم تعد صالحة." + extra + "\n"
                           + stamp(ns, c.t, "شمعة الإلغاء"), trade=True)
                    break
                touch = (c.l <= b["hi"]) if up else (c.h >= b["lo"])
                if touch and not b["retested"]:
                    b["retested"] = True
                    self.q(f"🔁 إعادة اختبار {name}\n"
                           f"السعر عاد لصندوق {f(b['lo'])} – {f(b['hi'])} وأُغلقت الشمعة "
                           f"{'فوقه' if up else 'تحته'} ({f(c.c)})\n"
                           f"الصندوق ما زال صالحاً؛ يُلغى بإغلاق "
                           f"{'تحت ' + f(b['lo']) if up else 'فوق ' + f(b['hi'])}\n"
                           + stamp(ns, c.t, "شمعة إعادة الاختبار"), trade=True)

    def open_trade(self, side, z, k, ns):
        last = self.last_signal.get(side)
        if last and (k.t - last) < timedelta(minutes=SIGNAL_COOLDOWN_MIN):
            return
        a = ns.atr5
        entry = k.c
        long = side == "CALL"
        # الوقف خلف حافة المنطقة (أو ذيل شمعة التأكيد) + 0.25 ATR، بين 0.5 و1.2 ATR
        if long:
            sl = min(z.lo, k.l) - OB_STOP_ATR * a
            sl = min(sl, entry - OB_MIN_RISK_ATR * a)
            sl = max(sl, entry - OB_MAX_RISK_ATR * a)
            ref = z.lo
        else:
            sl = max(z.hi, k.h) + OB_STOP_ATR * a
            sl = max(sl, entry + OB_MIN_RISK_ATR * a)
            sl = min(sl, entry + OB_MAX_RISK_ATR * a)
            ref = z.hi
        risk = abs(entry - sl)
        sgn = 1 if long else -1
        tp1, tp2 = entry + sgn * risk, entry + sgn * 2 * risk   # 1R و 2R مثل RB

        self.signaled.add(z.id)
        self.last_signal[side] = k.t
        score, fl = self.confluence(ns, z.lo, z.hi, z.bullish)
        sw = sweep_info(ns.closed, len(ns.closed) - 1, ns.prev_high, ns.prev_low,
                        "UP" if long else "DOWN")
        htf = ns.bias1h if long else -ns.bias1h
        self.add_trade(side, z.kind, score, entry, sl, tp1, tp2, k.t, ref=ref,
                       htf=htf, sweep=bool(sw), mkt=self.mkt_align(ns, side))
        sweep_txt = (f"💧 سحب سيولة ({sw[0]} عند {f(sw[1])})" if sw
                     else "💧 بدون سحب سيولة")
        emoji = "🟢" if long else "🔴"
        cb = self.ctx_block(ns, side)
        self.q(short_signal(ns, side, z.name, score, entry, sl, tp1, tp2,
                            self.mkt_align(ns, side)), trade=True)

    def track_trades(self, ns):
        for tr in self.trades:
            if tr["done"]:
                continue
            long = tr["side"] == "CALL"
            tag = f"{tr['side']} ({tr.get('kind', '')})"
            for c in ns.c5:
                if c.t <= tr["from"] or c.t.time() >= CLOSE:
                    continue
                # بعد تحقق الهدف الأول لا نحسب وقف الدخول إلا على الشموع التالية لشمعته،
                # فالشموع السابقة لها (والشمعة نفسها) نزولها كان قبل نقل الوقف.
                if tr["tp1_hit"]:
                    tp1_t = tr.setdefault("tp1_t", ns.c5[-1].t)
                    if c.t < tp1_t:
                        continue
                was_tp1 = tr["tp1_hit"]
                hit_sl = c.l <= tr["sl"] if long else c.h >= tr["sl"]
                hit1 = c.h >= tr["tp1"] if long else c.l <= tr["tp1"]
                hit2 = c.h >= tr["tp2"] if long else c.l <= tr["tp2"]
                if hit_sl and not was_tp1:
                    self.close_trade(tr, "SL", tr["sl"], c.t)
                    self.q(f"🛑 ضُرب وقف الخسارة لصفقة {tag}\n"
                           f"الدخول: {f(tr['entry'])} | الوقف: {f(tr['sl'])}\n"
                           + stamp(ns, c.t, "عند شمعة", full=False), trade=True)
                    break
                if hit1 and not was_tp1:
                    tr["tp1_hit"] = True
                    tr["tp1_t"] = c.t
                    self.q(f"🎯 تحقق الهدف الأول لصفقة {tag} ✅\n"
                           f"TP1: {f(tr['tp1'])} — يُنصح بنقل الوقف إلى سعر الدخول.\n"
                           + stamp(ns, c.t, "عند شمعة", full=False), trade=True)
                    tr["sl"] = tr["entry"]
                if hit2:
                    self.close_trade(tr, "TP2", tr["tp2"], c.t)
                    self.q(f"🎯🎯 تحقق الهدف الثاني لصفقة {tag} ✅\n"
                           f"TP2: {f(tr['tp2'])} — الصفقة مكتملة.\n"
                           + stamp(ns, c.t, "عند شمعة", full=False), trade=True)
                    break
                if was_tp1 and c.t > tr["tp1_t"] and (c.l <= tr["sl"] if long else c.h >= tr["sl"]):
                    self.close_trade(tr, "TP1_BE", tr["entry"], c.t)
                    self.q(f"↩️ أُغلقت صفقة {tag} عند الدخول بعد تحقق الهدف الأول.\n"
                           + stamp(ns, c.t, "عند شمعة", full=False), trade=True)
                    break

            # تحذير انعكاس: الصفقة تنقلب قبل الوصول للهدف الأول (بدون تقييد عدد الصفقات)
            if tr["done"] or tr["tp1_hit"] or tr.get("warned"):
                continue
            reason = None
            if tr.get("kind") != "RB":   # صفقات RB يغطيها تنبيه الإلغاء
                for c in ns.closed:
                    if c.t <= tr["from"] or c.t.time() >= CLOSE:
                        continue
                    if (long and c.c < tr["ref"]) or ((not long) and c.c > tr["ref"]):
                        reason = (f"كسر عكسي: إغلاق شمعة {'تحت' if long else 'فوق'} "
                                  f"حافة المنطقة {f(tr['ref'])}")
                        break
            if not reason:
                for b in self.rb_boxes:
                    if b["conf_t"] > tr["from"] and (b["side"] == "UP") != long:
                        reason = ("ظهور RB معاكس "
                                  f"({'↑' if b['side'] == 'UP' else '↓'}) "
                                  f"عند {f(b['lo'])} – {f(b['hi'])}")
                        break
            if reason:
                tr["warned"] = True
                self.q(f"⚠️ تحذير انعكاس — صفقة {tag}\n"
                       f"السبب: {reason}\n"
                       f"الدخول: {f(tr['entry'])} | الوقف: {f(tr['sl'])} | "
                       f"الهدف الأول: {f(tr['tp1'])}\n"
                       f"السعر الآن: {f(ns.price)}\n"
                       "الصفقة قد تنقلب قبل الهدف؛ فكّر في تقليل المخاطرة أو الخروج.\n"
                       + stamp(ns, ns.last_t, "آخر شمعة في البيانات"), trade=True)

    # ---- نهاية اليوم: إغلاق الصفقات المتبقية وتسجيل التوقعات والملخص ----
    def end_of_day(self, ns):
        done_today = [c for c in ns.closed
                      if c.t.date() == ns.now.date() and c.t.time() < CLOSE]
        if not done_today:
            return
        final = done_today[-1].c
        for tr in self.trades:
            if not tr["done"]:
                self.close_trade(tr, "EOD", final, ns.now)
        for s in self.sigmas:
            if not s["done"]:
                self.finish_sigma(s, "EOD", ns.now)

        wins = [t for t in self.trades if t.get("result") == "TP2"]
        bes = [t for t in self.trades if t.get("result") == "TP1_BE"]
        losses = [t for t in self.trades if t.get("result") == "SL"]
        eod = [t for t in self.trades if t.get("result") == "EOD"]
        total_r = sum(t.get("r", 0) for t in self.trades)
        L = [f"📋 ملخص نهاية اليوم — {ns.now.strftime('%Y-%m-%d')}",
             "━━━━━━━━━━━━━━",
             f"إغلاق SPX: {f(final)}", "",
             f"🔹 الصفقات: {len(self.trades)} | هدف ثانٍ {len(wins)} | تعادل بعد الأول {len(bes)} "
             f"| وقف {len(losses)} | نهاية الجلسة {len(eod)}",
             f"مجموع النتيجة: {total_r:+.2f}R"]
        for t in self.trades:
            L.append(f"• {t['side']} {t.get('kind', '')} (درجة {t.get('score', '-')}) "
                     f"{hm(t['from'])} → {RESULT_AR.get(t.get('result'), '-')} "
                     f"({t.get('r', 0):+.2f}R)")
        if self.sigmas:
            hits = [s for s in self.sigmas if s["result"] == "HIT"]
            miss = [s for s in self.sigmas if s["result"] == "MISS"]
            L += ["", f"🔹 إشارات Σ: {len(self.sigmas)} | حققت الحركة {len(hits)} "
                      f"| لم تحقق {len(miss)}"]
            for s in self.sigmas:
                L.append(f"• Σ {s['side']} {hm(s['t0'] - timedelta(minutes=5))} "
                         f"({s['prob']}% — متوقع {s['exp']:g}$) → "
                         f"{SIGMA_RESULT_AR.get(s['result'], '-')}")
        L += ["", "🔹 توقعات الإغلاق (الاتجاه: الإغلاق مقابل سعر التنبيه)"]
        if not self.preds:
            L.append("لا توجد توقعات مسجلة اليوم.")
        pts = 0
        scored = 0
        for p in self.preds:
            if p["side"] == "CALL":
                res = "WIN" if final > p["price"] else "LOSS"
            elif p["side"] == "PUT":
                res = "WIN" if final < p["price"] else "LOSS"
            else:
                res = "NONE"
            if res != "NONE":
                scored += 1
                pts += res == "WIN"

            pay = {}
            for key in ("safe", "mid", "bold"):
                kv = p.get(f"k_{key}")
                if kv is None or p["side"] == "NONE":
                    pay[key] = ""
                else:
                    pay[key] = "1" if strike_pays(p["side"], final, kv) else "0"

            csv_append(PRED_CSV, PRED_HEADER, [
                ns.now.strftime("%Y-%m-%d"), p["alert"], p["t"].strftime("%H:%M"),
                f"{p['price']:.2f}", f"{p['pred']:.2f}", p["side"], f"{final:.2f}", res,
                pred_ver(p["alert"]),
                p.get("k_safe") if p.get("k_safe") is not None else "",
                p.get("k_mid") if p.get("k_mid") is not None else "",
                p.get("k_bold") if p.get("k_bold") is not None else "",
                pay["safe"], pay["mid"], pay["bold"]])

            res_ar = {"WIN": "اتجاه صحيح ✅", "LOSS": "اتجاه خاطئ ❌",
                      "NONE": "بدون توصية ⚪"}[res]
            line = (f"• قبل {p['alert']} د: {p['side']} — من {f(p['price'])} "
                    f"(المتوقع {f(p['pred'])}) → {res_ar}")
            if res != "NONE" and p.get("k_mid") is not None:
                line += " | استرايك متوازن " + ("ربح ✅" if pay["mid"] == "1" else "خسارة ❌")
            L.append(line)
        if scored:
            L.append(f"النتيجة: {pts} من {scored}")
        L += ["", "للإحصائيات التراكمية أرسل /stats"]
        tg_send("\n".join(L))

    # ---- /stats ----
    def stats_text(self):
        trades = csv_read(TRADES_CSV)
        preds = csv_read(PRED_CSV)
        sigs = csv_read(SIGMA_CSV)
        L = ["📈 إحصائيات البوت (من السجلات المحفوظة)", "━━━━━━━━━━━━━━"]
        if not trades and not preds and not sigs:
            L.append("لا توجد سجلات بعد؛ تُسجل النتائج بعد نهاية كل يوم تداول.")

        # ── الصفقات: النظام الجديد منفصل عن القديم ──
        if trades:
            new_t = [t for t in trades if (t.get("ver") or "") == MODEL_VER]
            old_t = [t for t in trades if (t.get("ver") or "") != MODEL_VER]
            if old_t:
                old_r = sum(_fl(t.get("r_multiple")) for t in old_t)
                L.append(f"🗂 النظام القديم (وقف واسع): {len(old_t)} صفقة | "
                         f"{old_r:+.2f}R — لا يُقارن بالجديد")
            if new_t:
                w, be, sl = _tally(new_t)
                e = sum(1 for t in new_t if t.get("result") == "EOD")
                decided = w + be + sl
                tr_r = sum(_fl(t.get("r_multiple")) for t in new_t)
                days = len({t.get("date") for t in new_t})
                L += ["", f"🔹 الصفقات — النظام الجديد ({days} يوم): {len(new_t)}",
                      f"هدف ثانٍ {w}✅ | تعادل بعد الأول {be}↩️ | وقف {sl}❌ | نهاية الجلسة {e}⏹"]
                if decided:
                    L.append(f"بلوغ الهدف الثاني: {w / decided * 100:.0f}% | "
                             f"لم تخسر: {(w + be) / decided * 100:.0f}%")
                L.append(f"مجموع النتيجة: {tr_r:+.2f}R")

                by = {}
                for t in new_t:
                    by.setdefault(t.get("kind", "?"), []).append(t)
                L.append("حسب النوع: " + " | ".join(
                    f"{k}: {_fmt_tally(v)}" for k, v in by.items()))
                by = {}
                for t in new_t:
                    by.setdefault(t.get("score", "?"), []).append(t)
                L.append("حسب الدرجة: " + " | ".join(
                    f"{k}: {_fmt_tally(v)}" for k, v in sorted(by.items())))

                ha = [t for t in new_t if t.get("htf") == "1"]
                hb = [t for t in new_t if t.get("htf") == "-1"]
                hn = [t for t in new_t if t.get("htf") == "0"]
                L.append(f"الفريم الكبير: معه {_fmt_tally(ha)} | عكسه {_fmt_tally(hb)} "
                         f"| محايد {_fmt_tally(hn)}")
                sa = [t for t in new_t if t.get("sweep") == "1"]
                sb = [t for t in new_t if t.get("sweep") == "0"]
                L.append(f"سحب السيولة: معه {_fmt_tally(sa)} | بدونه {_fmt_tally(sb)}")
                ma = [t for t in new_t if t.get("mkt") == "1"]
                mb = [t for t in new_t if t.get("mkt") == "-1"]
                mn = [t for t in new_t if t.get("mkt") == "0"]
                if ma or mb or mn:
                    L.append(f"QQQ/SPY: معه {_fmt_tally(ma)} | عكسه {_fmt_tally(mb)} "
                             f"| محايد {_fmt_tally(mn)}")
                L.append("الرموز: ✅ هدف ثانٍ | ↩️ تعادل | ❌ وقف")
            else:
                L += ["", "🔹 لا توجد صفقات بالنظام الجديد بعد."]

        # ── إشارات Σ ──
        if sigs:
            sc = [s for s in sigs if s["result"] in ("HIT", "MISS")]
            ok = [s for s in sc if s["result"] == "HIT"]
            L += ["", f"🔹 إشارات Σ: {len(sigs)} (محسومة {len(sc)})"]
            if sc:
                real = len(ok) / len(sc) * 100
                try:
                    avg_p = sum(float(s["prob"]) for s in sc) / len(sc)
                    L.append(f"حققت الحركة: {len(ok)} من {len(sc)} ({real:.0f}%) "
                             f"| متوسط الاحتمال المعلن {avg_p:.0f}%")
                except Exception:
                    L.append(f"حققت الحركة: {len(ok)} من {len(sc)} ({real:.0f}%)")
                for sd, nm in (("CALL", "كول"), ("PUT", "بوت")):
                    s2 = [s for s in sc if s["side"] == sd]
                    o2 = [s for s in s2 if s["result"] == "HIT"]
                    if s2:
                        L.append(f"Σ {nm}: {len(o2)} من {len(s2)}")
                for lo_p, hi_p in ((0, 54), (55, 64), (65, 100)):
                    s3 = [s for s in sc if lo_p <= float(s["prob"]) <= hi_p]
                    o3 = [s for s in s3 if s["result"] == "HIT"]
                    if s3:
                        L.append(f"احتمال {lo_p}–{hi_p}%: {len(o3)} من {len(s3)}")

        # ── توقعات الإغلاق: الجديد (بالاتجاه) منفصل عن القديم ──
        if preds:
            new_p = [p for p in preds if (p.get("ver") or "") == pred_ver(p.get("alert"))]
            old_p = [p for p in preds if (p.get("ver") or "") != pred_ver(p.get("alert"))]
            if old_p:
                osc = [p for p in old_p if p.get("result") in ("WIN", "LOSS")]
                ook = [p for p in osc if p.get("result") == "WIN"]
                L += ["", f"🗂 توقعات النظام القديم: {len(ook)} من {len(osc)} — لا تُقارن"]
            if new_p:
                sc = [p for p in new_p if p.get("result") in ("WIN", "LOSS")]
                ok = [p for p in sc if p.get("result") == "WIN"]
                days = len({p.get("date") for p in new_p})
                L += ["", f"🔹 توقعات الإغلاق — الجديد ({days} يوم): اتجاه صحيح "
                          f"{len(ok)} من {len(sc)}"]
                parts = []
                for a_ in ("30", "20", "15", "10"):
                    s2 = [p for p in sc if p.get("alert") == a_]
                    o2 = [p for p in s2 if p.get("result") == "WIN"]
                    if s2:
                        parts.append(f"{a_}د: {len(o2)} من {len(s2)}")
                if parts:
                    L.append("حسب التوقيت: " + " | ".join(parts))
                parts = []
                for key, nm in (("safe", "آمن"), ("mid", "متوازن"), ("bold", "جريء")):
                    rows = [p for p in sc if p.get(f"pay_{key}") in ("0", "1")]
                    paid = [p for p in rows if p.get(f"pay_{key}") == "1"]
                    if rows:
                        parts.append(f"{nm}: ربح {len(paid)} من {len(rows)}")
                if parts:
                    L.append("الاسترايك: " + " | ".join(parts))
        today_open = [t for t in self.trades if not t["done"]]
        if today_open:
            L += ["", f"صفقات مفتوحة الآن: {len(today_open)}"]
        return "\n".join(L)

    # ---- الدورة الرئيسية ----
    def tick(self):
        now = datetime.now(NY)
        try:       # سيناريو الافتتاح: البطاقة 9:20 والنتيجة 9:50
            opening.tick(now, TG_TOKEN, TG_CHATS)
        except Exception as e:
            log.exception("سيناريو الافتتاح")
            self.alert_error("سيناريو الافتتاح", e)
        if now.weekday() >= 5 or not (OPEN <= now.time() <= END_WINDOW):
            return
        day = now.date().isoformat()
        if day in sweep.HOLIDAYS or (day in sweep.HALF_DAYS and now.time() >= dtime(13, 0)):
            return                 # السوق مقفل: لا تنبيهات على بيانات قديمة
        with self.lock:
            ns = self.snapshot()
            if ns is None:       # عطلة أو لا بيانات
                return
            gamma_feed.LIVE = ns.price
            try:
                self.check_alerts(ns)
                if CANDLE_ALERTS:
                    self.check_candle_close(ns)
            finally:
                self.flush()
            try:       # متابعة العقود وقراءة السيولة ما توقف باقي البوت لو تعطلت
                follow.check(self.follows, ns, tg_send, now)
                if not ns.stale:
                    turn = ask.trend_change(self.flow_memo.setdefault("trend", {}), ns)
                    if turn:
                        tg_send(turn)
                    turn = channel.change(self.flow_memo.setdefault("channel3", {}),
                                          channel.read(ns))
                    if turn:
                        tg_send(turn)
                    turn = channel.change(self.flow_memo.setdefault("channelbig", {}),
                                          channel.big(self.api, ns), channel.BIG_ALERT)
                    if turn:
                        tg_send(turn)
                    r = self.flow_read(ns)
                    if flow.watch(self.flow_memo, r, now):
                        tg_send(flow.message(r))
            except Exception as e:
                log.exception("متابعة/سيولة")
                self.alert_error("المتابعة وقراءة السيولة", e)
            try:       # انحراف SMT بين SPX و ES و NQ
                futures.tick(self.api, ns, tg_send, self.flow_memo.setdefault("smt", {}), now)
            except Exception as e:
                log.exception("انحراف SMT")
                self.alert_error("انحراف SMT", e)
            try:       # مدى الربع والساعة
                madaa.tick(self.api, ns, tg_send)
            except Exception as e:
                log.exception("المدى")
                self.alert_error("المدى", e)
            try:       # موجات إليوت: تسجيل + تنبيهات
                waves.tick(self.api, ns, tg_send)
            except Exception as e:
                log.exception("الموجات")
                self.alert_error("الموجات", e)
            try:       # سيناريو اليوم ونتيجته
                dayplan.tick(self.api, now, TG_TOKEN, TG_CHATS, tg_send)
            except Exception as e:
                log.exception("سيناريو اليوم")
                self.alert_error("سيناريو اليوم", e)
            for h, m, kind in SCHEDULE:
                due = now.replace(hour=h, minute=m, second=0, microsecond=0)
                key = (now.date(), h, m)
                if key in self.fired:
                    continue
                if kind == "eod":
                    if due <= now < due + timedelta(minutes=10):
                        complete = ns.today[-1].t.time() >= dtime(15, 55)
                        if complete or now >= due + timedelta(minutes=8):
                            self.fired.add(key)
                            self.end_of_day(ns)
                            self.liquidity_log(ns)
                    continue
                if due <= now < due + timedelta(minutes=5):
                    self.fired.add(key)
                    if kind == "report":
                        tg_send(self.report_text(ns))
                    else:
                        text, info = self.close_text(ns, CLOSE_MIN[kind])
                        self.preds.append(info)
                        tg_send(text)
            try:       # القرب من جدار الجاما ورفضه
                if ns.day == now.date():
                    for msg in gex.wall_alerts(self.walls, ns):
                        tg_send(msg)
            except Exception as e:
                log.exception("جدران الجاما")
                self.alert_error("جدران الجاما", e)
            try:       # استراتيجية زياد: لقروبها فقط
                ziad.tick(self.api, ns, ziad_send)
            except Exception as e:
                log.exception("استراتيجية زياد")
                self.alert_error("استراتيجية زياد", e)
            try:       # قروب الصفقات
                trades_group.sync(self.trades, ns, tg_send)
            except Exception as e:
                log.exception("قروب الصفقات")
                self.alert_error("قروب الصفقات", e)

    def run(self, until=None):
        """until: وقت التوقف (datetime بتوقيت نيويورك)، أو None للتشغيل الدائم"""
        while until is None or datetime.now(NY) < until:
            try:
                self.tick()
                self.save_state()
            except Exception as e:
                log.exception("خطأ في الدورة")
                self.alert_error("الدورة الرئيسية", e)
            time.sleep(LOOP_SECONDS)
        log.info("انتهت مرحلة التشغيل الحالية")

    def flow_read(self, ns):
        """فوليوم SPY أدق من فوليوم المؤشر، فنركبه على شموع SPX."""
        vol = {c.t: c.v for c in self.api.candles("SPY", "MINUTE_5", 400)}
        bars = [Candle(c.t, c.o, c.h, c.l, c.c, vol[c.t]) for c in ns.closed
                if c.t in vol and OPEN <= c.t.time() < CLOSE]
        return flow.read(bars, ns.atr5)

    # ---- الأوامر اليدوية ----
    def liquidity_reply(self, text, chat):
        with self.lock:
            ns = self.snapshot(last_session=True)
        if not ns:
            tg_send("⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
            return
        tg_send(liquidity.handle(text, ns.price, datetime.now(NY)), chat)

    def liquidity_log(self, ns):
        """نهاية اليوم: أي مستويات السيولة وصلها السعر بعد ما أرسلتها."""
        data = liquidity.load(ns.now)
        if not data or data["date"] != str(ns.now.date()):
            return
        sent = datetime.fromisoformat(data["sent"])
        bars = [c for c in ns.closed if c.t.date() == ns.now.date() and c.t + timedelta(minutes=5) > sent
                and OPEN <= c.t.time() < CLOSE]
        if not bars:
            return
        hi, lo = max(c.h for c in bars), min(c.l for c in bars)
        out = ["💧 نتيجة السيولة اليوم"]
        for side, key in (("CALL", "calls"), ("PUT", "puts")):
            for level in data[key]:
                hit = hi >= level if side == "CALL" else lo <= level
                out.append(f"{'✅ وصلها' if hit else '❌ ما وصلها'}: {level} {'كول' if side == 'CALL' else 'بوت'}")
                csv_append(os.path.join(os.path.dirname(ASK_CSV), "liquidity.csv"),
                           ["date", "side", "level", "reached"],
                           [data["date"], side, level, int(hit)])
        tg_send("\n".join(out))

    def ask_reply(self, want, chat, sent_at):
        asked = datetime.fromtimestamp(sent_at, NY) if sent_at else datetime.now(NY)
        with self.lock:
            ns = self.snapshot(last_session=True)
        if not ns:
            tg_send("⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
            return
        # سؤالك في الخاص يوصلك ويوصل القروب، وسؤال القروب يرد في القروب
        tg_send(ask.answer(ns, want, asked), chat if str(chat).startswith("-") else None)
        if not ns.stale:     # سجل طلباتك حتى نراجع لاحقاً
            csv_append(ASK_CSV, ["date", "time_ny", "want", "price", "votes"],
                       [f"{asked:%Y-%m-%d}", f"{asked:%H:%M}", want, f"{ns.price:.2f}",
                        sum(x for _, x in ask.votes(ns))])

    def report_reply(self, cmd, chat):
        """تحليل فريم / ملخص / نصيحتك."""
        try:
            now = datetime.now(NY)
            with self.lock:
                ns = self.snapshot(last_session=True)
                held = [follow.status(x, ns, now) for x in self.follows.values()
                        if ns and x.get("chat") == chat] if cmd[0] == "advice" else []
            text = (reports.answer(self.api, ns, cmd, held, now) if ns
                    else "⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة.")
        except Exception as e:
            log.warning("تقرير عند الطلب: %s", e)
            text = "⏸️ تعذر التحليل الحين، أعد المحاولة بعد دقيقة."
        # النصيحة فيها عقودك فترد على نفس المحادثة، والباقي مثل كول وبوت
        tg_send(text, chat if cmd[0] == "advice" or str(chat).startswith("-") else None)

    def full_report(self, chat):
        """تقرير كامل عند الطلب: دائماً يرد، وقبل الافتتاح يعطي آخر جلسة."""
        try:
            with self.lock:
                ns = self.snapshot(last_session=True)
                text = self.report_text(ns) if ns else "⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة."
            if ns and ns.day != ns.now.date():
                text = f"🕘 ما فيه بيانات لجلسة اليوم للحين — هذا تقرير آخر جلسة ({ns.day:%Y-%m-%d})\n" + text
        except Exception as e:
            log.warning("تقرير كامل: %s", e)
            text = "⏸️ تعذر جلب البيانات الحين، أرسل ريبورت مرة ثانية بعد دقيقة."
        tg_send(text, chat)

    def hero_reply(self, chat):
        try:
            now = datetime.now(NY)
            if not self.hero_hist or self.hero_day != now.date():
                self.hero_hist, self.hero_day = hero.history(self.api), now.date()
            with self.lock:
                ns = self.snapshot(last_session=True)
            vix = [c.c for c in self.api._fetch(VIX_EPIC, "1d", "1mo") if c.t.date() < now.date()]
            text = hero.answer(self.hero_hist, ns, vix[-1], now)
        except Exception as e:
            log.warning("هيرو: %s", e)
            text = "⏸️ تعذر الحساب الحين، أعد المحاولة بعد دقيقة."
        tg_send(text, chat if str(chat).startswith("-") else None)

    def commands(self):
        offset = None
        try:   # تجاهل الأوامر القديمة المتراكمة عند بدء التشغيل
            r = requests.get(f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates",
                             params={"offset": -1}, timeout=15).json()
            if r.get("result"):
                offset = r["result"][-1]["update_id"] + 1
        except Exception:
            pass
        while True:
            asking = None          # صاحب الأمر الجاري تنفيذه، حتى نبلغه لو فشل
            try:
                r = requests.get(
                    f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates",
                    params={"timeout": 30, "offset": offset}, timeout=40).json()
                for u in r.get("result", []):
                    offset = u["update_id"] + 1
                    m = u.get("message") or {}
                    chat = str(m.get("chat", {}).get("id", ""))
                    text = (m.get("text") or "").strip().lower()
                    new_group = bigopt.register(m, TG_CHATS)
                    if new_group:
                        tg_send("✅ رسايل العقود الكبيرة بتوصل هنا فقط.", new_group)
                        continue
                    new_ziad = ziad.register(m, TG_CHATS)
                    if new_ziad:
                        ziad_send("✅ تم ربط القروب. إشارات زياد بتوصل هنا.\n\n" + ziad.HELP, new_ziad)
                        continue
                    if chat and chat == ziad.group():      # القروب هذا لأوامر زياد فقط
                        reply = ziad.answer(text, m.get("message_id", 0))
                        if reply:
                            ziad_send(reply, chat)
                        continue
                    if chat not in TG_CHATS:
                        continue
                    asking = chat
                    if muhazzem.wants(m):
                        with self.lock:
                            ns = self.snapshot(last_session=True)
                            held = dict(self.follows)
                        muhazzem.reply(m, self.api, ns, held, tg_send)
                        continue
                    if miniapp.is_command(text):
                        tg_send("📊 لوحة السوق", chat, markup=miniapp.markup(chat))
                        continue
                    if futures.is_command(text):
                        tg_send(futures.answer(self.api), chat if chat.startswith("-") else None)
                        continue
                    if opening.is_command(text):
                        tg_send(opening.answer(), chat)
                        continue
                    if dayplan.parse(text):
                        if dayplan.parse(text) == "stats":
                            tg_send(dayplan.stats_text(), chat)
                        else:
                            dayplan.reply(self.api, datetime.now(NY), TG_TOKEN, chat, tg_send)
                        continue
                    if madaa.parse(text):
                        cmd = madaa.parse(text)
                        ns = None
                        if cmd[0] == "show":
                            with self.lock:
                                ns = self.snapshot(last_session=True)
                        tg_send(madaa.answer(self.api, ns, cmd), chat if chat.startswith("-") else None)
                        continue
                    if waves.parse(text):
                        cmd = waves.parse(text)
                        ns = None
                        if cmd == "show":
                            with self.lock:
                                ns = self.snapshot(last_session=True)
                        tg_send(waves.answer(self.api, ns, cmd), chat if chat.startswith("-") else None)
                        if cmd == "week":
                            waves.send_week(self.api, chat if chat.startswith("-") else None, tg_send)
                        if cmd == "show":
                            waves.send_charts(self.api, ns, chat if chat.startswith("-") else None, tg_send)
                        continue
                    if liquidity.is_command(text):
                        self.liquidity_reply(text, chat)
                        continue
                    if chart.is_command(text) or digital.is_command(text):
                        with self.lock:
                            ns = self.snapshot(last_session=True)
                        if not ns:
                            tg_send("⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
                        elif digital.is_command(text):
                            tg_send(digital.message(ns), chat)
                        elif not chart.send(ns, TG_TOKEN, chat, text, self.api):
                            tg_send("⏸️ ما قدرت أرسم الحين.", chat)
                        continue
                    if sweep.is_stats(text):
                        tg_send(sweep.stats_text(), chat)
                    elif gex.is_user_message(text):
                        tg_send(gex.handle_user(text) or "⏸️ ما قدرت أقرأ رسالة الجاما، تأكد إنها كاملة (الكول والبوت والسعر).", chat)
                        continue
                    if gex.is_command(text):
                        try:
                            tg_send(gex.report(tag=False)[0], chat)
                        except Exception as e:
                            tg_send(f"⏸️ ما قدرت أجلب الجاما الحين ({type(e).__name__})، أعد المحاولة بعد دقيقة.", chat)
                        continue
                    if zones.is_command(text):
                        with self.lock:
                            ns = self.snapshot(last_session=True)
                        tg_send(zones.answer(ns) if ns else "⏸️ ما وصلت بيانات الحين، أعد المحاولة بعد دقيقة.", chat)
                        continue
                    want = ask.parse(text)
                    with self.lock:
                        handled = follow.handle(self.follows, chat, text,
                                                lambda: self.snapshot(last_session=True),
                                                tg_send, datetime.now(NY), m.get("message_id"),
                                                (m.get("reply_to_message") or {}).get("message_id"))
                    if handled:
                        continue
                    if text in flow.WORDS:
                        with self.lock:
                            ns = self.snapshot(last_session=True)
                            r = self.flow_read(ns) if ns else None
                        tg_send(flow.message(r) if r else "⏸️ البيانات ما تكفي الحين.", chat)
                    elif hero.is_command(text):
                        self.hero_reply(chat)
                    elif reports.parse(text):
                        self.report_reply(reports.parse(text), chat)
                    elif want:
                        self.ask_reply(want, chat, m.get("date"))
                    elif reports.is_report(text):
                        self.full_report(chat)
                    elif text.startswith("/stats"):
                        tg_send(self.stats_text(), chat)
                    elif text.startswith("/status"):
                        tg_send(f"✅ البوت يعمل\nالوقت (نيويورك): "
                                f"{datetime.now(NY).strftime('%Y-%m-%d %H:%M')}\n"
                                f"صفقات اليوم: {self.count}", chat)
                    elif help_text.is_command(text):
                        tg_send(help_text.TEXT, chat)
            except Exception as e:
                log.exception("خطأ في استقبال الأوامر")
                self.alert_error("استقبال الأوامر", e)
                if asking:
                    tg_send("⏸️ تعذر تنفيذ طلبك، أرسله مرة ثانية بعد دقيقة.", asking)
                time.sleep(5)


def main():
    need = {"TELEGRAM_TOKEN": TG_TOKEN, "TELEGRAM_CHAT_ID": TG_CHAT}
    missing = [k for k, v in need.items() if not v]
    if missing:
        raise SystemExit("متغيرات بيئية ناقصة: " + ", ".join(missing))
    now = datetime.now(NY)
    test = os.getenv("TEST_MINUTES")
    if test:                                   # تشغيل تجريبي يدوي
        until = now + timedelta(minutes=int(test))
    elif os.getenv("CI_WINDOWS") == "1":       # تشغيل GitHub Actions على مرحلتين
        t = now.time()
        if now.weekday() >= 5 or t >= dtime(16, 35) or t < dtime(8, 55):
            log.info("خارج نافذة التشغيل؛ إنهاء.")
            return
        stop = dtime(12, 40) if t < dtime(12, 40) else dtime(16, 35)
        until = now.replace(hour=stop.hour, minute=stop.minute, second=0, microsecond=0)
    else:
        until = None                           # تشغيل دائم على خادم عادي
    global muhazzem
    import muhazzem
    bot = Bot()
    threading.Thread(target=bot.commands, daemon=True).start()
    tg_send("✅ البوت يعمل الآن. أرسل /report للحصول على تقرير فوري.")
    gamma_feed.start()                  # الجاما من القناة العامة
    orderflow.start("day", None)        # تجربة: تسجيل الأوردرفلو بالخلفية بدون رسائل
    bigopt.start(tg_send)               # أوبشن 500+ عقد (CBOE متأخر)
    bot.run(until)


if __name__ == "__main__":
    main()
