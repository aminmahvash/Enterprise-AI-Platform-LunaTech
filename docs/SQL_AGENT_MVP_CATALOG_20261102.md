# پوشش اجرایی/metadata هجده منبع فروش و تیکت

این سند، snapshot مرحلهٔ آماده‌سازی است. وضعیت تازهٔ پاسخ‌گویی و پذیرش در [گزارش پنل](PANEL_RESPONSE_ACCEPTANCE_20261102.md) آمده است؛ زمان و وضعیت مجوز زیر به همان مرحلهٔ آماده‌سازی مربوط‌اند.

مشاهدهٔ این مأموریت: ۲۰۲۶-۱۱-۰۲، از 07:08 UTC / 10:38 تهران. HEAD محصول `45c6124`؛ branch `codex/sales-ticket-stage2`. گزارش smoke قبلی شاهد تاریخی است و مجوز آن در `2026-11-02T01:54:27.321412Z` منقضی شده است. در این دور هنوز SQL یا مدل واقعی فراخوانی نشده و مجوز تازه ثبت نشده است.

## منبع حقیقت و مصرف‌کننده

فهرست قطعی همان ۱۸ مورد پیوست آخر دستور مالک است. `schema_catalog.json` حاوی metadata ذخیره‌شدهٔ SQL و Dynamics است؛ وجود جاری اشیا و مجوز SELECT از روی آن نتیجه گرفته نمی‌شود. کشف گستردهٔ ثبت‌شده تاریخ ۲۰۲۶-۱۰-۱۷ دارد؛ زمان/منشأ هر موجودیت در `coverage.json` و API حفظ شده‌اند. استقرار On-Premises طبق اسناد قبلی است؛ نسخهٔ دقیق سرور دوباره کشف نشده است.

`catalog.load_catalog` اکنون جزئیات pending را فقط از variant با نام فیزیکی دقیق و یکتا تکمیل می‌کند؛ برای ProductBase، ۵۵ ستون مشاهده‌شده جای فهرست خالی سابق را گرفت، بدون افزودن به sources. `catalog.catalog_coverage` و `/api/catalog/coverage` موجودی را در همان محصول، پشت login، Origin/Host و نقش admin ارائه می‌کنند. endpoint، query داده یا probe وجود رکورد اجرا نمی‌کند. loader، router و validator همان snapshot دارای ستون‌ها و روابط فعال را مصرف می‌کنند؛ metadata موجودی به آن اجازهٔ اجرا اضافه نمی‌کند.

در جدول، «schema/مصوب» تعداد تمام ستون‌های مشاهده‌شدهٔ شیء در برابر ستون‌های منتخب پایلوت است. «منتخب» یعنی اتصال پیکربندی و تست‌شده به مسیر موجود، نه سرویس زنده یا احراز تازهٔ دسترسی. دسترسی جاری برای **همهٔ ۱۸ مورد احرازنشده** است؛ برای هشت مورد منتخب، preflight موفق در smoke قبلی فقط شاهد تاریخی است. دسترسی نه منبع تکمیلی فروش همچنان در انتظار احراز/مجوز است؛ این دور GRANT اجرا نشده است.

| موجودیت/شیء dbo | شاهد schema: نوع؛ ستون schema/مصوب | وضعیت کاتالوگ / runtime | سؤال پشتیبانی‌شده یا هدف | شاهد اتصال / کمبود |
|---|---|---|---|---|
| Incident | VIEW؛ ۱۴۶/۱۵ | منتخب | تعداد/فهرست تیکت مشتری؛ open/sort/row:2 | service normal/SSE مصنوعی؛ live قبلی محدود؛ کل view مجاز نشده |
| OpportunityBase | USER_TABLE؛ ۱۱۳/۹ | منتخب | کل مجاز، برنده، در جریان | service normal/SSE با COUNT محدود و SQL مصنوعی؛ live جدید NOT RUN |
| LeadBase | USER_TABLE؛ ۱۱۴/۱۱ | منتخب | کل مجاز و باز با نگاشت شاهددار | service normal/SSE مصنوعی؛ Lead باز live قبلی؛ live جدید NOT RUN |
| Account | VIEW؛ ۲۰۵/۱۲ | lookup منتخب | مشتری حقوقی با نام دقیق و رفع ابهام | resolver، bind و تغییر scope مصنوعی؛ سایر ستون‌ها خارج مجوز |
| Contact | VIEW؛ ۲۴۷/۱۲ | وابستگی منتخب | تشخیص مشتری حقیقی در قرارداد قبلی | metadata/validator؛ JOIN تازه مجاز نشده |
| AnnotationBase | USER_TABLE؛ ۲۸/۹ | ابزار current منتخب | آخرین یادداشت رکورد اثبات‌شده | tie/null/attachment/no-current/error مصنوعی؛ live قبلی no_annotation؛ DocumentBody خارج projection |
| ActivityPointerBase | USER_TABLE؛ ۲۸۳/۰ | metadata؛ خارج snapshot owner | فعالیت مرتبط با فروش/تیکت، در صورت نیاز آتی | ضرورت/ACL رکوردی این MVP اثبات نشد؛ غیرفعال ماند |
| SystemUser | VIEW؛ ۹/۹ | وابستگی منتخب | مالک کاربر در قرارداد موجود | metadata/validator؛ رابطه/دسترسی تیم تازه‌ای تأیید نشده |
| StringMapBase | USER_TABLE؛ ۶/۶ | metadata منتخب | برچسب وضعیت با entity+attribute+value+language | State/Priority تیکت و State سرنخ در live قبلی تطبیق شد؛ همهٔ نگاشت‌ها تازه نیستند |
| QuoteBase | USER_TABLE؛ ۹۷/۰ | pending غیرفعال | پیش‌فاکتور مشتری و وضعیت، هدف آتی | loader و رد اجرای pending آزموده؛ دسترسی/معنا/فعال‌سازی باز |
| QuoteDetailBase | USER_TABLE؛ ۶۳/۰ | pending غیرفعال | اقلام پیش‌فاکتور، هدف آتی | metadata SQL/Dynamics؛ JOIN اجرایی جدید ندارد |
| SalesOrderBase | USER_TABLE؛ ۹۹/۰ | pending غیرفعال | سفارش‌های مشتری، هدف آتی | metadata؛ دسترسی/فعال‌سازی/تاریخ مبنا باز |
| SalesOrderDetailBase | USER_TABLE؛ ۶۸/۰ | pending غیرفعال | اقلام سفارش، هدف آتی | metadata؛ خطر چندبارشماری سربرگ باید پیش از فعال‌سازی حل شود |
| InvoiceBase | USER_TABLE؛ ۹۸/۰ | pending غیرفعال | تعداد/مبلغ فاکتور، هدف آتی | metadata؛ تعریف فروش/ارز/پرداخت تصمیم مالک |
| InvoiceDetailBase | USER_TABLE؛ ۶۷/۰ | pending غیرفعال | اقلام فاکتور، هدف آتی | metadata؛ دسترسی و معیار مالی باز |
| OpportunityProductBase | USER_TABLE؛ ۴۷/۰ | pending غیرفعال | اقلام فرصت، هدف آتی | metadata؛ رابطهٔ نامصوب وارد SQL نمی‌شود |
| ProductBase | USER_TABLE؛ ۵۵/۰ | pending تکمیل‌شده، غیرفعال | کالای اقلام، هدف آتی | ستون/نوع/کلید از variant موجود؛ تست رد اجرای SELECT |
| TransactionCurrencyBase | USER_TABLE؛ ۲۰/۰ | pending غیرفعال | ارز سند، هدف آتی | metadata؛ ارز پایه/مبنای تبدیل unknown / تصمیم مالک |

## قراردادهای دقیق و ابهام‌ها

نام فیزیکی، نوع، ستون‌ها، nullable، precision/scale، PK SQL، کلید منطقی مشاهده‌شده، attributeها، گزینه‌ها و روابط از همان metadata نقل می‌شوند. نبود PK فیزیکیِ view با نبود کلید منطقی برابر نیست. تمام لایه‌های OptionSet با LanguageId، entity، attribute و value حفظ می‌شوند؛ برچسب مشترک یا عدد مشابه، رابطه/معنا ایجاد نمی‌کند. cardinality نامعلوم به‌صراحت unconfirmed است. فیلد سفارشی یا وضعیت سازمانی با اسم آن تفسیر نمی‌شود؛ معنای نامعلوم pending_owner_definition است.

تنها JOIN اجرایی این پایلوت `incident_customer_account` با CustomerIdType است؛ lookup یادداشت ObjectId و ObjectTypeCode دارد و JOIN عمومی تازه نیست. روابط برنامه و شروط چندنوعی در coverage، جدا از executable_relationships هستند. «کل» یعنی کل رکوردهای دامنهٔ مجاز پایلوت؛ SQL مستقیم به‌خودی‌خود ACL عمومی Dynamics را اعمال نمی‌کند. نوع مالک تیم، write-in، زنجیرهٔ کامل فروش و مالی فعلاً قابلیت پذیرفته‌شده نیستند. نبود منبع رسید/پرداخت تأییدشده، وضعیت فاکتور را به وصول یا مانده تبدیل نمی‌کند. زمان مبنای گزارش/ارز ناشناخته پنهانی انتخاب نمی‌شود؛ آمار سند با JOIN اقلام تکثیر نمی‌شود.

آخرین annotation با current server-side، پنج ستون AnnotationId/Subject/NoteText/CreatedOn/IsDocument و ترتیب CreatedOn DESC, AnnotationId DESC خوانده می‌شود؛ attachment فیلتر نمی‌شود و به یادداشت قدیمی‌تر عقب‌گرد نمی‌کند. نبود یادداشت، متن خالی، نبود current، ابهام، timeout و عدم دسترسی حالت‌های جدا هستند. متن CRM دستور مدل نیست. Context به Agent مشترک در normal/SSE با مرجع و خلاصهٔ بدون دادهٔ خام می‌رسد؛ policy محدودتر موجود، ارسال history/repair خام را مجاز نکرده است.

## کنترل‌ها و شاهد این نسخه

۸۶ تست در ۹ فایل سبز با Python 3.12.7 و bootstrap موجود: test_mvp_catalog، test_stage2_security، test_semantic_catalog_admin، test_stage2_http_quota، test_stage2_owner_tools، test_shared_conversational_agent، test_owner_live_repairs، test_golden_questions_contract و test_stage2_auth. SQL/network/provider/.env واقعی مسدود؛ denied={}؛ source hashes برابر. ۲۵ سؤال طلایی موجودند و سبزند، اما نتیجهٔ قراردادی با پذیرش کسب‌وکار فرق دارد؛ همه pending_owner_approval می‌مانند. شواهد GQ01/06 و وضعیت‌های فرصت/سرنخ در مسیر نصب‌شدهٔ مصنوعی normal/SSE نیز موجود است؛ این، live نیست.

build معمول Vite 6.4.3 موفق بود. دو رگرسیون گستردهٔ قبلی، خارج از این گیت محدود، بسته اعلام نمی‌شوند. metadata، API/ASGI، service، HTTP واقعی، SSE واقعی، browser و live سطوح جدا هستند؛ smoke قبلی این نسخهٔ تازه را تأیید نمی‌کند.

fingerprint جدید، سقف مصوب و policy فعال را pin می‌کند؛ metadata غیرفعال/تاریخچه/draft و code_hash شرط اعتبار داده نیستند. pin مقصد، حساب، DSN، provider/model، ledger و expiry باقی‌اند. خواندن snapshot فایل semantic که atomic منتشر می‌شود، از قفل‌گیری دوباره هنگام budget/admission جلوگیری می‌کند؛ checksum و validate کامل حفظ‌اند. cache اتصال با تغییر DSN یا انقضا قابل استفاده نیست؛ هیچ preflight حذف نشد. جزئیات تصمیم در DECISIONS.md است.

مسیر شواهد این دور خارج Git: `C:\Lunatech\review_out\dynamics-mvp-20261102`، شامل `gate-v3/evidence.json`، `coverage.json` و `review-attestation.json`. SQL و مدل تازه صفر؛ زمان پنجرهٔ تازه و بودجهٔ قابل‌مصرف تا ثبت رسمی ساخته نمی‌شوند. review برای همان هشت منبع تهیه شده است؛ نه metadataِ هجده مورد مجوز داده است، نه build شاهد آمادگی سرویس.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| پوشش ۱۸ مورد، loader/API و ۸۶ تست، build | SQL/normal/SSE/browser همین نسخه | مجوز قبلی منقضی؛ مسیر رسمی رضایت review تازه می‌خواهد | یک اقدام مالک برای enrollment موجود، سپس launcher و smoke بودجه‌دار |
| Context/count/note مصنوعی و کاتالوگ فعال محدود | پذیرش واقعی تمام GQ و فروش کامل | دسترسی/معنای pendingها تأیید نشده | انتخاب و احراز جداگانه؛ بدون GRANT در این مأموریت |
| RAG موجود بررسی شد، موازی ساخته نشد | ACL رکوردی و sync حذف در RAG عمومی | شاهد کامل وجود ندارد؛ retrieval در owner runtime فعال نیست | استفاده از SQL دقیق این پایلوت؛ توسعهٔ RAG خارج این تغییر |
