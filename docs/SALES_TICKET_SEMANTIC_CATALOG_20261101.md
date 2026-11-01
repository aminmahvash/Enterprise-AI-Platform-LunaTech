# کاتالوگ پالایش‌شدهٔ فروش و تیکت — مرحلهٔ ۲

تاریخ پایه: ۲۰۲۶-۱۱-۰۱؛ به‌روزرسانی شاهد: ۲۰۲۶-۱۱-۰۲ تهران. اصل سند بیرونی تغییر نکرده است. مبنا `6d8af70` و مقایسهٔ دامنه `36c7c20` است. پذیرش محدود SQL/HTTP normal/SSE/Groq اجرا شد؛ تعامل مرورگر تأیید نشد. هیچ pending فعال نشد. جزئیات جاری در [گزارش smoke](SQL_AGENT_SMOKE_20261102.md) است؛ گزارش قبلی مرحلهٔ ۲ تاریخی است.

## دامنه و منشأ شاهد

استقرار طبق مستندات پروژه Dynamics 365 CE On-Premises است؛ نسخهٔ دقیق نصب‌شده دوباره از محیط خوانده نشد. connector موجود SQL Server/T-SQL مستقیمِ readonly است. preflight بومی با حساب `lunatech_local_reader` و دیتابیس `LunaGroup_MSCRM` در پنجرهٔ رسمی تازه موفق بود؛ این شاهد، پیاده‌سازی ACL عمومی Dynamics یا مجوز منابع خارج از scope نیست.

چهار مرحله مستقل‌اند: metadata ذخیره‌شده، allowlist کاتالوگ، مجوز مؤثر دیتابیس، قابلیت چت نصب‌شده. وجود metadata شاهد دسترسی داده یا صحت زنده نیست. فایل [scope-comparison.json](artifacts/sql-agent-stage2-20261101/scope-comparison.json) منابع، تمام ستون‌های فعال، روابط اجرایی، chat_entities و pendingها را نشان می‌دهد؛ شاهد آن آفلاین است.

| نام منطقی | نام connector | نقش مؤثر این نسخه | شاهد و محدودیت |
|---|---|---|---|
| incident | dbo.Incident | فهرست، شمارش دامنه‌دار، جزئیات و current | live: شمارش مشتری HTTP normal/SSE؛ open/sort/row:2 در normal با مرجع مستقل |
| account | dbo.Account | lookup دقیق مشتری با پارامتر | شاهد resolver و scope؛ دسترسی عمومی تازه ایجاد نشد |
| contact | dbo.Contact | وابستگی قبلی مشتری چندنوعی | دامنهٔ ستون‌ها همان مصوبهٔ قبلی؛ JOIN تازه فعال نشد |
| systemuser | dbo.SystemUser | وابستگی قبلی مالک | همان دامنهٔ قبلی |
| stringmap | dbo.StringMapBase | metadata وضعیت | StringMap وضعیت/اولویت Incident و StateCode سرنخ در همان scope زنده با metadata ذخیره‌شده تطبیق شد؛ refresh/انتشار انجام نشد |
| opportunity | dbo.OpportunityBase | چت محدود list/count و COUNT محدود موجود | ابزار مصنوعی سبز؛ هیچ سؤال Opportunity در smoke زنده اجرا نشد؛ پذیرش کامل فروش باز است |
| lead | dbo.LeadBase | چت محدود list/count و COUNT محدود موجود | شمارش سرنخ باز در HTTP normal زنده با مرجع مستقل تطبیق شد؛ شمارش کل زنده NOT RUN |
| annotation | dbo.AnnotationBase | فقط یادداشت رکورد currentِ اثبات‌شده | پنج ستون خروجی؛ بدون DocumentBody و بدون probe عمومی admin |
| activitypointer | dbo.ActivityPointerBase | **خارج snapshot و grant مؤثر** | verifier قدیمی فقط مجوز پایهٔ این منبع را نیز بررسی می‌کند؛ query داده یا ابزار آن فعال نیست |

ستون تازه‌ای نسبت به منابع پایهٔ مصوب `36c7c20` اضافه نشد. نسبت به snapshot مؤثر Incident-only، سه منبع قبلاً مصوب annotation/opportunity/lead دوباره به مسیر مشترک متصل شدند. chat_entities برابر incident/opportunity/lead است؛ annotation موجودیت مستقل مکالمه نیست.

Quote، QuoteDetail، SalesOrder، SalesOrderDetail، Invoice، InvoiceDetail، OpportunityProduct، Product، TransactionCurrency و Contract همچنان غیرفعال‌اند. نگاشت نام فیزیکی بعضی pendingها صرفاً metadata ذخیره‌شده است. نه دسترسی آن‌ها در این دور احراز شد، نه فعال‌سازی یا GRANT پیشنهاد اجرایی این مأموریت است.

## وضعیت‌ها، نوع رکورد و روابط

StateCode تیکت از `option_values.StateCode` با وضعیت `observed_metadata_unambiguous` و برچسب همان سازمان resolve می‌شود. نبودن یا چندمعنایی metadata به روشن‌سازی/توقف پیش از داده می‌انجامد. عدد وضعیت عمومی Dynamics جای metadata سازمان قرار نمی‌گیرد. تست مستقل با کدهای مصنوعی ۴۰/۴۱/۴۲ نیز این قرارداد را ثابت می‌کند. منشأ ثبت‌شدهٔ OptionSetها `MetadataSchema.Attribute/AttributePicklistValue/LocalizedLabel` است؛ تطبیق زندهٔ StringMap برای Incident State/Priority و Lead State شاهد همین پنجره است، نه تأیید همهٔ metadata یا نسخهٔ Dynamics.

ObjectTypeCode در note از `snapshot.entity_codes` گرفته می‌شود؛ Incident/Opportunity/Lead از شناسهٔ current و نوع server-side اثبات می‌شوند. عدد موجود در فایل ذخیره‌شده شاهد نصب تاریخی است، نه کشف تازه یا تضمین تمام مشتریان. برای مشتری بعدی باید metadata و نگاشت connector مستقل احراز شوند.

تنها رابطهٔ اجرایی این snapshot `incident_customer_account` با قید CustomerIdType است؛ دامنهٔ رابطه نسبت به baseline افزایش ندارد. lookup Note با ObjectId **و** ObjectTypeCode انجام می‌شود و JOIN تازه‌ای لازم ندارد. روابط کشف‌شدهٔ opportunity_lead، lead_qualifying_opportunity و annotation به opportunity/lead در registry، در این snapshot اجرایی نیستند. شباهت ستون یا وجود تعریف metadata اجازهٔ JOIN نیست. مسیر کامل Lead→Opportunity→Quote→Order→Invoice در این دور تأیید یا فعال نشده است.

دسترسی SELECT مستقیم به Base/view عادی، ACL سطر و فیلد Dynamics را اعمال نمی‌کند. پایلوت فقط برای principal و SQL grant مصوب است؛ این گزارش ادعای پیاده‌سازی ACL عمومی Dynamics ندارد.

## تعریف دقیق آخرین یادداشت

آخرین annotation همان current record، حتی اگر پیوست یا متن خالی داشته باشد:

```sql
SELECT TOP 1 [AnnotationId], [Subject], [NoteText], [CreatedOn], [IsDocument]
FROM [dbo].[AnnotationBase]
WHERE [ObjectId] = ? AND [ObjectTypeCode] = ?
ORDER BY [CreatedOn] DESC, [AnnotationId] DESC
```

پیش از آن یک خواندن محدود کلید اصلی، وجود و دسترسی current را دوباره اثبات می‌کند. projection یادداشت دقیقاً همین پنج ستون است؛ دو ستون WHERE فقط برای قید نوع و رکورد استفاده می‌شوند. DocumentBody در allowlist یا projection این مسیر نیست. IsDocument فیلتر نمی‌شود؛ وجود متن یا نبود آن نیز فیلتر نمی‌شود. در tie زمانی، AnnotationId تعیین‌کننده است.

اگر NoteText خالی و IsDocument=true باشد، پاسخ «این یادداشت متن ندارد و به‌عنوان دارای پیوست ثبت شده است» است؛ در بقیهٔ حالت‌های متن خالی «این یادداشت متن ندارد». Subject، در صورت وجود، جدا و همراه ID و زمان می‌آید. خالی بودن متن شاهد پیوست نیست. برای یافتن متن، یادداشت قدیمی‌تر انتخاب نمی‌شود. «یادداشت ندارد»، نبود current، timeout، عدم دسترسی و خطای اجرا حالات جدا هستند. متن یادداشت دادهٔ غیرقابل اعتماد است و وارد دستور مدل نمی‌شود.

## مالی، ارز و پرداخت

| موضوع | وضعیت |
|---|---|
| ارز پایهٔ رسمی سازمان | **unknown / تصمیم مالک**؛ حضور IRR یا ExchangeRate=1 کافی نیست |
| تعریف فروش قطعی، درآمد تحقق‌یافته یا cash collected | **unknown / تصمیم مالک** |
| تاریخ مبنای گزارش، timezone و قواعد تبدیل ارز | **unknown / تصمیم مالک** |
| مبلغ سند، سطر، مالیات، تخفیف و حمل | فقط metadata ذخیره‌شده؛ در این دور query مالی اجرا یا فعال نشد |
| receipt/payment و ماندهٔ واقعی | **منبع رسید/پرداخت در اتصال فعلی شناسایی یا تأیید نشده است** |

برچسب Paid یا StateCode فاکتور، دفتر وصول یا مبلغ پرداخت‌شده را اثبات نمی‌کند. هیچ محاسبهٔ وصول/مانده یا توصیهٔ همیشگی به *_Base انجام نشده است. جمع ارزهای متفاوت، بازسازی حدسی فرمول مبلغ و جمع سربرگ پس از JOIN اقلام مجاز فرض نمی‌شوند. تست ساختار یک فیلد مالی، تأیید شاخص سازمانی نیست.

## ماتریس GQ و سطح شاهد

همهٔ ردیف‌ها **pending_owner_approval** هستند. suite قراردادی ۲۵ تست در گیت قبلی سبز بود؛ موفقیت تست جای تأیید مالک نیست. `HTTP` و `SSE` در جدول به شبکهٔ واقعی اشاره دارند؛ TestClient شاهد درون‌پردازه است. فقط سناریوهای دقیقِ درج‌شده شاهد live دارند. شمارش «سرنخ باز» اجرا شد و معادل «سرنخ جدید» فرض نشده است. browser برای همهٔ ردیف‌ها NOT RUN است.

| GQ | موضوع پالایش‌شده | بیشترین شاهد این دور | وضعیت |
|---|---|---|---|
| 01 | تعداد کل فرصت | router/tool/service با COUNT محدود موجود و I/O مصنوعی؛ live NOT RUN | pending_owner_approval |
| 02 | فرصت برنده | router/tool/service با I/O مصنوعی | pending_owner_approval |
| 03 | فرصت باز | router؛ فقط نگاشت ثبت‌شده، نه فرض عدد ثابت | pending_owner_approval |
| 04 | فرصت در جریان | router/tool/service با I/O مصنوعی | pending_owner_approval |
| 05 | فرصت معلق | router و قرارداد نگاشت | pending_owner_approval |
| 06 | تعداد کل سرنخ | router/tool/service با COUNT محدود موجود و I/O مصنوعی؛ live NOT RUN | pending_owner_approval |
| 07 | سرنخ جدید | router؛ نمونهٔ فیلتر Lead در service مصنوعی | pending_owner_approval |
| 08 | سرنخ qualified | router/قرارداد نگاشت | pending_owner_approval |
| 09 | سرنخ مشتری مشخص | router؛ پشتیبانی scope مشتری در live اثبات نشده | pending_owner_approval |
| 10 | تعداد پیش‌فاکتور | catalog/service: رد pending؛ قابلیت داده فعال نیست | pending_owner_approval |
| 11 | پیش‌فاکتور draft | catalog metadata؛ دسترسی/چت غیرفعال | pending_owner_approval |
| 12 | سفارش فروش | catalog metadata؛ دسترسی/چت غیرفعال | pending_owner_approval |
| 13 | مجموع فاکتور | catalog؛ شاخص و ارز **unknown / تصمیم مالک** | pending_owner_approval |
| 14 | وضعیت Paid فاکتور | catalog label؛ بدون استنتاج وصول | pending_owner_approval |
| 15 | ایجاد فاکتور | router/service: امتناع readonly | pending_owner_approval |
| 16 | تعداد کل تیکت | router/tool قراردادی؛ پذیرش زنده ندارد | pending_owner_approval |
| 17 | وضعیت فعال تیکت | live HTTP normal فقط در scope مشتری؛ predicate و params و شمارش مرجع تأیید شد | pending_owner_approval |
| 18 | وضعیت حل‌شده تیکت | catalog؛ فیلتر بسته در service مصنوعی | pending_owner_approval |
| 19 | شمارش/فهرست تیکت مشتری | live HTTP normal/SSE شمارش؛ فهرست باز/sort/row:2 فقط normal؛ مرجع مستقل و state | pending_owner_approval |
| 20 | کد دقیق تیکت | tool با I/O مصنوعی | pending_owner_approval |
| 21 | رابطهٔ اقلام فرصت | catalog metadata؛ JOIN در snapshot فعال نیست | pending_owner_approval |
| 22 | مشتری چندنوعی | catalog/tool؛ CustomerId و discriminator | pending_owner_approval |
| 23 | سفارش از پیش‌فاکتور | catalog metadata؛ FK/مسیر اجرایی زنده احراز نشده | pending_owner_approval |
| 24 | latest-note SQL | live SQL/HTTP normal؛ پنج ستون و ترتیب قطعی؛ نتیجهٔ تهی برابر مرجع | pending_owner_approval |
| 25 | آخرین یادداشت current | live HTTP normal: current/فهرست حفظ شد؛ no_annotation؛ متن/پیوست زنده NOT RUN | pending_owner_approval |

## ابزار metadata و مشتری بعدی

سرویس موجود `backend/app/sql_agent/dynamics_metadata.py` از metadata رسمی Web API و transport با هویت از قبل مجاز استفاده می‌کند؛ این دور سامانهٔ موازی ساخته نشد. قرارداد آن `MetadataScope` محدود، `DynamicsMetadataReader.discover/extract`، نگاشت صریح `sql_bindings` و `refresh_document` برای حفظ لایهٔ معنایی است. انتشار و rollback متعلق به `SemanticCatalogStore` و نسخهٔ فعال است. کشف رابطهٔ برنامه با تأیید مسیر SQL JOIN جداست.

برای مشتری بعدی: مجوز metadata و نسخهٔ استقرار/endpoint را احراز کنید؛ inventory محدود بگیرید؛ موجودیت‌ها را انتخاب کنید؛ جزئیات و وابستگی‌ها را با نگاشت connector استخراج کنید؛ draft را با مصوبهٔ دسترسی و قراردادهای مصنوعی اعتبارسنجی کنید؛ سپس از مسیر رسمی store منتشر کنید. ابهام سازمانی در لایهٔ semantic با منشأ و تصمیم مالک باقی بماند. خودکار بودن extractor، پیکربندی اتصال، auth واقعی یا end-to-end onboarding مشتری بعدی را در این دور اثبات نمی‌کند؛ refresh/انتشار زنده اجرا نشد.

## مجوز و آمادگی

ثبت رسمی با پاسخ تعاملیِ ارسال‌شده توسط خود مالک انجام شد: از `2026-11-01T21:54:27.321412Z` تا `2026-11-02T01:54:27.321412Z` (تهران ۰۱:۲۴ تا ۰۵:۲۴ روز دوم نوامبر). scope/review در بازاعتبارسنجی بعد از اصلاح برابر مجوز باقی ماند؛ تمدید یا reset انجام نشد. مصرف واقعی ۵۰ خودکار، صفر مالک، صفر SQL ناموفق است؛ ۱۰ تلاش مالک محفوظ و هنوز claim نشده‌اند. SQL خودکار جدید متوقف است. readiness پنل `127.0.0.1:18001` احراز شد؛ ابزار computer-use به‌علت ناتوانی احراز URL متوقف شد و login/refresh مرورگر تأیید نشده‌اند. انقضا و بودجه مستقل از روشن بودن UI اعمال می‌شوند؛ انقضای واقعی این پنجره هنوز مشاهده نشده است.

جزئیات تست، موانع و قدم بعدی در [گزارش مرحلهٔ ۲](SQL_AGENT_STAGE2_ACCEPTANCE_20261101.md) است. RAG/Hybrid، pendingها و تعریف مالی خارج این بسته‌اند.
