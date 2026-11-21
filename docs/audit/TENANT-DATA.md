# داده و تنظیمات شرکت

مسیرها از `91725b0` هستند، مگر اینکه اسنپ‌شات یا تاریخچه کنار آن آمده باشد. مقادیر با نوع داده و محلشان مستند شده‌اند.

| مسیر و خط | نوع داده یا وابستگی | پیشنهاد |
| --- | --- | --- |
| `backend/app/core/config.py:170–199,266–270`، `backend/app/sql/client.py:136–145,599–603`، `backend/app/services/deployment_mapping.py:119` | تنظیم نام و میزبان دیتابیس، login، روش احراز هویت، DSN و ستون‌های پیش‌فرض | نام متغیرهای محیط به `.env.example` منتقل شوند. مقادیر نصب در ذخیرهٔ خصوصی اپراتور و قرارداد جدول در `tenants/lunatech` قرار گیرد. |
| `backend/app/schema_catalog.json:817,1252,59455` | جدول، ستون سفارشی، رابطه، برچسب، متادیتای StringMap و نوع فعالیت | انتقال projection پالایش‌شده به `tenants/lunatech`. نسخهٔ خام به مخزن خصوصی جدا. |
| `backend/app/sql_agent/owner_scope_baseline.v1.json:61`، `backend/app/sql_agent/incident_semantic_catalog.v1.json:2` و `backend/app/text2sql/installations/lunatech-review.json:373–375` | baseline بازبینی‌شده، مفهوم CRM، فیلد، grant و نقشهٔ گزینه‌ها | انتقال به `tenants/lunatech`. تعریف نوع داده و parser عمومی در core بماند. |
| `backend/app/sql_agent/catalog.py:239,448,457`، `backend/app/text2sql/understood_engine.py:1303,1347`، `backend/app/text2sql/schema_metadata.py:257,270` | جدول‌ها، کد و نام ActivityType، برچسب و رفتار گزینه‌ها در منطق | انتقال دستور نگاشت به adapter و تنظیم نوع یا کد به `tenants/lunatech`. |
| `docs/metadata_discovery.sql`، `docs/metadata_discovery_paged.sql` و `_handoff/review_out/*-reader-*.sql` در پایه | پرس‌وجوی کشف، نام سطح‌های اسکیما، grant و حساب reader | انتقال نسخهٔ وابسته به نصب به مخزن خصوصی جدا. ابزار کشف پارامتری در adapter قابل نگه‌داری است. |
| `data/schema_v*.json` و `data/schema_active.json`، مسیرهای اجرایی تعریف‌شده در `backend/app/text2sql/schema_manager.py:148–181,379–395` | نسخهٔ اسکیما، تاریخچهٔ تغییر و اشاره‌گر فعال | انتقال نسخه‌های بازبینی‌شده به `tenants/lunatech` و نسخهٔ خام/وضعیت خصوصی به مخزن خصوصی جدا. نمونهٔ tracked این فایل‌ها در مرجع تحویل پیدا نشد. محتوای نصب زنده نامشخص است. |
| `backend/app/text2sql/live.py:172,195`، `backend/app/core/config.py:225,270`، `backend/app/sql_agent/trace.py` | محل audit نوبت، trace، وضعیت sync و لاگ SQL | انتقال فایل جمع‌شده به مخزن خصوصی جدا یا حذف طبق نیاز نگه‌داری. |
| `artifacts/sql-agent-stabilization-20261027/**`، `artifacts/snapshot_pre_c2/**`، `evidence/**` و `docs/artifacts/**` | شواهد پذیرش و اجرای SQL، خطا، snapshot کد و payload | انتقال به مخزن خصوصی جدا. نسخه‌های تکراری پس از بررسی حذف شوند. |
| `backend/golden_dataset.json`، `backend/owner_acceptance_25.v1.json`، `backend/owner_acceptance_fixture.v1.json`، `backend/test_router_out.json` و `frontend/public/config/sample_questions.json` | پرسش، مقدار مرجع، خروجی ذخیره‌شده، fixture و نمونهٔ UI | نسخهٔ واقعی به مخزن خصوصی جدا منتقل شود. نمونه‌های پالایش‌شده به `tenants/lunatech` و fixture تأییدشدهٔ مصنوعی به مجموعهٔ تست منتقل شوند. |
| `qbank/CLARIFY-V2-R-AFTER.json`، `qbank/DASHBOARD-LIVE-FINAL.json`، `qbank/FOLLOWUP-OVERVIEW-R-FINAL.json` و `qbank/CRM_Test_Questions_v2-results.xlsx.inspect.ndjson` در `a8992db` | گزارش qbank با اعداد نتیجهٔ زنده، پاسخ، رکورد، SQL و شناسهٔ پرسش | انتقال به مخزن خصوصی جدا. شناسه و سناریوی پاک‌سازی‌شده می‌تواند به eval برود. |
| `qbank/CRM_Test_Questions_v2.xlsx`، `qbank/CRM_Test_Questions_v2-results.xlsx` و `qbank/DELIVERY-FIX-*.json` در `a8992db` | شیت پرسش و نتیجه، شواهد تحویل، وضعیت provider و trace. سلول‌های فایل‌های xlsx در این ممیزی باز نشده‌اند. | انتقال به مخزن خصوصی جدا. |
| `_handoff/BACKUP-REPORT.md` و `_handoff/review_out/**` در `7e00d05` | کل بستهٔ تحویل، خروجی پذیرش، trace، اسکریپت grant، state بودجه و replica کد | انتقال به مخزن خصوصی جدا. استفادهٔ موردی از replica پس از پالایش. |
| `.env.example`، `frontend/.env.example` و `backend/app/core/config.py:146–164,174,268` | مسیر تعریف یا نمونهٔ تنظیم راز و اتصال | نام‌ها و placeholder عمومی در `.env.example`. تنظیم واقعی در ذخیرهٔ خصوصی. |
| `qbank/DASHBOARD-KEY-WITNESS.json` و `qbank/DASHBOARD-OLD-KEY.json` در `a8992db` | شواهد مربوط به تنظیم و وضعیت key. معتبر بودن یا وجود راز قابل استفاده از روی شواهد نامشخص است. | انتقال به مخزن خصوصی جدا. |

## الگوهای راز در تاریخچه

بازبینی الگوهای متنی در منبع و مسیرهای qbank و جست‌وجوی تفاضلی Git روی مسیرهای برنامه و اسکریپت، یک فایل تست با رشتهٔ شبیه کلید در بعضی نسخه‌های تاریخی نشان داد. محل الگو در یادداشت زیر آمده است. فعال بودن هیچ راز از این بررسی قابل احراز نیست. هر راز واقعی که در تاریخچه تأیید شود باید باطل و عوض شود.

- `backend/test_model_connection_profiles.py:136`
