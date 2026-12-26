"""يرسل لقروب ترندفيو الجديد رقمه (لإعداد الوسيط). ما يطبع الرقم لأن السجل عام."""
import os
import requests

api = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}"
known = {c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",")}
res = requests.get(f"{api}/getUpdates", timeout=30).json()
print("ok", res.get("ok"), "updates", len(res.get("result", [])))
groups = {}
for u in res.get("result", []):
    for key in ("message", "my_chat_member"):
        chat = (u.get(key) or {}).get("chat") or {}
        cid = str(chat.get("id", ""))
        if chat.get("type") in ("group", "supergroup") and cid not in known:
            groups.pop(cid, None)          # الأحدث في الآخر
            groups[cid] = chat.get("title", "")
        moved = (u.get(key) or {}).get("migrate_to_chat_id")
        if moved:
            groups.pop(cid, None)
named = [c for c, t in groups.items() if "ترند" in t or "trading" in t.lower() or "tv" in t.lower()]
print("groups", len(groups), "named", len(named))
pick = (named or list(groups))[-1:]
for cid in pick:
    r = requests.post(f"{api}/sendMessage", timeout=20,
                      data={"chat_id": cid, "text": f"✅ قروب ترندفيو جاهز.\nرقم القروب (احفظه للخطوة الجاية):\n{cid}"})
    print("sent", r.ok)
