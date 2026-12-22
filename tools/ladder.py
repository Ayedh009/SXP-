"""سلم الأسعار: لكل سترايك قيمة الكول والبوت والصافي (سيولة OI / جاما / حجم). بدون أسعار العقود."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bots"))


def _n(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def build(rows, price, now, gex, span=60, step=5):
    """rows = صفوف CBOE الخام. يرجع dict أو None."""
    import re
    opt = re.compile(r"^[A-Z]+W?(\d{6})([CP])(\d{8})$")
    from datetime import datetime
    parsed = []
    for o in rows:
        m = opt.match(str(o.get("option", "")))
        if not m:
            continue
        try:
            exp = datetime.strptime(m.group(1), "%y%m%d").date()
        except ValueError:
            continue
        bid, ask, last = _n(o.get("bid")), _n(o.get("ask")), _n(o.get("last_trade_price"))
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else (last or max(bid, ask))
        parsed.append(dict(exp=exp, right=m.group(2), k=int(m.group(3)) / 1000.0,
                           oi=_n(o.get("open_interest")), vol=_n(o.get("volume")),
                           iv=gex._iv(o.get("iv")), gamma=_n(o.get("gamma")), mid=mid))
    if not parsed:
        return None
    exp = gex.pick_expiry(parsed, now)
    ch = [o for o in parsed if o["exp"] == exp]
    lo = math.floor((price - span) / step) * step
    hi = math.ceil((price + span) / step) * step
    tabs = {"liq": {}, "gex": {}, "vol": {}}
    for o in ch:
        if o["k"] % step or not lo <= o["k"] <= hi:
            continue
        sgn = 1 if o["right"] == "C" else -1
        i = 0 if sgn > 0 else 1
        for key, val in (("liq", o["oi"] * 100 * o["mid"]),
                         ("gex", abs(gex._exposure(o, price, now)) if o["oi"] > 0 else 0.0),
                         ("vol", o["vol"] * 100 * o["mid"])):
            row = tabs[key].setdefault(o["k"], [0.0, 0.0])
            row[i] += val
    strikes = [lo + step * i for i in range(int((hi - lo) / step) + 1)][::-1]
    out = {}
    for key, d in tabs.items():
        out[key] = [[k, round(d.get(k, [0, 0])[0]), round(-d.get(k, [0, 0])[1]),
                     round(d.get(k, [0, 0])[0] - d.get(k, [0, 0])[1])] for k in strikes]
    cs = sum(r[1] for r in out["vol"])
    ps = -sum(r[2] for r in out["vol"])
    if cs + ps <= 0:
        cs = sum(r[1] for r in out["liq"])
        ps = -sum(r[2] for r in out["liq"])
    hz = {}
    for side, r in (("call", "C"), ("put", "P")):
        cands = []
        for o in ch:
            if o["right"] != r or o["k"] % 5 or o["mid"] <= 0.05:
                continue
            dist = (o["k"] - price) if r == "C" else (price - o["k"])
            if 3 <= dist <= 40 and o["mid"] <= 3.0:
                be = o["k"] + o["mid"] if r == "C" else o["k"] - o["mid"]
                cands.append(dict(k=o["k"], px=round(o["mid"], 2), be=round(be, 2), dist=round(dist, 1), vol=int(o["vol"])))
        cands.sort(key=lambda c: c["dist"])
        hz[side] = cands[:3]
    share = round(100 * cs / (cs + ps)) if cs + ps > 0 else 50
    return dict(exp=str(exp), hz=hz, tabs=out, call_pct=share, put_pct=100 - share)


def rsi(closes, n=14):
    if len(closes) <= n:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g, l = g / n, l / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else round(100 - 100 / (1 + g / l), 1)


def adx(h, l, c, n=14):
    if len(c) <= 2 * n:
        return None
    tr, pdm, mdm = [], [], []
    for i in range(1, len(c)):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    a, p, m = sum(tr[:n]), sum(pdm[:n]), sum(mdm[:n])
    dx = []
    for i in range(n, len(tr) + 1):
        if i > n:
            a = a - a / n + tr[i - 1]
            p = p - p / n + pdm[i - 1]
            m = m - m / n + mdm[i - 1]
        pi, mi = (100 * p / a, 100 * m / a) if a else (0, 0)
        dx.append(100 * abs(pi - mi) / (pi + mi) if pi + mi else 0.0)
    if len(dx) < n:
        return None
    v = sum(dx[:n]) / n
    for x in dx[n:]:
        v = (v * (n - 1) + x) / n
    return round(v, 1)


def ema(vals, n):
    k, e = 2 / (n + 1), None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
    return e


def chips(frames):
    """frames = {'M1':closes,...} → اتجاه لكل إطار: CALL قوي / CALL / محايد / PUT / PUT قوي."""
    res = {}
    for name, cl in frames.items():
        if len(cl) < 55:
            res[name] = None
            continue
        e20, e50, p = ema(cl, 20), ema(cl, 50), cl[-1]
        if p > e20 > e50:
            res[name] = ["CALL", "قوي"]
        elif p < e20 < e50:
            res[name] = ["PUT", "قوي"]
        elif p > e50:
            res[name] = ["CALL", ""]
        elif p < e50:
            res[name] = ["PUT", ""]
        else:
            res[name] = ["محايد", ""]
    return res
