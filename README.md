# أنظمة التداول (SXP)

بوتات تلقرام للأسهم والمؤشرات تشتغل على GitHub Actions.

> ⚠️ اختبارات الإشارات على البيانات السابقة ما أظهرت ربح. لا تعتمد عليها بفلوس حقيقية. التفاصيل في [`stats/what_failed.md`](stats/what_failed.md).

## البوتات

| النظام | الملف | ملف التشغيل (Actions) |
|---|---|---|
| بوت SPX | `bots/spx_bot.py` | `spx-bot.yml` |
| 🟣 مختبر الاستراتيجيات | `bots/ai_follow.py` (يستخدم `ai_bot.py`) | `ai-bot.yml` |
| 🟠 Gemini للشارت | `bots/gemini_chart.py` | `gemini-chart.yml` |
| 🟤 تجربة البتكوين | `bots/btc_test.py` | `btc-test.yml` |
| أخبار السوق الأمريكي | `bots/news_bot.py` | `news.yml` |

`bots/ai_levels.py` محرك مستويات للمحلل، وما يشغله أي ملف تشغيل حالياً.

## الاختبارات (`backtests/`)

| الملف | وش يختبر | النتيجة |
|---|---|---|
| `system_backtest.py` | نطاق VIX + مناطق محورية + تأكيد الشمعة | `stats/system_backtest.md` |
| `flyer_backtest.py` | إشارات ✈ من مؤشر 5M Suite | `stats/flyer_backtest.md` |
| `spx_backtest.py` | سحب السيولة، اختراق أول 5 دقايق، الارتداد مع الاتجاه | ترسل على تلقرام |
| `public_strategies.py` | الزخم اللحظي، وشراء الإغلاق وبيع الافتتاح | `stats/public_strategies.md` |

## المجلدات

- `bots/` البوتات
- `backtests/` الاختبارات
- `tools/` أدوات مساعدة (`get_chat_id.py`)
- `stats/` سجلات الصفقات ونتائج الاختبارات
- `state/` ملفات يحفظها البوت لنفسه، لا تعدلها
- `.github/workflows/` مواعيد التشغيل. لا تغير أسماءها لأن المؤقت الخارجي يعتمد عليها

## التشغيل

كل الأوامر من جذر المستودع، مثل `python bots/spx_bot.py`. المفاتيح محفوظة في Secrets.

## سيناريو عند الطلب (بوت SPX)

أرسل في الخاص أو القروب كلمة لحالها: `كول` أو `بوت` أو `تحليل`. يشتغل وقت تشغيل البوت (أيام التداول تقريباً 8:55 ص إلى 4:35 م نيويورك).
