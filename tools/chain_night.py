"""يطبع yes إذا لازم نشغل بوت الليل الحين (داخل وقته أو يبدأ خلال 30 دقيقة)."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bots"))
import night_bot as n   # noqa: E402

now = datetime.now(n.s.NY)
print("yes" if n.in_window(now) or n.in_window(now + timedelta(minutes=30)) else "no")
