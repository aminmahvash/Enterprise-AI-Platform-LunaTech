# گزارش stability-r04-a4-20261118

نتیجهٔ API روی v15: R برابر ۱۵/۱۵ و R04 در سه اجرای اضافی برابر ۳/۳ بود؛ همه با مرجع Reader تازه. کد 4c8a7aa باقی ماند. A4 اصلاح‌شده ادعا نشده؛ متن جایگزین برای بررسی امین آماده است.
پیش‌بررسی: git تمیز؛ HEAD=5be7b5425db381bee2cf7373cd6c5f07db9469f0؛ PID=1904؛ build=5c43eb31667d9f4a؛ active=v15؛ trace=273bbf40277b.
هش‌ها: همان ۲۲ فایل قبلی + schema_v17.json موجود در تاریخچه = ۲۳ فایل. [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-A4-HASHES-BEFORE.json). هیچ‌یک تغییر نمی‌کند.

| بند | وضعیت / کامیت |
|---|---|
| تشخیص خواندنی | ۹ اجرای قابل انتساب R04، A4 و راهنماها بررسی شد؛ متن کامل شواهد در پیوند زیر |
| اصلاح R04 | 4c8a7aa؛ یک بازبینی طرح با همان مدل پیش از SQL؛ گاردهای JOIN و دامنه حفظ شدند |
| A4 | کد تازه ندارد؛ مسیر پیام عمومی موجود درست است، ولی مدل به آن وارد نشده؛ متن جایگزین برای امین آماده است |
| آزمون واحد | ۴۸ موفق؛ ۴۴ قبلی + ۴ جدید، شامل توقف بدون SQL پس از طرح نامعتبر دوم |
| چک‌لیست پنجشنبه | آماده، شامل متن دقیق سؤال‌ها، مرجع SSMS، شرط قبول و برگشت v15؛ اجرا نشده |

تشخیص کامل: [جدول همهٔ ۹ اجرا، SQLها و متن/هش راهنمای هر مرحله](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-A4-DIAGNOSIS.md)، [شواهد JSON](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-HISTORY.json). نام related_sources در گذشته ثبت نبود؛ [] با شمار صفر قطعی است، account در v16 از SQL استنباط می‌شود؛ نام منبع در آخرین شکست v15 نامعلوم است.
تمام ۹ مورد نخستین درخواست نشست خود بودند؛ شاهد نشت نشست پیدا نشد. علت نزدیک، انتخاب منبع اضافه توسط مدل و رد زودهنگام آن در کد بود؛ ورودی نسخه‌ها یکسان نبوده، پس تصادفِ صرف مدل اثبات نمی‌شود. دما=۰ بر اساس [owner_provider.py:202](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_provider.py:202)؛ مدل همه Gemini 3.5 flash-lite، دمای تاریخی هر حمل در لاگ نبود.
A4 روی v17: trace=6a25ee091ffd؛ [turns.jsonl:1267](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1267)؛ هر دو مرحله مدل ۲۰۰؛ پنج ردیف Incident بر اساس OwnerId و CreatedOn ماه. نه 503 بود و نه پیام فنی؛ SQL معنای جواب‌داده را بیان نمی‌کرد. مقادیر سلول‌ها/متن دقیق نمایشی ذخیره نشده‌اند؛ بازسازی عدد یا ادعای عدد ساختگی نمی‌کنم.
پیام عمومی در [service.py:53](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/service.py:53) و [understood_engine.py:260](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:260) موجود و آزموده است. برای ایراد معنایی A4 فقط [متن کامل پیشنهادی راهنمای ActivityPointer](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-GUIDANCE-THU-SUGGESTED.txt) آماده شد؛ روی پنل اعمال نشده و نتیجه‌اش آزموده نیست.
اصلاح R04: [understood_engine.py:225](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:225) سؤال/کاتالوگ/زمینهٔ اصلی را با reason_code=unapproved_related_source یک‌بار برمی‌گرداند؛ منبع را بدون تصمیم مدل حذف نمی‌کند. طرح دوم و SQL هنوز از گاردهای قبلی می‌گذرند. نام منابع مرتبط اکنون در audit ثبت می‌شود.
جداسازی overlay→edges از قبل با 8342bb9 موجود است؛ راهنمای SQL همچنان فقط برای منابع انتخاب‌شده ارسال می‌شود. [test_related_plan_repair.py](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/test_related_plan_repair.py) عدم تکرار بی‌نهایت، همان مدل/زمینه و رد JOIN نامجاز را می‌سنجد.
ری‌استارت مجاز یک‌بار: PID=11796؛ build=fe6d5f516f12d2f5؛ active=v15؛ loaded_code_verified=true؛ trace=2933c2dea718؛ هر ۲۳ هش برابر. [بعد ری‌استارت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-A4-HASHES-AFTER-RESTART.json).
[چک‌لیست یک‌صفحه‌ای امین](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/TEST-CHECKLIST-THU.md)، [کوئری‌های SSMS](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/TEST-CHECKLIST-THU.sql). هیچ کوئری زمان‌سنج، پیش‌نویس، فعال‌سازی، rollback یا تغییر دامنه در این کارت اجرا نشده است.
برگشت کد فقط در صورت نیاز: git -C "C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree" revert --no-edit 4c8a7aa ؛ سپس & "C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1" -Action restart .

| سؤال / ساعت تهران | جواب | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| R01 — تیکت‌های باز چندتاست؟ / 22:36:31 | 18 | 18 | 66100946cd97 | بله |
| R02 — لیست کن / 22:36:59 | 18 ردیف؛ مقادیر برابر | 18 ردیف | d24e0cf7434a | بله |
| R03 — سومی رو توضیح بده / 22:37:35 | 1 ردیف؛ مقادیر برابر | محتوا تطبیق داده شد؛ بدون چاپ | 6ba47140c0a0 | بله |
| R04 — پنج مشتری برتر از نظر تیکت / 22:38:11 | 517/165/146/135/116 | 517/165/146/135/116 | e3cf77c53bae | بله |
| R05 — فرصت‌های باز چندتاست؟ / 22:38:23 | 35 | 35 | 679f96d10ca7 | بله |
| R06 — شماره تلفن شرکت نیرو فراب / 22:39:56 | 1 ردیف؛ مقادیر برابر | محتوا تطبیق داده شد؛ بدون چاپ | ac6d6dddbcab | بله |
| R07 — چند کاربر فعال داریم؟ / 22:40:17 | 18 | 18 | 55df7543c2a1 | بله |
| R08 — کاربرهای فعال را با سمتشان لیست کن / 22:40:38 | 18 ردیف؛ مقادیر برابر | 18 ردیف | cb2a7ed7ebaf | بله |
| R09 — ایمیل کارشناسی که بیشترین تیکت باز را دارد چیست؟ / 22:41:14 | 1 ردیف؛ مقادیر برابر | 5 تیکت + تطبیق ایمیل | 691389eb01a1 | بله |
| R10 — مخاطبین شرکت ملک مقوا را لیست کن / 22:41:38 | 8 ردیف؛ مقادیر برابر | 8 ردیف | 03c5bd05d044 | بله |
| R11 — این ماه چند مخاطب جدید ثبت شده؟ / 22:41:57 | 10 | 10 | bb561fe64d5e | بله |
| R12 — تیکت های باز را لیست کن / 22:42:09 | 18 ردیف؛ مقادیر برابر | 18 ردیف | bc1fd36634b2 | بله |
| R13 — چهارمی رو توضیح بده / 22:42:39 | 1 ردیف؛ مقادیر برابر | محتوا تطبیق داده شد؛ بدون چاپ | 6807058f9dfc | بله |
| R14 — لیست فرصت‌های باز / 22:42:54 | 35 ردیف؛ مقادیر برابر | 35 ردیف | 180803931401 | بله |
| R15 — مشتری‌ها را لیست کن / 22:43:19 | 50 ردیف؛ مقادیر برابر | 50 ردیف | fd045e67cdde | بله |
| R04-1 — پنج مشتری برتر از نظر تیکت / 22:43:38 | 517/165/146/135/116 | 517/165/146/135/116 | 6e6eb7ded6d9 | بله |
| R04-2 — پنج مشتری برتر از نظر تیکت / 22:44:01 | 517/165/146/135/116 | 517/165/146/135/116 | 464105715298 | بله |
| R04-3 — پنج مشتری برتر از نظر تیکت / 22:44:20 | 517/165/146/135/116 | 517/165/146/135/116 | 30e8c823b2be | بله |

همهٔ سؤال‌ها ریشهٔ نشست تازه داشتند؛ R02/R03/R13 در نشست مخصوص خود، شمارش/فهرست مقدماتی گرفتند. S02=8467d064c32b؛ S03=0ccc8c950976؛ S03L=f2a4981e3c33؛ S13=7912d9f9bccc.
مرجع مرتبط پس از هر پاسخ با Reader و COUNT(کلید)، بدون COUNT(*) اجرا شد؛ فاصلهٔ مرجع از پاسخ 6.11 تا 6.59 ثانیه بود. محتوا و شماره تلفن چاپ نشده‌اند.
خطاهای موقت و تلاش‌ها: 503، trace=e2a413017436، تلاش 1، مکث 60 ثانیه.
R04 نخست این دور ابتدا account پیشنهاد کرد؛ بازبینی آن را به systemuser تغییر داد، نه به []. SQL پس از اعتبارسنجی اجرا شد و نتیجه برابر بود؛ این یک آزمون محدود پایداری است، نه تضمین حذف همهٔ JOINهای غیرضروری. SQL اصلی فقط یک‌بار خوانده شد؛ دورهای ردشده اجرا نشدند.
وضعیت نهایی: PID=11796؛ build=fe6d5f516f12d2f5؛ active=v15، 10 منبع؛ سرور روشن؛ trace=7d0803ed3750.
هر ۲۲ فایل اولیه و v17 موجود در تاریخچه بدون تغییر ماندند: [SHA256 نهایی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-A4-HASHES-AFTER.json). هیچ پیش‌نویس/Activate/rollback اسکیما یا تغییر دامنه انجام نشد.
آزمون خودکار API است؛ پذیرش مرورگر و SSMS فردا با امین است. [جزئیات همهٔ درخواست‌ها، seedها و retryها](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-A4-LIVE-RESULTS.json).
اثبات transport روی PID جدید: 200، trace=66100946cd97؛ [SQL و related_sources چهار R04 این دور](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/STABILITY-R04-LIVE-SQL.json)؛ هر چهار اجرا فقط یک query اصلی داشتند.
