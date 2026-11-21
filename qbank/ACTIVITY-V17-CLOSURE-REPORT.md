# گزارش activity-v17-closure-20261118 — ۲۷ آبان، ساعت ۲۰:۰۰ تهران
طبق شرط صریح بند ۳ متوقف شد: افزودن Incident.CreatedByName به تأیید دامنهٔ مالک نیاز دارد. هیچ کد، پیش‌نویس، فعال‌سازی، rollback یا ری‌استارتی انجام نشد؛ v17 ساخته نشد.
پیش‌بررسی: git status تمیز؛ HEAD=950c11f31c95804f23cae7542bc292aae3d854ac؛ PID=18860، build=8897427b297a2253، ready=true؛ active=v15، ده منبع؛ trace وضعیت=3a8e0227777b.
مجوز SQL با هویت Reader: HAS_PERMS_BY_NAME('dbo.Incident','OBJECT','SELECT','CreatedByName','COLUMN')=1؛ اما CreatedByName در ۱۵ ستون restricted_snapshot().sources['incident']['columns'] نیست و در کاتالوگ پایه هم نیست. GRANT لازم نیست؛ تأیید دامنهٔ مصوب چت لازم است.
گارد دامنه: [owner_enrollment.py:95](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:95) دامنهٔ امضاشده را بارگذاری می‌کند و [همان فایل:118](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:118) ستون خارج از دامنه را رد می‌کند؛ [schema_projection.py:20](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_projection.py:20) نیز آن را با column_outside_scope رد می‌کند. برای تولید 409 هیچ فعال‌سازی آزمایشی انجام نشد.
ریشهٔ ساختاری R04: در v15، Incident هیچ overlay یا راهنمایی نداشت؛ در v16 یک overlay برای همان ۱۵ ستون با ۳۷۷ نویسه راهنما ساخته شد. این راهنما ثبت‌کننده، زمان ماه و تعریف جواب‌داده را توضیح می‌داد و مستقیماً درخواست JOIN به Account نمی‌کرد.
افزودن overlay در [schema_projection.py:59](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_projection.py:59) باعث panel_columns روی Incident شد؛ در [understood_engine.py:151](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:151) مجموعهٔ روابط فرستاده‌شده به مدل از همین نشان ساخته می‌شود. در نتیجه روابط Incident، از جمله Account، وارد بلوک approved_schema_panel_edges شدند؛ پذیرش related_sources نیز در [همان فایل:583](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:583) به نشان پنلی وابسته است.
هم‌زمان، [understood_engine.py:175](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:175) راهنمای همهٔ نامزدها را به فهم و [همان فایل:707](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/understood_engine.py:707) آن را به SQL می‌فرستد. در v16 متن Incident=377 و Activity=653 نویسه بود؛ در R04 نسخهٔ v15 متن غیرخالی وجود نداشت.
شاهد v16: trace=e6f32a135a3d، request=451bec6c716a، [turns.jsonl:1235](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1235): related_sources=[account]؛ SQL اول JOIN نداشت و join_scope گرفت؛ تلاش دوم SQL_VALIDATION_REJECTED گرفت؛ هیچ SQL اجرا نشد.
شاهد v15 پس از برگشت: trace=331990e5c454، request=438e98a63e59، [turns.jsonl:1251](C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004-text2sql-wire-20261110/turns.jsonl:1251): related_sources=[] و پاسخ درست. تغییر ورودی مدل قطعی است؛ اینکه دقیقاً کدام جمله باعث انتخاب Account شده از trace قابل اثبات نیست؛ مقایسهٔ کنترل‌شدهٔ تازه اجرا نشد.
اصلاح عمومی پیشنهادی، اجرا نشده: ویرایش راهنمای یک جدول نباید مجوز/فهرست JOINها را عوض کند؛ راهنمای SQL به منابع واقعاً انتخاب‌شده محدود شود و نیاز به نام نمایشی از نیاز محاسباتی به JOIN جدا شود.
| بند | وضعیت |
|---|---|
| ۰ و ۱، پیش‌بررسی و تشخیص خواندنی | انجام‌شده |
| ۲، اصلاح R04 و آزمون واحد | اجرا نشد؛ توقف به‌علت شرط دامنه |
| ۳، افزودن CreatedByName | ممنوع در دامنهٔ فعلی؛ اضافه نشد |
| ۴، حذف تعریف A4 و پیام دقیق فاز بعد | اعمال نشد؛ پس از توقف هیچ متن یا کدی تغییر نکرد |
| ۵، ساخت/فعال‌سازی v17 و R تازه | اجرا نشد؛ مجوز یک‌بارهٔ activate-batch استفاده نشد |
| سؤال | جواب در این مأموریت | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| A1، A2، A3، A4 | اجرا نشدند | اندازه‌گیری نشد | ندارد | آزموده نشد |
| R01 تا R15 | دوباره اجرا نشدند؛ ۱۵/۱۵ گزارش قبلی، نتیجهٔ تاریخی است | مرجع تازه ندارد | ندارد | ادعای نتیجهٔ تازه ندارم |
کامیت جدید: ندارد؛ آزمون واحد، فراخوانی Gemini، ساخت پیش‌نویس و تغییر فایل‌های اسکیما اجرا نشد. بررسی مجوز Reader فقط SELECT خواندنی بود.
SHA256 مجموع ۲۲ فایل (۱۸ فایل اسکیما و چهار فایل مالک) قبل و بعد یکسان است: [فهرست کامل قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17-HASHES-BEFORE.json) و [فهرست کامل بعد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-V17-HASHES-AFTER.json). شامل owner.bin، scope-approval.bin، scope-baseline.json و semantic-catalog.json؛ هیچ‌کدام نوشته نشد.
وضعیت نهایی: HEAD=950c11f، git تمیز، PID=18860، build=8897427b297a2253، v15 فعال و سرور روشن؛ v16 در تاریخچه و v17 ناموجود است.
برگشت این مأموریت: لازم نیست؛ کامیت یا نسخه‌ای ایجاد نشده است. اگر نسخهٔ دیگری بعداً فعال شد، مسیر رسمی «مدیریت اسکیما ← تاریخچه ← v15 ← بازگشت به این نسخه» یا POST /api/schema/rollback با {"version":15} در نشست مالک است؛ این دستور در این مأموریت اجرا نشد.
new_CaseTimers آمادهٔ افزودن توسط امین است؛ به آن و new_asterisklog دست زده نشد.
