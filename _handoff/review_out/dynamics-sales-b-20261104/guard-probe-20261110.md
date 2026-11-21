# نتیجهٔ guard-probe برای ۱۸۰۰۴

**۱۹ آبان ۱۴۰۵** · نسخهٔ فریز `2492bdb`

**گارد اتصال در دو درخواست ثبت‌شده شکست نخورده است.** در `faa5f2bd9aaf` ساعت ۰۹:۳۹:۱۷ و `0334efa429db` ساعت ۰۹:۵۲:۵۷، trace خطای `PermissionError` را در `query_execute` ثبت کرده است. در `SqlClient.exec_readonly`، ابتدا `_connect()` در مرحلهٔ `connection_boundary` تمام می‌شود. تابع‌های `verify_execution_connection` و `verify_owner_readonly_surface` در مسیر همین اتصال‌اند. مرحلهٔ `query_execute` پس از بازگشت موفق اتصال، تنظیم timeout و ساخت cursor شروع می‌شود. این ترتیب، برداشت قبلیِ «رد شدن در آخرین چک گارد» را تصحیح می‌کند. [مرز مراحل اجرا](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql/client.py:251>) · [گارد در مسیر اتصال](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_runtime.py:45>)

پس از آخرین ارسال SQL فراداده، هیچ `native_sql_send` برای پرس‌وجوی کسب‌وکار ثبت نشده است. `query_executed=false` و SQLSTATE و کد بومی SQL Server تهی‌اند. مسیر قابل پیگیری بین ورود به `cursor.execute` و ثبت `native_sql_send` همان دستور است. در این فاصله، بررسی مجوز اجرای محلی و مراحل پذیرش ارسال انجام می‌شوند. trace فعلی نمی‌گوید دقیقاً کدام بررسی در این فاصله خطا داده است. [ترتیب ارسال در cursor](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/sql_budget.py:277>) · [trace](<C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004/trace-18004/owner-trace.jsonl>)

## اجرای مستقل گارد

اسکریپت موقت خارج از worktree با Python همان venv اجرا شد. پیش‌شرط دسترسی به تنظیمات، نتیجهٔ زیر را داد و اسکریپت قبل از اتصال متوقف شد. `launch_b.py` مقدار محیط را با مقادیر `.env` ادغام می‌کند. `SQL_AGENT_READONLY_DSN` در هیچ‌یک از محیط‌های Process، User و Machine موجود نبود. فایل `.env` و فایل `owner.bin` خوانده نشدند. [راه‌انداز](<C:/Lunatech/review_out/dynamics-sales-b-20261104/launch_b.py>)

| چک | انتظار | مقدار واقعی | نتیجه |
|---|---|---|---|
| دسترسی مجاز به تنظیمات همان اتصال | DSN سرویس از مسیر مجاز | در محیط حاضر نیست | FAIL |
| `ORIGINAL_LOGIN()` و `SUSER_SNAME()` | برابری هر دو با هویت مورد انتظار | اندازه‌گیری نشد | اجرا نشد |
| مجوز مؤثر سرور و عضویت نقش‌های سرور | فقط مجوزهای سرور مجاز و حساب غیر sysadmin | اندازه‌گیری نشد | اجرا نشد |
| چک هویت، دیتابیس، ستون‌ها، طرح و اشیا در اجرای مستقل | پذیرش هر چک | اندازه‌گیری نشد | اجرا نشد |

نتیجهٔ تاریخی trace شاهد عبور اتصال در دو درخواست است. مقادیر هر چک در اتصال تازه اندازه‌گیری نشده‌اند.

## وابستگی به snapshot و قدم بعدی

گارد اتصال `sys.fn_my_permissions` را بر اساس نام `schema.object` و ستون‌های `schema_catalog.json` بررسی می‌کند. برای مجوزها به object ID یا تاریخ تغییر ویو ذخیره‌شده متکی نیست. بازسازی ویو با همان نام و ستون‌ها به‌خودی‌خود نیاز به بازسازی snapshot ندارد. جدا از این گارد، مجوز اجرای محلی از `scope-baseline.json`، کاتالوگ فعال و `semantic-catalog/semantic-catalog.json` برای محاسبهٔ hash دامنه استفاده می‌کند. hash شامل نگاشت‌ها، ستون‌ها، نوع‌ها، روابط و قواعد معنایی است. شناسهٔ عددی ویو و زمان استخراج یا تغییر شیء جزو ورودی آن نیستند. کد گارد بین تگ امن و تگ فریز تغییری نکرده است. [محاسبهٔ hash دامنه](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:123>)

اصلاح SQL، refresh یا enrollment از این شواهد نتیجه نمی‌شود. قدم تشخیصی مشخص، ثبت علت رد شدن در بازهٔ قبل از `native_sql_send` است. اگر اجرای مستقل گارد هنوز لازم باشد، DSN همان سرویس باید بدون چاپ، از مسیر مجاز به محیط اجرای پروب تزریق شود. فایل موقت پس از ثبت گزارش حذف شد.
