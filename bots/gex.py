"""جاما SPX (Gamma Exposure): تجلب سلسلة أوبشن SPX من CBOE (مجاني وبدون مفتاح)، تحسب الجاما
عند كل سترايك، وترسل نفس صيغة رسالتك مع قراءة تربطها بمستوياتك.

الحساب:
  جاما السترايك = جاما العقد × الـ Open Interest × 100 × السعر² × 0.01  (دولار لكل حركة 1%)
  الكول موجب والبوت سالب (نفس اتجاه رسالتك). صافي الجاما = مجموع الكل.
  Zero Gamma = السعر اللي ينقلب عنده مجموع الجاما من موجب لسالب (مسح أسعار حول السعر بحساب Black-Scholes).
الاستخدام من البوتات:
  gex.is_command(text)          أمر "جاما"
  gex.report(now)               الرسالة الكاملة (جلب + حساب + ربط بالمستويات)
  gex.signal_line(side, price)  سطر قصير يُضاف للإشارات (كول/بوت)
  gex.context_text(price)       نص للمحلل (المحزم)
"""
import json
import math
import os
import re
import statistics
import base64
import threading
import time
from collections import namedtuple
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import requests

import sweep

NY = ZoneInfo("America/New_York")
TZ = ZoneInfo(os.getenv("GEX_TZ", "America/New_York"))      # توقيت سطر الوقت في الرسالة
TZ_NAME = os.getenv("GEX_TZ_NAME", "نيويورك")
SYSTEM_TAG = "🟣 نظام الجاما (GEX)"
CBOE = "https://cdn.cboe.com/api/global/delayed_quotes/options/_SPX.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124 Safari/537.36", "Accept": "application/json"}
WORDS = {"جاما", "الجاما", "gamma", "gex", "/gamma", "/gex", "جاما الان", "جاما الآن"}
EXPIRY = os.getenv("GEX_EXPIRY", "").strip()      # فاضي = أقرب انتهاء | all = كل التواريخ | 20261221 = تاريخ محدد
OPT = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")
CACHE_SEC = 90
Bar = namedtuple("Bar", "t o h l c")
_lock = threading.Lock()
_cache = {"t": 0.0, "fail": 0.0, "data": None}


def is_command(text):
    return (text or "").strip().lower() in WORDS


# ───────────────────────── جلب سلسلة الأوبشن ─────────────────────────
def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _iv(x):
    v = _num(x) or 0.0
    return v / 100 if v > 3 else v


def _stamp(x):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(str(x)[:26], fmt).replace(tzinfo=NY)
        except ValueError:
            continue
    return None


def fetch_chain():
    """يرجع (سعر SPX من CBOE، وقت تحديث البيانات، صفوف الأوبشن)."""
    last = None
    for _ in range(3):
        try:
            r = requests.get(CBOE, headers=UA, timeout=30)
            r.raise_for_status()
            j = r.json()
            d = j.get("data") or {}
            rows = d.get("options") or []
            if not rows:
                raise ValueError("سلسلة الأوبشن فارغة")
            spot = _num(d.get("current_price")) or _num(d.get("close")) or _num(d.get("prev_day_close"))
            if not spot:
                raise ValueError("ما وصل سعر SPX")
            return spot, _stamp(j.get("timestamp") or d.get("last_trade_time")), rows
        except Exception as e:
            last = e
            time.sleep(2)
    raise RuntimeError(f"تعذر جلب سلسلة SPX من CBOE: {type(last).__name__}: {last}")


def parse_rows(rows):
    out = []
    for o in rows:
        m = OPT.match(str(o.get("option", "")))
        if not m:
            continue
        try:
            exp = datetime.strptime(m.group(2), "%y%m%d").date()
        except ValueError:
            continue
        out.append({"exp": exp, "right": m.group(3), "k": int(m.group(4)) / 1000.0,
                    "oi": _num(o.get("open_interest")) or 0.0, "iv": _iv(o.get("iv")),
                    "gamma": _num(o.get("gamma")) or 0.0})
    return out


def pick_expiry(opts, now):
    """أقرب انتهاء لم ينتهِ. بعد 4:15 م نيويورك ينتقل لليوم التالي."""
    exps = sorted({o["exp"] for o in opts})
    today = now.astimezone(NY)
    for e in exps:
        if e > today.date() or (e == today.date() and today.time() < dtime(16, 15)):
            return e
    return exps[-1] if exps else None


# ───────────────────────── الحساب ─────────────────────────
def bs_gamma(s, k, t, iv):
    if min(s, k, t, iv) <= 0:
        return 0.0
    v = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * iv * iv * t) / v
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (s * v)


def _years(exp, now):
    end = datetime(exp.year, exp.month, exp.day, 16, 0, tzinfo=NY)
    return max((end - now).total_seconds(), 1800) / (365 * 24 * 3600)     # نصف ساعة كحد أدنى لعقود نفس اليوم


def _exposure(o, s, now):
    g = bs_gamma(s, o["k"], _years(o["exp"], now), o["iv"]) if o["iv"] > 0 else o["gamma"]
    return (1 if o["right"] == "C" else -1) * g * o["oi"] * 100 * s * s * 0.01


def zero_gamma(s, opts, now):
    """السعر اللي ينقلب عنده مجموع الجاما، الأقرب للسعر الحالي. None لو ما فيه تقاطع ضمن ±8%."""
    live = [o for o in opts if o["oi"] > 0 and o["iv"] > 0]
    if not live:
        return None
    grid = [s * (0.92 + 0.002 * i) for i in range(81)]
    vals = [sum(_exposure(o, g, now) for o in live) for g in grid]
    cross = []
    for i in range(80):
        a, b = vals[i], vals[i + 1]
        if a == 0:
            cross.append(grid[i])
        elif a * b < 0:
            cross.append(grid[i] + (grid[i + 1] - grid[i]) * a / (a - b))
    return min(cross, key=lambda x: abs(x - s)) if cross else None


MAGNET_SPAN = 5.0       # السترايكات اللي بينها 5 نقاط أو أقل تعتبر تجمع واحد


def find_magnet(rows, price):
    """rows: [(سترايك، جاما)]. المغناطيس = وسط أقوى تجمع سترايكات متقاربة ضمن 1% من السعر،
    مو أكبر سترايك لحاله. عند التساوي: الأكبر جاما ثم الأقرب للسعر."""
    mag = {}
    for k, v in rows:
        if abs(k - price) <= price * 0.01:
            mag[k] = mag.get(k, 0) + abs(v)
    if not mag:
        return None
    return max(mag, key=lambda k: (sum(v for j, v in mag.items() if abs(j - k) <= MAGNET_SPAN),
                                   mag[k], -abs(k - price)))


def compute(spot, stamp, opts, now, price=None):
    """يحسب كل شيء. price = السعر الحي (لو مختلف عن سعر CBOE مثل الليل)."""
    price = price or spot
    if EXPIRY.lower() == "all":
        exp, chosen = "ALL", list(opts)
    else:
        if len(EXPIRY) == 8 and EXPIRY.isdigit():
            exp = datetime.strptime(EXPIRY, "%Y%m%d").date()
        else:
            exp = pick_expiry(opts, now)
        chosen = [o for o in opts if o["exp"] == exp]
    if not chosen:
        raise ValueError("ما لقيت عقود لتاريخ الانتهاء المطلوب")
    calls, puts = {}, {}
    for o in chosen:
        if o["oi"] <= 0:
            continue
        x = _exposure(o, price, now)
        side = calls if o["right"] == "C" else puts
        side[o["k"]] = side.get(o["k"], 0.0) + x
    top_c = sorted(calls.items(), key=lambda kv: -kv[1])[:5]
    top_p = sorted(puts.items(), key=lambda kv: kv[1])[:5]
    tc, tp = sum(calls.values()), sum(puts.values())
    zg = zero_gamma(price, chosen, now)
    above = [kv for kv in calls.items() if kv[0] >= price]
    below = [kv for kv in puts.items() if kv[0] <= price]
    call_wall = max(above, key=lambda kv: kv[1])[0] if above else (top_c[0][0] if top_c else None)
    put_wall = min(below, key=lambda kv: kv[1])[0] if below else (top_p[0][0] if top_p else None)
    magnet = find_magnet(list(calls.items()) + list(puts.items()), price)
    return {"exp": exp, "price": price, "cboe_spot": spot, "stamp": stamp, "now": now,
            "top_c": top_c, "top_p": top_p, "tc": tc, "tp": tp, "net": tc + tp, "zg": zg,
            "pos": (price >= zg) if zg else (tc + tp) > 0,
            "call_wall": call_wall, "put_wall": put_wall, "magnet": magnet}


# ───────────────────────── رسالتك (أنت ترسل الجاما للبوت) ─────────────────────────
USER_FILE = "gex_user.json"
USER_MAX_AGE = 15 * 60          # رسالتك تعتبر حديثة 15 دقيقة، وبعدها نرجع لـ CBOE
_NUM = r"(-?[\d,]+(?:\.\d+)?)"


def is_user_message(text):
    return "gamma exposure update" in (text or "").lower()


def _f(s):
    return float(s.replace(",", ""))


def parse_user(text, now=None):
    """يقرأ رسالة الجاما بصيغتك ويرجع نفس شكل compute() أو None لو الرسالة ناقصة."""
    now = now or datetime.now(NY)
    t = " ".join((text or "").split())
    low = t.lower()
    i_call, i_put = low.find("top 5 call"), low.find("top 5 put")
    if i_call < 0 or i_put < 0:
        return None
    row = re.compile(r"strike:\s*\$?([\d,]+(?:\.\d+)?)\s*\|\s*gamma:\s*" + _NUM, re.I)
    top_c = [(_f(a), _f(b)) for a, b in row.findall(t[i_call:i_put])]
    j = re.search(r"total call gamma", low)
    top_p = [(_f(a), _f(b)) for a, b in row.findall(t[i_put:j.start() if j else len(t)])]
    pm = re.search(r"current price:\s*\$?([\d,]+(?:\.\d+)?)", t, re.I)
    if not top_c or not top_p or not pm:
        return None
    price = _f(pm.group(1))

    def grab(label):
        m = re.search(label + r":?\s*" + _NUM, t, re.I)
        return _f(m.group(1)) if m else None

    tc, tp, net = grab("total call gamma"), grab("total put gamma"), grab("net gamma")
    tc = tc if tc is not None else sum(v for _, v in top_c)
    tp = tp if tp is not None else sum(v for _, v in top_p)
    net = net if net is not None else tc + tp
    zm = re.search(r"zero gamma:\s*\$?([\d,]+(?:\.\d+)?)", t, re.I)
    zg = _f(zm.group(1)) if zm else None
    em = re.search(r"\((\d{8})\)", t)
    try:
        exp = datetime.strptime(em.group(1), "%Y%m%d").date() if em else now.date()
    except ValueError:
        exp = now.date()
    above = [kv for kv in top_c if kv[0] >= price]
    below = [kv for kv in top_p if kv[0] <= price]
    return {"exp": exp, "price": price, "cboe_spot": price, "stamp": None, "now": now, "top_c": top_c[:5],
            "top_p": top_p[:5], "tc": tc, "tp": tp, "net": net, "zg": zg,
            "pos": (price >= zg) if zg else net > 0,
            "call_wall": (max(above, key=lambda kv: kv[1]) if above else top_c[0])[0],
            "put_wall": (min(below, key=lambda kv: kv[1]) if below else top_p[0])[0],
            "magnet": find_magnet(top_c[:5] + top_p[:5], price), "user": True}


def _save_user(c):
    d = {k: v for k, v in c.items() if k not in ("now", "stamp")}
    d["exp"] = str(c["exp"])
    d["saved"] = time.time()
    try:
        with open(USER_FILE + ".tmp", "w", encoding="utf-8") as fh:     # كتابة كاملة ثم تبديل
            json.dump(d, fh, ensure_ascii=False)
        os.replace(USER_FILE + ".tmp", USER_FILE)
    except OSError:
        pass


def load_user(max_age=USER_MAX_AGE):
    """آخر رسالة جاما أرسلتها (إذا حديثة) بنفس شكل compute()، أو None."""
    try:
        with open(USER_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        if time.time() - d["saved"] > max_age:
            return None
        d["exp"] = datetime.strptime(d["exp"], "%Y-%m-%d").date()
        d["now"], d["stamp"] = datetime.now(NY), None
        d["top_c"] = [tuple(x) for x in d["top_c"]]
        d["top_p"] = [tuple(x) for x in d["top_p"]]
        return d
    except Exception:
        return None


def price_line(price, live=None, lv=None):
    """سطر سعر SPX الحالي في رد رسالتك. live = السعر اللحظي من البوت، وإلا مصدر المستويات، وإلا سعر رسالتك."""
    now_price = live or (lv["price"] if lv else None)
    if not now_price or abs(now_price - price) > 150:      # ما فيه مصدر حي، أو فرق كبير = مصدر غلط
        return f"💵 سعر SPX الحالي: {price:,.2f} (من رسالتك)"
    moved = now_price - price
    extra = f" | {moved:+.1f} عن سعر رسالتك {price:,.2f}" if abs(moved) >= 0.5 else ""
    return f"💵 سعر SPX الحالي: {now_price:,.2f}{extra}"


def reprice(c, price):
    """نفس رسالتك لكن على سعر ثاني: يعيد تحديد الجدران والمغناطيس ونوع الجاما."""
    above = [kv for kv in c["top_c"] if kv[0] >= price]
    below = [kv for kv in c["top_p"] if kv[0] <= price]
    return {**c, "price": price,
            "pos": (price >= c["zg"]) if c["zg"] else c["net"] > 0,
            "call_wall": (max(above, key=lambda kv: kv[1]) if above else c["top_c"][0])[0],
            "put_wall": (min(below, key=lambda kv: kv[1]) if below else c["top_p"][0])[0],
            "magnet": find_magnet(list(c["top_c"]) + list(c["top_p"]), price)}


def handle_user(text, now=None, live=None):
    """يستقبل رسالتك، يحفظها، ويرجع رد التحليل (أو None لو الرسالة ما انقرأت)."""
    now = now or datetime.now(NY)
    c = parse_user(text, now)
    if not c:
        return None
    prev = load_user(max_age=3 * USER_MAX_AGE)
    prev = {k: prev[k] for k in ("price", "net", "pos", "call_wall", "put_wall")} if prev else None
    _save_user(c)
    with _lock:
        _cache.update(t=0.0, fail=0.0)
    try:
        lv = market_levels(now)
    except Exception as e:
        print("gex levels:", type(e).__name__, e)
        lv = None
    head = price_line(c["price"], live, lv)
    now_price = live or (lv["price"] if lv else None)
    # خارج الجلسة سعر رسالتك ثابت على الإغلاق، فنحسب كل شيء على السعر اللحظي
    if not _rth(now) and now_price and abs(now_price - c["price"]) <= 150:
        c = reprice(c, now_price)
        if lv and live:
            lv = {**lv, "price": live, "src": "Hyperliquid محوّل إلى SPX", "age": 0}
        head += "\n📌 الحساب تحت على السعر اللحظي"
    if lv and abs(lv["price"] - c["price"]) > 40:      # مصدرنا بعيد عن سعرك: نكتفي بسعرك
        lv = None
    lines = analysis(c, lv, prev)
    c["read"] = [x for x in lines[1:] if x is not None]
    _save_user(c)
    publish_async(c, "user")
    return "📥 وصلت رسالة الجاما، هذي قراءتها:\n" + head + "\n" + "\n".join(lines[1:])


# ───────────────────────── نشر الجاما للوحة الويب ─────────────────────────
PAGE_FILE = "state/gamma.json"


def add_history(hist, body, keep=500):
    """سجل الجدران مع الوقت، ترسم منه خريطة الجاما في اللوحة خطوطها المتدرجة."""
    point = {"t": body["updated"], "cw": body["call_wall"], "pw": body["put_wall"],
             "zg": body["zg"], "m": body["magnet"]}
    return (list(hist) + [point])[-keep:]


def publish(c, source="user"):
    """يكتب الجاما في state/gamma.json بالمستودع (GitHub API) ثم يشغل بناء اللوحة. يشتغل فقط داخل GitHub Actions
    (يحتاج GITHUB_TOKEN وGITHUB_REPOSITORY). يرجع True لو انكتب."""
    tok = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    repo = os.getenv("GITHUB_REPOSITORY")
    if not tok or not repo:
        return False
    ref = os.getenv("GITHUB_REF_NAME") or "main"
    head = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    body = {"updated": int(time.time()), "source": source, "exp": str(c["exp"]), "price": c["price"],
            "net": c["net"], "tc": c["tc"], "tp": c["tp"], "zg": c["zg"], "pos": bool(c["pos"]),
            "call_wall": c["call_wall"], "put_wall": c["put_wall"], "magnet": c["magnet"],
            "top_c": [list(x) for x in c["top_c"]], "top_p": [list(x) for x in c["top_p"]],
            "read": c.get("read") or []}
    url = f"https://api.github.com/repos/{repo}/contents/{PAGE_FILE}"
    sha, old = None, {}
    r = requests.get(url, headers=head, params={"ref": ref}, timeout=20)
    if r.ok:
        sha = r.json().get("sha")
        try:
            old = json.loads(base64.b64decode(r.json().get("content") or ""))
        except ValueError:
            old = {}
    body["history"] = add_history(old.get("history") or [], body)
    put = {"message": "gamma update", "branch": ref,
           "content": base64.b64encode(json.dumps(body, ensure_ascii=False).encode("utf-8")).decode()}
    if sha:
        put["sha"] = sha
    r = requests.put(url, headers=head, json=put, timeout=30)
    if not r.ok:
        print("gex publish:", r.status_code, r.text[:200])
        return False
    requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/dashboard.yml/dispatches",
                  headers=head, json={"ref": ref}, timeout=20)
    return True


def publish_async(c, source="user"):
    def run():
        try:
            publish(c, source)
        except Exception as e:
            print("gex publish error:", type(e).__name__, e)
    threading.Thread(target=run, daemon=True).start()


def get(now=None, price=None, force=False):
    """نتيجة محسوبة مع كاش 90 ثانية. يرجع None لو فشل الجلب (ولا يرمي خطأ) — يستخدمه البوت وقت الإشارات.
    أرقامك (آخر رسالة أرسلتها خلال 15 دقيقة) لها الأولوية على CBOE."""
    mine = load_user()
    if mine:
        return mine
    now = now or datetime.now(NY)
    with _lock:
        t = time.time()
        if not force and _cache["data"] and t - _cache["t"] < CACHE_SEC:
            return _cache["data"]
        if not force and t - _cache["fail"] < 120:
            return _cache["data"]
        try:
            spot, stamp, rows = fetch_chain()
            _cache["data"] = compute(spot, stamp, parse_rows(rows), now, price)
            _cache["t"] = t
        except Exception as e:
            print("gex:", type(e).__name__, e)
            _cache["fail"] = t
        return _cache["data"]


# ───────────────────────── المستويات (Yahoo) ─────────────────────────
def yahoo(symbol, interval="5m", rng="5d"):
    err = None
    for host in ("query1", "query2"):
        try:
            r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}",
                             params={"interval": interval, "range": rng}, headers=UA, timeout=20)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            out = []
            for i, ts in enumerate(res.get("timestamp") or []):
                o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                if None not in (o, h, l, c):
                    out.append(Bar(datetime.fromtimestamp(ts, NY), o, h, l, c))
            return out
        except Exception as e:
            err = e
    raise RuntimeError(f"Yahoo {symbol}: {err}")


def _rth(t):
    return t.weekday() < 5 and dtime(9, 30) <= t.time() < dtime(16, 0)


def _ema(vals, n):
    k, e = 2 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def market_levels(now):
    """سعر SPX الحي (من ES ليلاً بعد تعديل الفرق) + مستويات أمس واليوم + الاتجاه + مناطق Call/Put. None لو تعذر."""
    spx = [b for b in yahoo("^GSPC") if _rth(b.t)]
    if not spx:
        return None
    last = spx[-1]
    open_now = _rth(now) and now - last.t < timedelta(minutes=20)
    if open_now:
        day = [b for b in spx if b.t.date() == last.t.date()]
        prev = [b for b in spx if b.t.date() < last.t.date()]
        prev = [b for b in prev if b.t.date() == prev[-1].t.date()] if prev else []
        bars, src = [b for b in spx], "SPX"
    else:
        es = yahoo("ES=F")
        cash = {b.t: b.c for b in spx}
        diffs = [b.c - cash[b.t] for b in es if b.t in cash][-12:]
        if not diffs:
            return None
        basis = statistics.median(diffs)
        bars = [Bar(b.t, b.o - basis, b.h - basis, b.l - basis, b.c - basis) for b in es]
        since = datetime.combine(last.t.date(), dtime(16, 0), NY)
        day = [b for b in bars if b.t >= since]
        prev = [b for b in spx if b.t.date() == last.t.date()]
        src = "ES محوّل إلى SPX"
    if not prev or not day:
        return None
    closed = [b for b in bars if b.t + timedelta(minutes=5) <= now]
    if len(closed) < 60:
        return None
    price = bars[-1].c
    cl = [b.c for b in closed[-120:]]
    e20, e50 = _ema(cl, 20), _ema(cl, 50)
    trend = "up" if (e20 > e50 and price > e20) else "down" if (e20 < e50 and price < e20) else "range"
    atr5 = statistics.mean(b.h - b.l for b in closed[-14:])
    lv = {"price": price, "src": src, "trend": trend, "atr5": atr5, "age": (now - bars[-1].t).total_seconds() / 60,
          "prev_high": max(b.h for b in prev), "prev_low": min(b.l for b in prev), "prev_close": prev[-1].c,
          "day_high": max(b.h for b in day), "day_low": min(b.l for b in day),
          "day_name": "اليوم" if open_now else "الليل", "call_zone": None, "put_zone": None}
    try:
        import zones
        z = zones.read(closed, atr5 * 3, price, {"up": "up", "down": "down"}.get(trend, "range"))
        if z:
            lv["call_zone"], lv["put_zone"] = z.call, z.put
    except Exception as e:
        print("gex zones:", type(e).__name__)
    return lv


def named_levels(lv):
    """كل المستويات المعروفة: (الاسم، السعر)."""
    out = []
    if lv:
        n = lv["day_name"]
        out += [("قمة أمس", lv["prev_high"]), ("قاع أمس", lv["prev_low"]), ("إغلاق أمس", lv["prev_close"]),
                (f"قمة {n}", lv["day_high"]), (f"قاع {n}", lv["day_low"])]
        if lv.get("call_zone") is not None:
            out.append(("Call zone", lv["call_zone"]))
        if lv.get("put_zone") is not None:
            out.append(("Put zone", lv["put_zone"]))
    try:
        import liquidity
        liq = liquidity.load(datetime.now(NY)) or {}
        out += [("سيولتك كول", float(v)) for v in liq.get("calls", [])]
        out += [("سيولتك بوت", float(v)) for v in liq.get("puts", [])]
    except Exception:
        pass
    return out


# ───────────────────────── الرسالة ─────────────────────────
def _n(x):
    return f"{x:,.0f}"


def main_block(c):
    t = c["now"].astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")
    exp = c["exp"] if c["exp"] == "ALL" else c["exp"].strftime("%Y%m%d")
    out = [f"📊 SPX Gamma Exposure Update ({exp})", f"🕒 {t}", f"💵 Current Price: ${c['price']:,.2f}", "",
           "Top 5 Call Positions (Positive Gamma):"]
    out += [f"- Strike: ${k:,.0f} | Gamma: {_n(v)}" for k, v in c["top_c"]]
    out += ["", "Top 5 Put Positions (Negative Gamma):"]
    out += [f"- Strike: ${k:,.0f} | Gamma: {_n(v)}" for k, v in c["top_p"]]
    zg = f"${c['zg']:,.2f}" if c["zg"] else "غير متاح"
    out += ["", f" Total Call Gamma: {_n(c['tc'])}", f" Total Put Gamma: {_n(c['tp'])}",
            f"⚖️ Net Gamma: {_n(c['net'])}",
            f"🎯 Zero Gamma: {zg} → {'🟢 Positive Gamma' if c['pos'] else '🔴 Negative Gamma'} "]
    return "\n".join(out)


def _near(c, lv):
    base = lv["atr5"] * 1.5 if lv else c["price"] * 0.0008
    return max(6.0, base)


def link_lines(c, lv):
    """يربط مستويات الجاما (الجدران والمغناطيس وصفر الجاما) بباقي المستويات إذا تلاقت."""
    tol = max(5.0, _near(c, lv) * 0.8)
    keys = [("جدار الكول", c["call_wall"]), ("جدار البوت", c["put_wall"]),
            ("المغناطيس", c["magnet"]), ("صفر الجاما", c["zg"])]
    others = named_levels(lv)
    out = []
    for name, k in keys:
        if k is None:
            continue
        hit = [f"{n2} {v:,.0f}" for n2, v in others if abs(v - k) <= tol]
        if hit:
            out.append(f"• {name} {k:,.0f} يتوافق مع " + " + ".join(hit[:3]) + " ✅ تجمّع قوي")
    return out[:4]


def scenario(c, lv):
    p, cw, pw, zg = c["price"], c["call_wall"], c["put_wall"], c["zg"]
    near = _near(c, lv)
    trend = lv["trend"] if lv else None
    tr = {"up": "صاعد", "down": "هابط", "range": "متذبذب"}.get(trend, "")
    lines = []
    if c["pos"]:
        if cw and 0 <= cw - p <= near:
            lines.append(f"🔴 السعر عند جدار الكول {cw:,.0f}: مقاومة قوية، الأرجح رفض ونزول. لا تدخل كول جديد هنا")
            side = "PUT"
        elif pw and 0 <= p - pw <= near:
            lines.append(f"🟢 السعر عند جدار البوت {pw:,.0f}: دعم قوي، الأرجح ارتداد للأعلى")
            side = "CALL"
        elif cw and p > cw:
            lines.append(f"⚠️ السعر فوق جدار الكول {cw:,.0f}: الأرجح يرجع تحته ما لم يثبت فوقه بإغلاق ساعة")
            side = "PUT"
        elif pw and p < pw:
            lines.append(f"⚠️ السعر تحت جدار البوت {pw:,.0f}: الأرجح يرجع فوقه ما لم يثبت تحته بإغلاق ساعة")
            side = "CALL"
        else:
            lines.append(f"⚪ تماسك بين {pw:,.0f} و {cw:,.0f}: بيع قرب الأعلى وشراء قرب الأدنى، ولا تطارد الوسط"
                         if cw and pw else "⚪ جاما موجبة: ميل للتماسك، لا تطارد الحركة")
            side = None
    else:
        lines.append("⚡ جاما سالبة: الحركة تتسارع ولا يوجد ما يكبحها")
        if pw and p - pw <= near:
            lines.append(f"🔴 السعر عند جدار البوت {pw:,.0f}: كسره بإغلاق شمعة = هبوط سريع، والارتداد منه ضعيف")
            side = "PUT"
        elif cw and cw - p <= near:
            lines.append(f"🟢 السعر عند جدار الكول {cw:,.0f}: اختراقه بإغلاق شمعة = صعود سريع")
            side = "CALL"
        else:
            side = None
    if side and trend in ("up", "down"):
        want = "up" if side == "CALL" else "down"
        lines.append(("✅ يوافق" if trend == want else "⚠️ عكس") + f" اتجاه 5 دقايق الحالي ({tr})")
    return lines


def analysis(c, lv, prev=None):
    p = c["price"]
    out = ["", "🧠 قراءة الجاما",
           "النظام: " + ("🟢 موجبة — الأسعار تميل للتماسك والارتداد بين الجدران" if c["pos"]
                         else "🔴 سالبة — الحركات تتسارع والاختراقات تكمل")]
    walls = []
    if c["call_wall"]:
        walls.append(f"🧱 جدار الكول {c['call_wall']:,.0f} ({c['call_wall'] - p:+.0f})")
    if c["put_wall"]:
        walls.append(f"جدار البوت {c['put_wall']:,.0f} ({c['put_wall'] - p:+.0f})")
    if walls:
        out.append("  |  ".join(walls))
    if c["magnet"]:
        out.append(f"🧲 المغناطيس (أقوى تجمع) {c['magnet']:,.0f} ({c['magnet'] - p:+.0f})")
    if c["zg"]:
        out.append(f"⚖️ صفر الجاما {c['zg']:,.0f} ({c['zg'] - p:+.0f}): "
                   + ("كسره لتحت يحوّل السوق لجاما سالبة وتتسارع الحركة" if c["pos"]
                      else "الرجوع فوقه يهدّي السوق ويرجع التماسك"))
    links = link_lines(c, lv)
    if links:
        out += ["", "🔗 الربط بمستوياتك"] + links
    out += ["", "🎯 السيناريو"] + scenario(c, lv)
    if prev:
        d = []
        if prev.get("net"):
            d.append(f"صافي الجاما {(c['net'] - prev['net']) / abs(prev['net']) * 100:+.0f}%")
        d.append(f"السعر {p - prev['price']:+.1f}")
        for key, name in (("call_wall", "جدار الكول"), ("put_wall", "جدار البوت")):
            if prev.get(key) and c[key] and prev[key] != c[key]:
                d.append(f"{name} {prev[key]:,.0f}→{c[key]:,.0f}")
        if prev.get("pos") is not None and prev["pos"] != c["pos"]:
            d.append("⚠️ تغيّر النظام إلى " + ("موجبة 🟢" if c["pos"] else "سالبة 🔴"))
        out += ["", "↔️ منذ آخر تحديث: " + " | ".join(d)]
    if c["stamp"]:
        age = (c["now"] - c["stamp"]).total_seconds() / 60
        out.append(f"📡 CBOE: تحديث {c['stamp'].astimezone(TZ).strftime('%H:%M')} ({TZ_NAME}) — عمر البيانات {max(age, 0):.0f} د"
                   + (" ⚠️ متأخرة" if age > 25 else ""))
    if lv:
        out.append(f"💵 السعر من {lv['src']} (عمر آخر شمعة {max(lv['age'], 0):.0f} د)")
    return out


def brief(c):
    return {k: c[k] for k in ("price", "net", "pos", "call_wall", "put_wall")}


def report(now=None, prev=None, tag=True):
    """يرجع (النص الكامل، c). يرمي خطأ لو فشل الجلب — البوت المستقل ينبّه عليه.
    tag=False لردود الأوامر داخل بوت النهار والليل (هم يضيفون اسم النظام)."""
    now = now or datetime.now(NY)
    mine = None if tag else load_user()          # أمر "جاما": آخر قراءة من القناة أو من رسالتك
    if mine:
        lines = analysis(mine, None, prev)
        mine["read"] = [x for x in lines[1:] if x is not None]
        return main_block(mine) + "\n" + "\n".join(mine["read"]), mine
    spot, stamp, rows = fetch_chain()
    try:
        lv = market_levels(now)
    except Exception as e:
        print("gex levels:", type(e).__name__, e)
        lv = None
    price = lv["price"] if lv and abs(lv["price"] - spot) < 150 else None   # فرق كبير = مصدر غلط، نرجع لسعر CBOE
    c = compute(spot, stamp, parse_rows(rows), now, price)
    with _lock:
        _cache.update(t=time.time(), data=c)
    lines = analysis(c, lv if price else None, prev)
    c["read"] = lines[1:]
    return (f"{SYSTEM_TAG}\n" if tag else "") + main_block(c) + "\n" + "\n".join(lines), c


# ───────────────────────── تنبيه القرب من الجدار وإشارة الرفض ─────────────────────────
WALL_NEAR = 5.0        # تنبيه لما يكون السعر على بعد 5 نقاط من الجدار
WALL_REARM = 15.0      # ما يتكرر تنبيه نفس الجدار إلا بعد ما يبتعد السعر 15 نقطة
WALL_TOUCH = 2.0       # الشمعة تعتبر وصلت الجدار لو بقي عليه نقطتين أو أقل


def _wall(c, side, ref):
    """أقوى جدار كول فوق السعر المرجعي، أو أقوى جدار بوت تحته."""
    if side == "CALL":
        ks = [k for k, _ in c["top_c"] if k >= ref - WALL_TOUCH]      # top_c مرتبة من الأقوى
    else:
        ks = [k for k, _ in c["top_p"] if k <= ref + WALL_TOUCH]
    return ks[0] if ks else None


CHANGE_HOLD = 3 * 60        # التغير لازم يثبت 3 دقايق (القراءة تتذبذب بين سترايكين)
CHANGE_COOLDOWN = 10 * 60   # ما يتكرر إشعار نفس المستوى قبل 10 دقايق
ZG_STEP = 5.0               # صفر الجاما يتحرك كل قراءة، ننبه لو تحرك 5 نقاط أو أكثر
LEVEL_NAMES = (("call_wall", "جدار الكول", 0), ("put_wall", "جدار البوت", 0),
               ("magnet", "المغناطيس", 0), ("zg", "صفر الجاما", 1))


def level_changes(state, c, now):
    """إشعار تغير الجدارين أو المغناطيس أو صفر الجاما. من قراءة القناة أو رسالتك فقط (CBOE متأخرة وتختلف)."""
    if not c or not c.get("user"):
        return []
    base = state.setdefault("levels", {})
    pend = state.setdefault("pending", {})
    sent = state.setdefault("changed", {})
    lines = []
    for key, name, digits in LEVEL_NAMES:
        value = c.get(key)
        if not value:
            continue
        step = ZG_STEP if key == "zg" else 0.5
        if key not in base:                              # أول قراءة: نحفظها بدون إشعار
            base[key] = value
            continue
        if abs(value - base[key]) < step:
            pend.pop(key, None)
            continue
        held = pend.get(key)
        if not held or abs(value - held[0]) >= step:
            pend[key] = [value, now]
            continue
        if now - held[1] < CHANGE_HOLD or (key in sent and now - sent[key] < CHANGE_COOLDOWN):
            continue
        arrow = "⬆️" if value > base[key] else "⬇️"
        lines.append(f"{arrow} {name}: {base[key]:,.{digits}f} صار {value:,.{digits}f}")
        base[key], sent[key] = value, now
        del pend[key]
    if not lines:
        return []
    return ["🔔 تغير في مستويات الجاما\n" + "\n".join(lines) + f"\n💵 السعر {c['price']:,.1f}"]


def wall_alerts(state, ns, c=None):
    """تنبيه القرب من الجدار، ومعه استراتيجية القاما (كنس الجدار ثم المتابعة) من sweep.py."""
    c = c or get()
    if getattr(ns, "stale", False) or not ns.closed:
        return []
    out = sweep.step(state, ns, c)                    # المتابعة تشتغل حتى لو بيانات الجاما غير متاحة
    if not c:
        return out
    out += level_changes(state, c, ns.now.timestamp())
    price = ns.price
    near = state.setdefault("near", {})
    regime = "جاما موجبة 🟢" if c["pos"] else "جاما سالبة 🔴 (الاختراق وارد أكثر، خفف)"
    for wall_side in ("CALL", "PUT"):
        name = "جدار الكول" if wall_side == "CALL" else "جدار البوت"
        for key in [x for x in near if x.startswith(wall_side)]:
            if abs(price - float(key[len(wall_side):])) > WALL_REARM:
                del near[key]
        k = _wall(c, wall_side, price)
        if k is not None and abs(k - price) <= WALL_NEAR and f"{wall_side}{k:.0f}" not in near:
            near[f"{wall_side}{k:.0f}"] = True
            if state.get("trade") and state["trade"]["wall"] == k:      # توّها إشارة على نفس الجدار
                continue
            watch = "كنس ورجوع = إشارة بوت" if wall_side == "CALL" else "كنس ورجوع = إشارة كول"
            out.append(f"⚠️ تنبيه قاما: السعر قرب من {name} {k:,.0f}\n"
                       f"السعر {price:,.1f} | باقي {abs(k - price):.1f} نقطة\n"
                       f"{f'انتظر إغلاق شمعة 5د: {watch}' if sweep.entry_time(ns.now) else 'خارج وقت الإشارات (9:45 إلى 3:30 نيويورك)'}\n⚡ {regime}")
    return out


# ───────────────────────── ربط مع الإشارات والمحلل ─────────────────────────
def signal_line(side, price):
    """سطر جاما يضاف لإشارة CALL أو PUT. فاضي لو البيانات غير متاحة. تنبيه فقط، ما يلغي الإشارة."""
    c = get()
    if not c or not price:
        return ""
    try:
        near = max(6.0, price * 0.0008)
        reg = "جاما موجبة 🟢" if (price >= c["zg"] if c["zg"] else c["net"] > 0) else "جاما سالبة 🔴"
        cw, pw = c["call_wall"], c["put_wall"]
        up = cw - price if cw and cw >= price else None
        dn = price - pw if pw and pw <= price else None
        head = f"⚡ {reg}"
        if cw:
            head += f" | جدار كول {cw:,.0f} ({cw - price:+.0f})"
        if pw:
            head += f" | جدار بوت {pw:,.0f} ({pw - price:+.0f})"
        if side == "CALL":
            if up is not None and up < near:
                tip = "⚠️ جدار الكول لاصق بالسعر: الصعود غالباً يتوقف عنده"
            elif dn is not None and dn < near:
                tip = "✅ السعر على جدار البوت (دعم) والمساحة للأعلى مفتوحة"
            else:
                tip = f"مساحة للجدار الأعلى +{up:.0f} نقطة" if up is not None else "السعر فوق جدار الكول: حذر"
        elif side == "PUT":
            if dn is not None and dn < near:
                tip = "⚠️ جدار البوت لاصق بالسعر: الهبوط غالباً يتوقف عنده"
            elif up is not None and up < near:
                tip = "✅ السعر على جدار الكول (مقاومة) والمساحة للأسفل مفتوحة"
            else:
                tip = f"مساحة للجدار الأدنى -{dn:.0f} نقطة" if dn is not None else "السعر تحت جدار البوت: حذر"
        else:
            tip = ""
        return "\n" + head + ("\n" + tip if tip else "")
    except Exception:
        return ""


def context_text(price=None):
    c = get()
    if not c:
        return ""
    p = price or c["price"]
    zg = f"{c['zg']:,.0f}" if c["zg"] else "؟"
    return (f"الجاما ({c['exp'] if c['exp'] == 'ALL' else c['exp'].strftime('%Y-%m-%d')}): "
            f"{'موجبة' if c['pos'] else 'سالبة'} | صافي {c['net'] / 1e9:+.2f} مليار | صفر الجاما {zg}\n"
            f"جدار الكول {c['call_wall'] or 0:,.0f} | جدار البوت {c['put_wall'] or 0:,.0f} | المغناطيس {c['magnet'] or 0:,.0f} | السعر {p:,.1f}")
