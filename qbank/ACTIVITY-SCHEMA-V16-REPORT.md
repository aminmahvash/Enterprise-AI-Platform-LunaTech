# گزارش activity-schema-v16-20261118 — ۲۷ آبان، ۱۷:۴۹ تهران
مأموریت کامل نشد: v16 ساخته و آزموده شد؛ A1 و A2 درست بودند، اما A3/A4 و R04 کامل نشدند. برای حفظ رفتار قبلی، از API رسمی به v15 برگشتم؛ v16 حذف نشده است. R نهایی روی v15 برابر Reader شد: ۱۵ از ۱۵.
شروع: HEAD=c4aa42d، git تمیز، PID=19608، build=88b2d945c9673add، active=v15؛ پایان HEAD=950c11f و git تمیز.
۱الف) ریشهٔ نام scope: fallback شناسه در [ui_info.py:121](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/api/ui_info.py:121) و وضعیت مستقل ابزار قدیمی در [semantic_catalog.py:248](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/semantic_catalog.py:248)؛ نمایش اکنون از نسخهٔ اسکیما می‌آید؛ شناسه فقط در جزئیات فنی است.
۱ب) قبلاً ساخت بدون AI پیشنهاد را خالی می‌کرد؛ اکنون [schema_manager.py:282](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:282) پیشنهاد قبلی را نگه می‌دارد و [SchemaBuilderPanel.jsx:76](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:76) با «ویرایش پیشنهاد مدل / نسخهٔ جدید» فقط پیش‌نویس می‌سازد.
۱پ) قبلاً عنوان/مترادف به فهم می‌رسید، متن آزاد وجود نداشت و راهنما به تولید SQL نمی‌رسید؛ اکنون [understood_engine.py:175](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:175) و [همان فایل:707](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:707) هر دو را تغذیه می‌کنند؛ سقف هر متن ۳۰۰۰ و مجموع ۱۲۰۰۰ نویسه، با ثبت اندازه/برش/اثر انگشت.
اثبات رسیدن متن: trace=12c7ee0fb46e، Activity=653 و Incident=377 نویسه در هر دو مرحله، بدون برش؛ [چهار رویداد trace](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-GUIDANCE-TRACE.json).
۱ت) ستون ردشدهٔ A4 قبلی دقیقاً SystemUser.OwnerIdName بود: [turns.jsonl:1224](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1224)، request=e4f2e8ed-ef2b-4183-af6c-c9ed9f0455f2؛ هیچ SQL اجرا نشد.
۱ث) تلاش بعدی کش نبود: [turns.jsonl:1225](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1225)، request=e9f4fd9a-240b-47ef-bf01-93b27fb02711؛ دو فراخوانی تازه و SQL تازه داشت، ولی مدل دوباره Incident/group=owner را انتخاب کرد.
۱ج) TOP 1 از limit=1 طرح مدل و راهنمای قدیمی «فیلد مسئول» می‌آمد؛ اکنون [understanding.py:168](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understanding.py:168) رتبه‌بندی شخص را پیش‌فرض پنج‌ردیفی می‌خواهد؛ دریافت فیلد تماس نفر اول همچنان تک‌ردیفی است.
متن اصلی پیشنهاد Incident در v15: «خالی»؛ این جدول در overlays نسخهٔ v15 ورودی نداشت. CreatedByName در ۱۵ ستون مصوب چت Incident نیست؛ Reader مستقیم آن را می‌خواند، ولی این مأموریت اجازهٔ تغییر دامنه نداشت.
| بند | وضعیت / کامیت |
|---|---|
| الف، عنوان/وضعیت/ویرایش پیش‌نویس | انجام‌شده: 33bb3f0 و تکمیل UI در 950c11f |
| ب، متن در هر دو prompt و trace | انجام‌شده: da02767 |
| پ، برچسب کدها | جزئی: 4ce8a5e؛ کد بی‌برچسب «نامشخص» و مرجع بی‌نام «سایر» می‌شود |
| ت، تاریخ‌های datetime | انجام‌شده: b7b5b11؛ ActualEnd در A1 شمسی/تهران بود |
| ث، پنج ردیف و کاربران سیستمی | انجام‌شده در A2 نسخهٔ آزمایشی: 364e833؛ نام‌ها در metadata نسخه ذخیره شدند |
| ج، مقیدکردن منبع/ستون | اصلاح عمومی 9678e5e؛ A4 هنوز ناتمام است |
| فعال‌سازی اتمیک دو پیش‌نویس | انجام‌شده: 2faa118؛ خطای یکی هیچ نسخه‌ای را عوض نمی‌کند |
آزمون‌ها: ۴۱ آزمون بک‌اند، شامل ۳۳ آزمون قبلی، موفق؛ build و یک آزمون Edge با fixture موفق. test_text2sql_wire طبق دستور اجرا نشد؛ آخرین وضعیت ثبت‌شده در [گزارش قبلی:33](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PHASE1-FIX-REPORT.md:33) خطا روی شاخه و پایه بود؛ این وضعیت اجرای تازه نیست.
فقط یک ری‌استارت با اسکریپت مصوب انجام شد؛ بلافاصله active=v15 و هر ۲۱ هش قبلی برابر بود: trace=72a5a49db558. ساخت پیش‌نویس Activity=6c9a2a989a27 و Incident=f738a0555ec3، هر دو ۲۰۰.
POST /api/schema/activate-batch فقط همین دو پیش‌نویس را در v16 ادغام کرد: trace=82b644f00342؛ همان ۱۰ منبع ماند. هیچ 409 یا درخواست هویت/تأیید اضافی رخ نداد؛ احراز مالک و گاردها اجرا شدند.
audit دقیق در [schema_v16.json:85832](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/data/schema_v16.json:85832): «فعال‌سازی توسط ایجنت به دستور صریح امین، ۱۴۰۵/۰۸/۲۷»؛ [مقادیر فرم‌های ارسالی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-FORMS.json).
| سؤال در v16 / ساعت تهران | جواب | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| A1 امروز / ۱۷:۲۰ | ۳۴ ردیف؛ بدون کد خام و ISO/UTC | ۳۴؛ به تفکیک نوع ۳۰/۳/۱ | d2f5e6c0a3ca | بله |
| A2 فعالیت ماه / ۱۷:۲۱ | ۸۰۹/۲۹۷/۴۹/۴۶/۱۳؛ پنج نفر، CreatedByName | ۸۰۹/۲۹۷/۴۹/۴۶/۱۳ | 12c7ee0fb46e | بله |
| A3 ثبت تیکت ماه / ۱۷:۲۱ | بدون عدد؛ understanding_invalid | ۵۰/۱۸/۵ | 096ebeee09d2 | خیر |
| A4 جواب‌داده / ۱۷:۲۱ | unsupported_concept؛ بدون SQL | ۴۶/۱۲/۴/۱ | cc5ea2f95d9d | خیر |
| تکرار تازهٔ A4 / ۱۷:۲۲ | همان رد؛ بدون SQL | ۴۶/۱۲/۴/۱ | 7d8605a080cd | خیر |
مرجع Aها قبل از هر درخواست با Reader و COUNT(کلید) خوانده شد؛ فاصله تا دریافت جدول کمتر از ۴۱ ثانیه بود. توضیح A1 و A2 از گارد عدد گذشت: e0d14cde4c27 و c8c4f3839a8e؛ حذف اعلان‌ها گفته شد، A2 کاربر سیستمی/انسانی را تفکیک کرد.
R روی v16: ۱۴ پاسخ برابر؛ R04 در e6f32a135a3d با join_scope سپس SQL_VALIDATION_REJECTED رد شد؛ طرح مدل related_sources=[account] داشت، نه حذف ستون‌ها یا قواعد v0. رخدادهای 503 نهایی 8dce4d0817f9 و d30110c22da9 با مکث ۶۰ ثانیه دوباره آزموده شدند.
به‌علت این پسرفت، POST /api/schema/rollback با version=15 اجرا شد: trace=6b58f939dcb0، ۲۰۰؛ همان PID و ۱۰ منبع، v16 در تاریخچه محفوظ. ری‌استارت دوم انجام نشد.
| R نهایی روی v15 / مرجع تازه بعد از هر پاسخ | نتیجه / عدد Reader | traceها به ترتیب |
|---|---|---|
| R01–R06، ۱۷:۳۶–۱۷:۳۸ | ۶ برابر؛ باز ۱۸، فهرست ۱۸، سومی، رتبه ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶، فرصت ۳۵، تلفن | 51425bb4bcc5، 3554aac4c123، 805f9d9bd830، 331990e5c454، 2d3b976bd86c، 3a00228b40e5 |
| R07–R11، ۱۷:۳۹–۱۷:۴۲ | ۵ برابر؛ فعال ۱۸، سمت، ایمیل نفر اول، مخاطب ملک مقوا ۸، مخاطب ماه ۱۰ | 5a2b92cf195d، 1d824a7c8f37، 57c6f6760443، d7e042762cc8، eba57b431426 |
| R12–R15، ۱۷:۴۲–۱۷:۴۴ | ۴ برابر؛ فهرست باز ۱۸، چهارمی، فرصت ۳۵، مشتری‌ها ۵۰ | 3e641001535f، 4bb2c1d7b7b7، aa6cf271e2ee، 88241447a85f |
وضعیت نهایی: PID=18860، build بک‌اند=8897427b297a2253، ready=true، loaded_code_verified=true، active=v15؛ trace وضعیت=c04306f8cd9c. هشت کامیت کد باقی‌اند؛ فقط نسخهٔ آزمایشی اسکیما از حالت فعال برگشت.
UI تکمیلی با سازندهٔ موجود frontend_build، بدون ری‌استارت، در dist-owner-pilot منتشر شد؛ asset=/assets/index-dZ-tXI_s.js و source_hash=1a57dd2ea88800ac16e54421fe6a234834b82266fc2de78fe58f999db7832056؛ تأیید مرورگر زندهٔ امین همچنان لازم است.
SHA256 قبل و بعد: همهٔ فایل‌های قبلی برابرند؛ فقط schema_v16.json تازه از API ساخته شد. فهرست کامل: [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-HASHES-BEFORE.json)، [بعد ری‌استارت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-HASHES-AFTER-RESTART.json)، [هنگام v16](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-HASHES-AFTER-V16.json)، [نهایی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V16-HASHES-AFTER.json).
| فایل مالک؛ قبل=بعد | SHA256 |
|---|---|
| scope-baseline.json | 3af8c217ccee27b57c1ffd1399b60a779e9a9e284c3f906bb8be5fb9785b9beb |
| owner.bin | e456bd1f66bd3d4489396540b0b694172e81040e4a943844dd23d2698f25986f |
| scope-approval.bin | 265ce68d1c37f7a96f260067d9498b08c2ce56f2599c1aa23e0573f84d9f977c |
| semantic-catalog.json | 7fb75b08ad52daa513fe252e4f503e62e12dc654a76c3f8638eb697e12d844a6 |
ناتمام: دسترسی ستونیِ مصوب چت به Incident.CreatedByName؛ قالب فهم A3؛ تشخیص معنایی A4 با وجود رسیدن راهنما؛ JOIN اضافی R04 در v16؛ ترجمهٔ کامل StatusCodeهای وابسته به نوع فعالیت. StatusCode=5 فعلاً «نامشخص» است؛ metadata نام موجودیت خوانا نبود و مرجع ناشناخته «سایر» شد.
برگشت کد، در صورت تصمیم امین: `git -C 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree' revert --no-edit 950c11f 2faa118 9678e5e 364e833 b7b5b11 4ce8a5e da02767 33bb3f0`؛ سپس `& 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1' -Action restart`.
برگشت اسکیما: «مدیریت اسکیما ← تاریخچه ← v15 ← بازگشت به این نسخه»، معادل POST /api/schema/rollback با {"version":15} در نشست مالک؛ این برگشت اکنون انجام شده است. v16 تا رفع ناتمام‌ها دوباره فعال نشود.
«new_CaseTimers و new_asterisklog برای افزودن توسط امین آماده‌اند»؛ اکنون با نام واقعی خود و وضعیت «قابل افزودن» دیده می‌شوند، فعال نشده‌اند و دامنهٔ سه منبع مصوب تغییر نکرده است.
