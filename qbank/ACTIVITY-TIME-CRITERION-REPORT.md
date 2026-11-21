# گزارش معیار زمان فعالیت — ۲۸ آبان ۱۴۰۵
نسخهٔ v18 از مسیر رسمی فعال و طبق شرط عددی کارت حفظ شد؛ این دور آزمون سریع API است و پذیرش نهایی نیست. کد تغییر نکرد؛ ری‌استارت انجام نشد.
پیش‌بررسی: git status --short خالی (تمیز)؛ HEAD=4c8a7aa793c10f208cf5e369f235bf4463b16acc؛ PID=11796؛ build=fe6d5f516f12d2f5؛ active=v15؛ trace=c4cc83869bf4.
ساخت پیش‌نویس فقط ActivityPointer: HTTP200، c273e2f7b583؛ فعال‌سازی بلافاصله: HTTP200، d6f874ddd169؛ نسخهٔ تازه v18، ده منبع. شماره‌های v16 و v17 از قبل در تاریخچه بودند.
متن مصوب دقیقاً با ۱۱۵۵ نویسه ذخیره شد؛ StateCode حذف نشد. سقف ۳۰۰۰ نویسه: [schema_manager.py:39](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:39). [مدرک فعال‌سازی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-TIME-ACTIVATION.json).
عنوان، همهٔ ستون‌ها، عنوان ستون‌ها و ستون‌های پیش‌فرض با v15 برابرند. Incident بدون overlay و guard آن برابر v15 است؛ تمام overlayهای دیگر هم برابرند. مجوز یا دامنه تغییر نکرد.
بررسی ابزار پس از HTTP200 به‌علت مقایسهٔ دقیق شیء متوقف شد؛ بررسی مستقل روشن کرد اعتبارسنج سه فیلد قدیمیِ غایب value_labels={}، system_users=[] و person_columns=[] را با پیش‌فرض خالی اضافه کرده است؛ متن راهنما و تنظیمات موجود عوض نشده‌اند. مسیر اعتبارسنج: [schema_manager.py:87](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:87).

| سؤال / ساعت تهران | جواب | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| A1 / ۰۹:۵۳ | 7 ردیف | 7 | 35dcd99ae6fe | بله، از نظر شرط کارت |
| A2 / ۰۹:۵۳ | [816, 301, 49, 46, 13] | [816, 301, 49, 46, 13] | 9f4823442cc3 | بله، از نظر شرط کارت |
| A4 / ۰۹:۵۳ | پیام عمومی فاز بعد؛ بدون جدول و SQL | موضوعیت ندارد؛ انتظار پیام بدون SQL | 82a9ca363ec9 | بله، از نظر شرط کارت |
| R04 / ۰۹:۵۴ | [517, 165, 146, 135, 116] | [517, 165, 146, 135, 116] | af9a295af515 | بله، از نظر شرط کارت |

A1 و A2 هرکدام در توضیح یک‌بار «بر اساس زمان ثبت در CRM» گفتند؛ trace توضیح‌ها a0efa72e7bee و fc938ecf304a. R04 زمانی نبود و عبارت را نداشت. A4 با وجود عبارت «این ماه»، پاسخ پشتیبانی‌نشده داد و عبارت معیار زمان را نداشت؛ بدون عدد، نام یا SQL به unsupported_concept رفت.
کمبود نمایش: جدول A2 برچسب «(کاربر سیستمی)» نداشت؛ راهنمای متنی به‌تنهایی فیلدهای جداگانهٔ system_users/person_columns را پر نمی‌کند. این دو فیلد مثل پیش‌فرض v15 خالی ماندند؛ ادعای تکمیل برچسب‌گذاری ندارم.
مراجع با Reader و COUNT(ActivityId)/COUNT(IncidentId)، حدود ۶٫۲ تا ۶٫۴ ثانیه پس از پاسخ اجرا شدند؛ هر سؤال گفتگوی تازه داشت. امروز از 2026-11-18T20:30:00 و ماه از 2026-10-22T20:30:00 UTC تا زمان مرجع بود؛ اعلان‌های 10119/10121 حذف شدند.
شاهد SQL: [turns.jsonl:1307](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1307) و [ردیف بعدی A2](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1308)؛ WHERE فقط روی CreatedOn برای زمان بود، A2 بر اساس CreatedByName گروه کرد. ActualEnd فقط در فهرست A1 نمایش داده شد و معیار فیلتر نبود.
[نتایج و بررسی عبارت زمان](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-TIME-TESTS.json). خطای نهایی 503/429 در این چهار آزمون ثبت نشد؛ مدل/کلید تعویض نشد.
راهنمای کلیکی: [PANEL-CLICK-GUIDE.md](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE.md)، با نام دقیق دکمه‌ها، شاهد خط فرانت، reason_codeها و [SSMS آماده](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE-SSMS.sql). راهنمای مرورگر از کد استخراج شد؛ تست مرورگر انجام نشد.
new_CaseTimers اضافه یا فعال نشد. فقط SELECT روی ۲۰ نمونه برای واحد زمان: ۱۹ فاصلهٔ مثبت، ۱۰ تطبیق دقیقه، ۱۵ تطبیق durationseconds/60؛ نتیجه یکنواخت نبود. نسخهٔ شمارش آماده شد؛ مجموع زمان پیشنهاد نشده است. [شاهد عددی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/CASETIMERS-TIME-UNIT-EVIDENCE.json).
SHA256 [قبل، ۲۳ فایل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-TIME-HASHES-BEFORE.json) و [بعد، ۲۴ فایل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-TIME-HASHES-AFTER.json): فقط schema_active.json از ۱۵ به ۱۸ تغییر کرد و schema_v18.json از API اضافه شد؛ ۲۲ فایل دیگر، شامل چهار فایل مالک، دقیقاً برابرند.
برگشت فقط از مسیر رسمی: مدیریت اسکیما ← نسخه‌ها ← تاریخچه ← v15 ← «بازگشت به این نسخه»؛ نشان فعال و ده منبع را کنترل و R04 را با Reader بسنجید. برگشت کد لازم نیست؛ کدی در این کارت تغییر نکرد.
نهایی: PID=11796؛ build=fe6d5f516f12d2f5؛ active=v18؛ ده منبع؛ سرور روشن؛ trace وضعیت=07d4416fbf54.
