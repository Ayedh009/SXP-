# -*- coding: utf-8 -*-
"""صورة شارت بقنوات 1 و3 و5 دقايق، ترسل عند طلب "قناة"."""
import io

import requests

import channel

WORDS = {"قناة", "القناة", "قنوات", "رسم", "/channel"}


BIG_WORDS = {"قناة كبير", "قناة كبيرة", "القناة الكبيرة", "رسم كبير", "/bigchannel"}


def _clean(text):
    return " ".join((text or "").strip().strip(".!?؟،").split("@")[0].split())


def is_command(text):
    return _clean(text) in WORDS | BIG_WORDS


def draw(r):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(len(r), 1, figsize=(8, 4 * len(r)), squeeze=False)
    for ax, (minutes, w) in zip(axes[:, 0], sorted(r.items())):
        cs, n = w.cs, len(w.cs)
        for i, c in enumerate(cs):
            color = "#0a8f55" if c.c >= c.o else "#c62828"
            ax.vlines(i, c.l, c.h, color=color, lw=0.8)
            ax.vlines(i, min(c.o, c.c), max(c.o, c.c), color=color, lw=2.6)
        if w.base:
            for ln, color in ((w.base, "#e6a100"), (w.other, "#777777")):
                ax.plot([ln[0], n + 4], [channel.at(ln, ln[0]), channel.at(ln, n + 4)],
                        color=color, lw=1.4)
        f = channel.flag(w)
        if f:
            ax.plot([f.line[0], n - 1], [channel.at(f.line, f.line[0]), channel.at(f.line, n - 1)],
                    color="#1565c0", lw=1.4, ls="--")
        lows, highs = min(c.l for c in cs), max(c.h for c in cs)
        pad = (highs - lows) * 0.08
        ax.set_ylim(lows - pad, highs + pad)
        name = {1: "UP", -1: "DOWN", 0: "-"}[w.dir] + (" (broken)" if w.broken else "")
        ax.set_title(f"SPX {channel.BIG.get(minutes, f'{minutes}m')}  {name}  {cs[-1].c:,.1f}")
        ticks = list(range(0, n, max(n // 6, 1)))
        ax.set_xticks(ticks, [f"{cs[i].t:{'%m-%d' if minutes >= 60 else '%H:%M'}}" for i in ticks])
        ax.grid(alpha=0.2)
        ax.yaxis.tick_right()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    plt.close(fig)
    return buf.getvalue()


def send(ns, token, chat, text="", api=None):
    """يرسل الصورة ومعها وصف القنوات. يرجع False إذا ما قدر."""
    large = _clean(text) in BIG_WORDS
    r = channel.big(api, ns) if large else channel.read(ns)
    if not r:
        return False
    res = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                        data={"chat_id": chat, "caption": "\n".join(x for x in (channel.line(r), channel.scenario(r, 60 if large else 3),
                                                                      "الوقت بتوقيت نيويورك") if x)},
                        files={"photo": ("chart.png", draw(r), "image/png")}, timeout=40)
    return res.ok
