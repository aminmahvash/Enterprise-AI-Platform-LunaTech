# گزارش activity-v17b-20261118 — ۲۷ آبان، ساعت ۲۱:۰۰ تهران
شرط فعال ماندن v17 قبول نشد: A1 و جدول A2 برابر Reader و R روی v17 برابر ۱۵/۱۵ بود؛ A4 پیام فاز بعد نداد و SQL نامرتبط اجرا کرد. طبق کارت، rollback رسمی به v15 انجام شد؛ v17 در تاریخچه مانده است.
کنترل اضافهٔ R04 پس از rollback نیز رد شد؛ بنابراین برای وضعیت نهایی v15 ادعای R تازهٔ ۱۵/۱۵ ندارم. کدهای دو بند باقی‌اند و انتخاب منبع مرتبط توسط مدل هنوز ناپایدار است.
پیش‌بررسی: git تمیز، HEAD=950c11f، PID=18860، build=8897427b297a2253، active=v15 و ده منبع؛ trace=be200ea28110؛ SHA256 تعداد ۲۲ فایل ثبت شد.
| بند | کامیت / نتیجه |
|---|---|
| ۱، جداسازی overlay از روابط مدل | 8342bb9؛ اصلاح ساختاری و آزمون واحد انجام شد؛ پایایی انتخاب مدل کامل نشده است |
| ۲، پیام عمومی پشتیبانی‌نشده | 5be7b54؛ پیام بدون عدد و مستقل از متن سؤال است؛ A4 به این مسیر وارد نشد |
بند ۱: [schema_projection.py:100](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_projection.py:100) ماتریس پایه و JOINهای مستقلِ از قبل بازبینی‌شده را حفظ می‌کند؛ متادیتای overlay مجوز JOIN نمی‌سازد. [understood_engine.py:301](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:301) دیگر panel_columns را مبنای روابط مدل نمی‌گیرد.
راهنمای SQL در [understood_engine.py:716](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:716) فقط برای منبع انتخاب‌شده و relatedهای لازم فرستاده می‌شود. درک سؤال همچنان نامزدهای فعال را می‌بیند؛ گارد SQL ضعیف نشد.
بند ۲: متن قدیمی understanding_invalid فنی بود و unsupported_concept نبود جدول را اعلام می‌کرد؛ اکنون [service.py:53](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/service.py:53) و مسیر عمومی _reply پیام خواسته‌شده را برای هر دو وضعیت می‌دهند؛ هیچ شرطی روی عبارت سؤال اضافه نشد.
آزمون‌ها: ۴۴ موفق، شامل همان ۴۱ آزمون قبلی؛ [test_overlay_join_scope.py](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/test_overlay_join_scope.py) برابری edges/related_sources با و بدون overlay، محدودبودن راهنمای SQL و پیام عمومی بدون عدد را بررسی می‌کند. این آزمونِ provider ساختگی، تضمین یکسان‌بودن تصمیم Gemini نیست.
تنها ری‌استارت با اسکریپت مصوب انجام شد: PID=1904، build=5c43eb31667d9f4a، active=v15؛ هر ۲۲ هش برابر بود، trace=765d755a4347. شش پرچم مصوب حفظ شدند؛ پس از فعال‌سازی هیچ ری‌استارتی انجام نشد.
یک پیش‌نویس فقط برای ActivityPointer ساخته شد: ccb4966508ce، ۲۰۰؛ عنوان، ستون‌ها و تنظیمات از v16 حفظ و خط تعریف جواب‌داده حذف شد. سؤال نمونهٔ آن نیز با شمارش عمومی فعالیت جایگزین شد.
فعال‌سازی رسمی activate-batch با یک عضو: c40b2509c34e، ۲۰۰، v17 و ده منبع؛ نبود overlay روی Incident و برابری تنظیمات Incident و overlayهای دیگر با v15 بررسی شد. هیچ کاری روی new_CaseTimers یا new_asterisklog انجام نشد.
audit در [schema_v17.json:85288](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/data/schema_v17.json:85288): «فعال‌سازی توسط ایجنت به دستور صریح امین، ۱۴۰۵/۰۸/۲۷».
| سؤال روی v17 / ساعت تهران | جواب | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| A1 امروز / ۲۰:۳۲ | ۳۴ ردیف، بدون کد خام و ISO/UTC | ۳۴؛ به تفکیک نوع ۳۰/۳/۱ | 79385c32041e | بله |
| A2 فعالیت ماه / ۲۰:۳۷ | ۸۰۹/۲۹۷/۴۹/۴۶/۱۳؛ پنج نفر بر اساس CreatedByName، با برچسب سیستم | ۸۰۹/۲۹۷/۴۹/۴۶/۱۳ | 5700cf712d6a | جدول بله؛ توضیح رد شد |
| A4 جواب‌داده / ۲۰:۳۷ | پنج ردیف از Incident بر اساس مالک؛ پیام فاز بعد نیامد | عدد لازم نیست؛ انتظار، پیام بدون SQL بود | 6a25ee091ffd | خیر |
مرجع A1/A2 با COUNT(ActivityId)، حذف پیش‌فرض اعلان‌ها و مرز UTC امروز 2026-11-17T20:30 و ماه 2026-10-22T20:30 خوانده شد؛ فاصلهٔ دریافت جدول تا پایان مرجع ۶٫۶ و ۶٫۵ ثانیه بود. هر سؤال گفتگوی تازه داشت.
توضیح A1 پذیرفته شد: fa883f447d14؛ توضیح A2 از گارد عدد رد شد و نمایش داده نشد: d9bfbd4e0cd5؛ جدول و SQL باقی ماندند. تلاش A2 با 503 در e8a660af645a پس از ۶۰ ثانیه تکرار شد؛ مدل/کلید عوض نشد.
یک اجرای ابتدایی A2 به خطای نوع تاریخ در ابزار آزمون رسید و مقایسه‌اش کامل نشد؛ نتیجهٔ جدول بالا از تکرارِ اصلاح‌شده است. خطای ابزار، نتیجهٔ محصول شمرده نشد.
علت شکست A4 در [turns.jsonl:1267](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1267): مدل kind=data، source=incident، group=owner و related به SystemUser برگرداند؛ مسیر unsupported اجرا نشد. راهنمای عمومی برای منع این برداشت کافی نبود؛ پاسخ دستی یا تشخیص رشته‌ای جایگزین نشد.
| R روی v17 / مرجع تازه برای هر پاسخ | نتیجه / عدد Reader | traceها به ترتیب |
|---|---|---|
| R01–R06، ۲۰:۳۸–۲۰:۴۰ | ۶ برابر؛ باز ۱۸، فهرست ۱۸، سومی، رتبه ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶، فرصت ۳۵، تلفن | 10dab0150896، b72185c6cd5a، 11f9b3fa30c7، 966ca027b40c، 2145bd75468d، 68504bb1e384 |
| R07–R11، ۲۰:۴۱–۲۰:۴۳ | ۵ برابر؛ فعال ۱۸، سمت، ایمیل نفر اول، مخاطب ملک مقوا ۸، مخاطب ماه ۱۰ | e3f0f4319c83، 5c194ae13cfb، 97f811bf6d43، 074ad45afd1e، dff8224ffba2 |
| R12–R15، ۲۰:۴۳–۲۰:۴۴ | ۴ برابر؛ فهرست باز ۱۸، چهارمی، فرصت ۳۵، فهرست مشتری ۵۰ | 51025ccb9ca3، bbe08040bc90، db509c53810c، f036b0650a06 |
R04 نسخهٔ آزمایشی related_count=0 داشت و درست اجرا شد: [turns.jsonl:1271](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1271). این نتیجه، شکست مستقل A4 را جبران نمی‌کند.
به‌علت A4، rollback رسمی version=15 انجام شد: 64afb96798df، ۲۰۰؛ v17 حفظ شد. کنترل اضافهٔ R04 روی v15 در b2bcc6a2f068 با reference_scope_unavailable و related_count=1 رد شد؛ [turns.jsonl:1283](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1283). SQL آن اجرا نشد؛ نتیجه را پنهان یا با تکرار عملکردی جایگزین نکردم.
بند ۵، فقط بررسی: هستهٔ ابزار در [run_owner_pilot.py:95](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/run_owner_pilot.py:95) گزینهٔ --column دارد. برای منبع موجود باید --add dbo.Incident و همهٔ ستون‌های قبلی همراه ستون تازه فرستاده شوند؛ [owner_scope_reapproval.py:175](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_scope_reapproval.py:175) انتخاب ستون‌ها را جایگزین می‌کند، نه اینکه فقط ضمیمه کند.
wrapper فعلی پارامتر ستون ندارد و سه منبع ثابت را می‌افزاید. [دستور دقیقِ فقط برای اجرای دستی امین](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17B-OWNER-COLUMN-COMMAND.md) همان محیط و کنترل‌های رسمی را حفظ و ستون‌های جاری را پویا نگه می‌دارد؛ فقط نحو بررسی شد، خطای parse صفر؛ reapprove-scope اجرا نشد.
SHA256: [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17B-HASHES-BEFORE.json)، [بعد ری‌استارت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17B-HASHES-AFTER-RESTART.json)، [هنگام v17](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17B-HASHES-ACTIVE-V17.json)، [نهایی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17B-HASHES-AFTER.json). هر ۲۲ فایل ابتدایی پس از rollback برابرند؛ شامل هر چهار فایل مالک؛ تنها schema_v17.json تازه از API ساخته شد، SHA=507065de5e20282a04749df3f1fffeaf7912057e35d472f95537803bf38608f4.
وضعیت نهایی: HEAD=5be7b5425db381bee2cf7373cd6c5f07db9469f0 و git تمیز؛ PID=1904، build=5c43eb31667d9f4a، active=v15، ده منبع، سرور روشن؛ trace وضعیت=122693f4e587. ناتمام: تشخیص معنایی A4 و پایداری انتخاب related_sources؛ گارد عدد A2 نیز توضیح را رد کرد.
برگشت کد برای اجرای بعدی امین: `git -C 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree' revert --no-edit 5be7b54 8342bb9` سپس `& 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1' -Action restart`؛ این برگشت کد در این مأموریت اجرا نشد.
برگشت اسکیما: «مدیریت اسکیما ← تاریخچه ← v15 ← بازگشت به این نسخه»، معادل POST /api/schema/rollback با {"version":15} در نشست مالک؛ اکنون همین نسخه فعال است.
new_CaseTimers آمادهٔ افزودن توسط امین است
