"""زر «افتح اللوحة» داخل تلقرام (Mini App) وزر القائمة."""
import json
import os

import requests

URL = os.getenv("MINIAPP_URL", "https://ayedh009.github.io/SXP-/home.html")
# رابط التطبيق من BotFather، يفتح اللوحة داخل تلقرام حتى في القروب
GROUP_URL = os.getenv("MINIAPP_GROUP_URL", "https://t.me/Aedhtradingbot/Spx")
LABEL = "📱 افتح اللوحة"
COMMANDS = ("اللوحة", "اللوحه", "لوحة", "لوحه")


def is_command(text):
    """كلمة «اللوحة» ترسل الزر في الخاص أو القروب."""
    return (text or "").strip() in COMMANDS


def markup(chat):
    """الخاص زر web_app. القروب ما يقبل هذا النوع فيفتح رابط التطبيق."""
    button = {"text": LABEL}
    if str(chat).startswith("-"):
        button["url"] = GROUP_URL
    else:
        button["web_app"] = {"url": URL}
    return json.dumps({"inline_keyboard": [[button]]}, ensure_ascii=False)


def set_menu_button(token):
    """يضبط زر القائمة جنب خانة الكتابة في الخاص، بدل ضبطه من BotFather."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/setChatMenuButton", timeout=15, data={
            "menu_button": json.dumps({"type": "web_app", "text": "اللوحة", "web_app": {"url": URL}},
                                      ensure_ascii=False)})
        if not r.ok:
            print("menu button:", r.text[:200])
    except Exception as e:
        print("menu button:", type(e).__name__)
