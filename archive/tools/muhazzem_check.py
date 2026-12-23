"""تجربة المحزم بدون تلقرام: سؤال نصي وسؤال مع صورة، والرد ينحفظ في stats."""
import os
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import night_bot as n    # noqa: E402
import muhazzem as m     # noqa: E402

m.FILE = os.path.join(tempfile.mkdtemp(), "m.json")


def png():
    row = b"\x00" + b"\xff\x00\x00" * 64
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * 64)) + chunk(b"IEND", b""))


m.download = lambda file_id: ("image/png", png())
out = []
send = lambda text, chat=None, reply_to=None: out.append(text)
ns = n.snapshot()
m.reply({"chat": {"id": 1}, "text": "المحزم شريت كول والاتجاه هابط، أتوقع نطلع"}, n.api, ns, {}, send)
m.reply({"chat": {"id": 1}, "caption": "المحزم وش تشوف بالصورة؟", "photo": [{"file_id": "x"}]}, n.api, ns, {}, send)
with open("stats/muhazzem_check.md", "w", encoding="utf-8") as fh:
    fh.write("# تجربة المحزم\n\n" + "\n\n---\n\n".join(out) + "\n")
