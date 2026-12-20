#!/usr/bin/env python3
"""يصدّر بيانات اصطناعية إلى مجلد (لاختبار الواجهة): python tools/export_selftest.py /tmp/dash_test"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ("tests", "tools", "bots"):
    sys.path.insert(0, os.path.join(ROOT, d))
os.environ.setdefault("WAVES_HTF", "off")
import export_dashboard as X          # noqa: E402
import test_dashboard_export as T     # noqa: E402

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/dash_test"
    now = T.datetime(2026, 12, 19, 14, tzinfo=T.NY)
    meta, _ = X.export(T.FakeApi(now), out=out, now=now)
    print("selftest export", meta["counts"])
