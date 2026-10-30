# مسیر عمومی پرسش CRM — شواهد ۲۰۲۶-۱۰-۲۵

به‌روزرسانی پذیرش: بخش `SQL-LIMITED-1` در انتهای همین سند، نتیجهٔ مأموریت پذیرش و طرح RAG است؛ بخش‌های قبل از آن شواهد مرحلهٔ f58f08a هستند.

وضعیت: مسیر عمومی محدود پیاده و با Groq و CRM واقعی آزمایش شد؛ محدودیت‌های پایین همچنان بازند. این سند پذیرش نهایی کاربر نیست. این سند تأیید کل Dynamics یا امنیت رکوردی چندکاربره نیست.

## مبنا و مسیر واقعی

- شاخه `feature/crm-user-panel`؛ HEAD آغاز `12b52608e1adfb37de3259720a4a5d234978558b`؛ index خالی. سه tracked و ۵۲ untracked قبلی از تغییرات این بسته جدا هستند.
- پنل → `/api/chat` یا `/api/chat/stream` → پروفایل رمزگذاری‌شدهٔ متعلق به Principal → `ChatService._personal_sql_answer_impl` → template معتبر یا `semantic_request.parse_request` → `SqlAgent` → `validate_and_bound` + `validate_semantics` → `SqlExecutor` → `SqlAgentReadOnlyClient` → formatter محلی.
- هیچ template جای مسیر مولد را نگرفته و هیچ منبع/ستون/رابطه/مجوزی به allowlist اجرایی اضافه نشده است. روابط همچنان غیرفعال‌اند.

## علت‌های اثبات‌شده و حدود تشخیص

چهار رگرسیون پیش از اصلاح fail شدند: COUNT شخص به جای مشتری پذیرفته می‌شد؛ فیلتر فعالِ شخص و ابتدای نام مشتری قابل حذف بود؛ تفکیک شخص با نگاشت صریح fixture پیش از مدل متوقف می‌شد. فایل `test_crm_general_contract.py` از endpointهای واقعی ASGI استفاده می‌کند، با provider و I/O دادهٔ مصنوعی.
تشخیص قبلی موجودیت/بُعد عمدتاً به سه موجودیت incident/opportunity/lead محدود بود. guard نام مشتریِ legacy نیز پیش از SQL_AGENT روی سؤال‌های عمومی اعمال می‌شد. اکنون شناسایی و قیود از snapshot مشترک و descriptor همان منبع می‌آیند.
Adapter سازگار OpenAI پارامتر json_mode را نادیده می‌گرفت. اکنون درخواست JSON ارسال و finish ناقص/refusal/متن خالی رد می‌شود. این یافتهٔ کدی، علت قطعی خطاهای تاریخی پنل یا کندی گزارش‌شده نیست؛ آن درخواست‌ها در این دور بازاجرا نشده‌اند.

## موجودیت‌ها؛ قبل و بعد

قبل: هر ۹ منبع زیر در tables فعال بودند؛ واژگان/کنترل معنایی مسیر عمومی برای همه یکسان نبود. بعد: همان منابع و ستون‌ها فعال‌اند و descriptor معنایی به آن‌ها افزوده شده است. خواندن کنترل‌شدهٔ هفت منبع مستقل در این دور با حساب فعلی برنامه آزموده شد؛ annotation/activitypointer به علت رابطهٔ غیرفعال خوانده نشدند. این شواهد، مجوز رکوردی Dynamics را اثبات نمی‌کنند.

| فارسی | کلید / منبع مخزن | ستون‌ها | وضعیت پس از اصلاح | دسترسی |
|---|---|---|---|---|
| تیکت | `incident` / `dbo.Incident` | 15 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| مشتری حقوقی | `account` / `dbo.Account` | 12 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| شخص | `contact` / `dbo.Contact` | 12 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| برچسب گزینه | `stringmap` / `dbo.StringMapBase` | 6 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| کاربر CRM | `systemuser` / `dbo.SystemUser` | 9 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| یادداشت | `annotation` / `dbo.AnnotationBase` | 9 | مسدود: منبع نیازمند والد و رابطهٔ مصوب است | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| فعالیت | `activitypointer` / `dbo.ActivityPointerBase` | 9 | مسدود: منبع نیازمند والد و رابطهٔ مصوب است | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| فرصت فروش | `opportunity` / `dbo.OpportunityBase` | 9 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| سرنخ | `lead` / `dbo.LeadBase` | 11 | قابل استفاده در مسیر عمومی، مشروط به grant معتبر سمت سرور | grant تک‌اپراتور؛ ACL رکوردی Dynamics تأیید نشده |
| فاکتور | فقط metadata_only؛ مسیر منتخب ندارد | صفر ستون مصوب | غیرفعال؛ ثبت pending | schema انتخابی/مجوز/ارز/وضعیت نیازمند تأیید |
| قرارداد | منبع مصوب ندارد؛ حضور واقعی بررسی نشده | صفر ستون مصوب | غیرفعال؛ ثبت pending | نام واقعی، schema و مجوز نیازمند تأیید |

جمع ستون‌های فعال: 92. metadata_only شامل 22 موجودیت است؛ کشف metadata مجوز اجرا نیست.

### تمام ستون‌های فعال

- `dbo.Incident`: `IncidentId`, `TicketNumber`, `Title`, `Description`, `CreatedOn`, `ModifiedOn`, `OwnerId`, `OwnerIdName`, `CustomerId`, `CustomerIdName`, `CustomerIdType`, `SubjectIdName`, `StateCode`, `StatusCode`, `PriorityCode`.
- `dbo.Account`: `AccountId`, `Name`, `AccountNumber`, `Telephone1`, `EMailAddress1`, `Address1_City`, `Address1_Line1`, `StateCode`, `OwnerId`, `OwnerIdName`, `CreatedOn`, `ModifiedOn`.
- `dbo.Contact`: `ContactId`, `FullName`, `FirstName`, `LastName`, `EMailAddress1`, `Telephone1`, `ParentCustomerId`, `StateCode`, `OwnerId`, `OwnerIdName`, `CreatedOn`, `ModifiedOn`.
- `dbo.StringMapBase`: `StringMapId`, `ObjectTypeCode`, `AttributeName`, `AttributeValue`, `Value`, `LangId`.
- `dbo.SystemUser`: `SystemUserId`, `FullName`, `DomainName`, `InternalEMailAddress`, `IsDisabled`, `BusinessUnitId`, `Title`, `CreatedOn`, `ModifiedOn`.
- `dbo.AnnotationBase`: `AnnotationId`, `ObjectId`, `ObjectTypeCode`, `Subject`, `NoteText`, `CreatedOn`, `CreatedBy`, `ModifiedOn`, `IsDocument`.
- `dbo.ActivityPointerBase`: `ActivityId`, `RegardingObjectId`, `RegardingObjectTypeCode`, `Subject`, `Description`, `ActivityTypeCode`, `CreatedOn`, `OwnerId`, `ModifiedOn`.
- `dbo.OpportunityBase`: `OpportunityId`, `Name`, `CustomerId`, `CustomerIdName`, `StatusCode`, `EstimatedValue`, `CreatedOn`, `ActualCloseDate`, `OwnerId`.
- `dbo.LeadBase`: `LeadId`, `FirstName`, `LastName`, `CompanyName`, `Subject`, `StatusCode`, `StateCode`, `CreatedOn`, `QualifyingOpportunityId`, `CustomerId`, `CustomerIdName`.

ستون‌های تماس/ایمیل/دامنه، آدرس، Description و NoteText حساس بالقوه‌اند. این بسته آن‌ها را فعال‌تر نکرده است؛ هیچ ردیف CRM به Groq ارسال نشد.

### روابط

| رابطه | اتصال تعریف‌شده | وضعیت |
|---|---|---|
| `incident_customer_account` | `incident.CustomerId → account.AccountId`؛ discriminator طبق metadata | غیرفعال |
| `incident_customer_contact` | `incident.CustomerId → contact.ContactId`؛ discriminator طبق metadata | غیرفعال |
| `incident_owner_systemuser` | `incident.OwnerId → systemuser.SystemUserId`؛ نوع/کاربرد رابطه نیازمند تأیید | غیرفعال |
| `contact_parent_account` | `contact.ParentCustomerId → account.AccountId`؛ نوع/کاربرد رابطه نیازمند تأیید | غیرفعال |
| `annotation_object_incident` | `annotation.ObjectId → incident.IncidentId`؛ discriminator طبق metadata | غیرفعال |
| `activitypointer_regarding_incident` | `activitypointer.RegardingObjectId → incident.IncidentId`؛ discriminator طبق metadata | غیرفعال |
| `activitypointer_regarding_account` | `activitypointer.RegardingObjectId → account.AccountId`؛ discriminator طبق metadata | غیرفعال |
| `opportunity_customer_account` | `opportunity.CustomerId → account.AccountId`؛ نوع/کاربرد رابطه نیازمند تأیید | غیرفعال |
| `lead_qualified_opportunity` | `lead.QualifyingOpportunityId → opportunity.OpportunityId`؛ نوع/کاربرد رابطه نیازمند تأیید | غیرفعال |

هیچ JOIN برای فعال‌کردن مشتری/مالک اضافه نشده است. نام نمایشی CustomerIdName یا OwnerIdName resolver هویت یکتا نیست. مسیر prepared مشتری فقط با رابطهٔ مصوب و resolve یکتا/شناسهٔ معتبر موجود اجرا می‌شود؛ این مجوز در production catalog فعال نشده است.
برای فاکتور سه variant کشف‌شده در metadata موجود است: `dbo.FilteredInvoice`، `dbo.Invoice` و `dbo.InvoiceBase`. هیچ‌کدام selected_access_path یا approved_columns ندارند. این نام‌ها شاهد مجازبودن query نیستند. قرارداد استاندارد یا سفارشی فرض نشده است.

## قرارداد و محدودیت‌های معنایی

- alias فارسی، نام/عنوان، فیلدهای زمان/مبلغ، roles، عملیات و محدودیت‌ها در `tables.*.semantic` هستند. نوع و ستون مجاز همچنان از column_metadata/columns می‌آیند. افزودن موجودیت مصنوعی جدید در تست بدون if ویژهٔ موجودیت انجام شده است.
- count/list، predicate وضعیت از option_values همان موجودیت، prefix نام/عنوان Unicode، برابری نام صریح، مقایسهٔ عددی صریح، مبلغ با مبنای ارز مصوب، تفکیکِ تک‌بُعدی با نگاشت مصوب، ترتیب آخرین و سقف عددی محدود کنترل می‌شوند. صورت شرطِ تشخیص‌داده‌نشده روشن متوقف می‌شود؛ این parser پشتیبانی از تمام زبان طبیعی یا تمام تحلیل‌ها نیست.
- شمارش کل، فهرست و شمارش تفکیکی جای یکدیگر پذیرفته نمی‌شوند. COUNT روی نام nullable جانشین شمارش رکورد نیست. نتیجهٔ ناقص scalar COUNT موفق یا صفر نمی‌شود؛ صفر واقعی و int بزرگ معتبرند.
- قرارداد کامل در generation، format retry و repair یکسان است؛ کنترل AST پیش از executor و پس از repair انجام می‌شود. validator امنیتی ساختاری موجود حذف یا ضعیف نشده است.
- StateCode و StatusCode فقط طبق metadata همان منبع. پیش‌فرض وضعیت تیکت همان StateCode مصوب M1 است؛ وضعیت سرنخ با دو ستون و بدون نگاشت یکتا clarify می‌شود. برچسب «باز» تیکت به «فعال» تبدیل نشد.
- timezone همهٔ منابع فعلی unconfirmed است؛ guard تاریخ حفظ شده. ActualCloseDate جای CreatedOn نیست. ارز EstimatedValue و تبدیل ارز تأیید نشده؛ SUM واقعی فرصت و فاکتور فعال نشده است.
- pending روشن‌سازی در context موجود، متعلق به همان نشست احرازشده و با version guard ذخیره می‌شود. پاسخ نقش/بُعد درخواست کامل قبلی را ادامه می‌دهد. تغییر موضوع pending را کنار می‌گذارد؛ رابطهٔ غیرفعال به پرسش تکراری تبدیل نمی‌شود.
- خطای ساختار/SQL، timeout و cancelled موفقیت نیستند. زیرنوع دقیق خطای DB فقط در حد diagnostic پاک‌سازی‌شدهٔ موجود قابل تعیین است؛ علت permission/query/fetch بدون diagnostic معتبر حدس زده نمی‌شود.
- شمارندهٔ logical LLM و external HTTP attempt جداست؛ stage_ms شامل routing/prompt/generation/repair/validation/SQL/formattingِ اجراشده است. این زمان‌ها wall-clock همان مرحله‌اند و تضمین سرعت نیستند.
- budget پاسخ موجود برای stageهای SQL_AGENT استفاده می‌شود؛ خواندن تازه با زمان ناکافی آغاز نمی‌شود. بررسی deadline/Event توقف قطعی query یا thread در حال اجرا نیست؛ timeout و cleanup موجود حفظ شده‌اند.

## مرز Groq و آزمون زنده

پروفایل موجود Custom مربوط به Groq و `openai/gpt-oss-120b` در backend خوانده شد؛ Base URL، کلید، مدل، .env و Ollama تغییر نکردند. کلید در سند یا artifact خروجی درج نشده است.
`sql_agent_cloud_schema_approved=False` پیش‌فرض است؛ consent چت آزاد مجوز خروج schema نیست. این تنظیم فقط سمت سرور است و flag درخواست frontend آن را باز نمی‌کند. پس از تأیید صریح مالک، در process توسعه قابل فعال‌سازی است؛ پس از پاسخ صریح مالک در همین مأموریت، فقط در process اجرای محلی فعال شد؛ .env تغییر نکرد.
به cloud فقط سؤال جاری و schema/معنای مصوب در صورت مجوز ارسال می‌شود. history، ردیف SQL، نتیجهٔ CRM و متن خام خطای DB در payload generation/repair/چت عمومی Custom قرار نمی‌گیرند. هیچ fallback به مدل دیگر انجام نمی‌شود.
دو فراخوانی واقعی کم‌حجم با داده و schema کاملاً مصنوعی انجام شد: آزمون ad-hoc در ۱۶۷۴٫۶۱ms پاسخ داد ولی قرارداد JSON آن پذیرفته نشد؛ آزمون با prompt مشترک پروژه در ۱۵۶۹٫۳۰ms پذیرفته شد. SQL مصنوعی از validator واقعی عبور کرد؛ executor/CRM اجرا نشد. usage موفق: ۷۴۵ input، ۱۵۹ output، ۹۰۴ total؛ ۱۱۳ reasoning (جزئی از output). این دو نمونه مقایسهٔ آماری یا تضمین کیفیت نیستند.
این دو آزمون harness مستقیم provider→validator بودند؛ endpoint زنده یا موفقیت پنل نیستند. endpoint عادی و SSE با provider و executor مصنوعی آزمایش شدند. سپس با مجوز صریح مالک، آزمون‌های endpoint و پنل با schema مجاز واقعی و مرجع مستقل فقط‌خواندنی انجام شدند؛ جزئیات اجرای تازه در جدول پایین است.
راه‌انداز موجود مالکیت پردازه‌ها، حساب خواندنی، scope تک‌اپراتور و hash نسخه را بررسی کرد و فقط backend/Vite همین پروژه را بارگذاری مجدد کرد. خروجی BACKEND_READY شامل readonly_identity_verified=true و version_verified=true بود. پس از آخرین اصلاح backend نیز همین کنترل تکرار شد. اصلاح کوچک frontend با HMR و سپس refresh واقعی پنل آزموده شد.
مستند API مورد استفاده: [Groq API](https://console.groq.com/docs/api-reference) و [JSON/Structured Outputs](https://console.groq.com/docs/structured-outputs). JSON mode schema compliance را تضمین نمی‌کند؛ parse و کنترل معنایی محلی همچنان اجباری‌اند.

## آزمون، بازگشت و روش آزمون دستی

دستور runner ایزوله (۶۰ ثانیه برای هر فایل؛ بدون .env، DB، شبکه یا مدل واقعی):

```powershell
C:\Python314\python.exe -I -S -B C:\LunatechBackup\checkpoint-20261022-120510\reports\crm-general-20261024\run_acceptance.py
```

runner و argv کامل هر فرمان و لاگ‌ها در مسیر خصوصی گزارش نگه داشته شده‌اند. guardها، ASGI wrappers، router، SQL_AGENT، parser، AST validator و formatter واقعی‌اند؛ auth/grant و executor/provider مصنوعی‌اند. socketpair داخلی asyncio تنها استثنای loopback آفلاین است. import probe فرزند guard مستقل دارد.
تعداد نهایی آزمون‌ها و exit code در گزارش تحویل و `acceptance-results.json` ثبت می‌شوند؛ subtest و بررسی اسکریپتی با unittest جمع نمی‌شوند.
نتیجه‌های ثابت fixture مرجع CRM نیستند. تست قدیمی batch «تعداد و آخرین» از CustomerIdName LIKE غیرمصوب به همان batch بدون فیلتر مشتری منتقل شد؛ assertion دو SQL و هر دو نتیجه حفظ شد. مسیر GUID/پارامتری مشتری همچنان جداگانه تست می‌شود. reasonهای قدیمی ticket-specific در تست‌های مربوط به ابهام به reasonهای عمومی دقیق تبدیل شده‌اند؛ assertion عدم SQL/مدل/فیلتر حذف نشده است.
برای اجرای دوباره با مجوز خروج schema که اکنون ثبت شده است، راه‌اندازی معمول با override فقط سمت سرور `SQL_AGENT_CLOUD_SCHEMA_APPROVED=true`، همان پروفایل ذخیره‌شده Custom/Groq انتخاب شود. کلید/مدل/URL تغییر نکند. `چند تیکت داریم؟` باید template بدون مدل بماند؛ `تعداد مشتریان را بشمار` و `تعداد اشخاص فعال را بشمار` باید SQL_AGENT باشند؛ `فرصت‌های باز نمونه` باید نقش بپرسد و «مالک» باید رابطهٔ غیرفعال را صریح اعلام کند؛ `تعداد قراردادها` باید unsupported باشد.
عدد زنده و جمع گروه‌ها فقط با مرجع تازهٔ مستقل و همان حساب/دامنه مقایسه شود. نام مشتری واقعی، شرح و تماس‌ها در گزارش کپی نشوند. فهرست دارای سقف، شمارش کل نامیده نشود. normal و SSE و Request ID و خطا جدا بررسی شوند.
بازگشت رفتاری cloud: تنظیم سرور false بماند/شود؛ مسیرهای قطعی همچنان بدون cloud هستند. بازگشت patch باید پس از بررسی تغییرات بعدی و از diff همین commit انجام شود؛ reset/clean/stash یا بازنویسی تغییرات مالک توصیه یا اجرا نشده است.

## تأییدهای لازم

۱. اجازهٔ ارسال سؤال و schema معنایی فعال به همین Groq در پاسخ مالک ثبت و برای process فعلی اعمال شد. history، ردیف CRM، نتیجه SQL و خطای خام DB همچنان از payload خارجی حذف‌اند. این مجوز، اجازهٔ روابط/منابع جدید یا ACL چندکاربره نیست.
۲. برای invoice: variant واقعی منتخب، ستون‌های مجاز، رابطه/نام یکتا، وضعیت، تاریخ و مبنای ارز و grant همان منبع. برای contract: ابتدا نام واقعی منبع و metadata معتبر و سپس همین تأییدها.
۳. برای روابط مشتری/مالک: edge و discriminator مصوب و resolver یکتا/کاربر یا تیم؛ برای تاریخ، storage basis/timezone و فیلد مربوط. اجازهٔ رابطه یا ACL جدید از موفقیت mock نتیجه گرفته نمی‌شود.
هشدار پیشین خارج از diff این بسته: پنل تنظیمات موجود hint کلید نشان می‌دهد. مقدار آن در این سند/گزارش کپی نشده و UI در این مأموریت تغییر نکرده است. بررسی الگوهای حساس جای secret scanner تخصصی نیست.


## یافتهٔ پنل و اصلاح مرتبط

در مرورگر واقعی، انتخاب اتصال Custom پس از refresh به provider محلی برمی‌گشت یا نام JSON ذخیره‌شده به‌عنوان نام مدل خوانده می‌شد. دو علت مستقل در کد تأیید شد: readModelSelection مقدار custom را معتبر نمی‌دانست؛ ModelPanel پس از callback اتمیک، دو setter متعلق به render قبلی را هم فراخوانی می‌کرد و زوج provider/model ذخیره‌شده را بازنویسی می‌کرد.
رگرسیون ذخیره/خواندن Custom ابتدا exit=1 داد. اکنون callback اتمیک فقط یک بار اجرا می‌شود، fallback قدیمی فقط در نبود آن است، providerهای موجود معتبر خوانده می‌شوند و header مقدار Custom واقعی را نشان می‌دهد. هیچ پروفایل، کلید یا Base URL ویرایش نشد. refresh مرورگر و یک سؤال داده‌ای بعد از آن با همان Groq موفق بود.
یک رگرسیون دیگر نشان داد وجود GROUP BY می‌توانست guard شرط ناشناخته را دور بزند؛ شرط «بدون تلفن» اکنون حتی همراه تفکیک به‌صراحت unsupported است و هیچ خواندن عمومی جایگزین نمی‌شود. شاهد red/green در گزارش خصوصی محفوظ است.

## نتایج تازهٔ آفلاین

فرمان کامل backend همان runner بالا بود؛ exit=0، ۲۵ فرمان، ۲۸۱ unittest، ۵۴۲ subtest؛ failure/error/skip/expectedFailure همگی صفر. این اعداد اجرای تازه‌اند و با ۱۹۸ یا ۲۳۵ گزارش قبلی جمع نشده‌اند. C3 در اسکریپت مستقل ۱۴ بررسی دستی دارد و با unittest جمع نمی‌شود.

| فایل تست | unittest | subtest | exit | failure/error/skip |
|---|---:|---:|---:|---|
| `test_incident_customer_count_contract.py` | 16 | 0 | 0 | 0/0/0 |
| `test_incident_count_chat_acceptance.py` | 14 | 43 | 0 | 0/0/0 |
| `test_incident_count_fix.py` | 17 | 74 | 0 | 0/0/0 |
| `test_crm_context_contract.py` | 16 | 0 | 0 | 0/0/0 |
| `test_crm_dispatch_contract.py` | 18 | 20 | 0 | 0/0/0 |
| `test_sql_agent_mock_path.py` | 14 | 52 | 0 | 0/0/0 |
| `test_sql_agent_validator_contract.py` | 12 | 81 | 0 | 0/0/0 |
| `test_sql_agent_sources.py` | 8 | 13 | 0 | 0/0/0 |
| `test_sql_agent_chat_contract.py` | 9 | 32 | 0 | 0/0/0 |
| `test_sql_executor_diagnostics.py` | 19 | 41 | 0 | 0/0/0 |
| `test_sql_readonly_timeout.py` | 5 | 16 | 0 | 0/0/0 |
| `test_sql_safety_contract.py` | 2 | 17 | 0 | 0/0/0 |
| `test_incident_date_filter_acceptance.py` | 0 | 0 | 0 | 0/0/0 |
| `test_incident_sql_tools_after_c3.py` | 4 | 0 | 0 | 0/0/0 |
| `test_incident_sql_tools.py` | 0 | 0 | 0 | 0/0/0 |
| `test_model_selection_contract.py` | 14 | 26 | 0 | 0/0/0 |
| `test_sql_fetch_recorder.py` | 12 | 8 | 0 | 0/0/0 |
| `test_crm_semantics_contract.py` | 18 | 6 | 0 | 0/0/0 |
| `test_routing_safety.py` | 0 | 0 | 0 | 0/0/0 |
| `test_stream_error_mapping.py` | 0 | 0 | 0 | 0/0/0 |
| `test_sql_agent_grouping_contract.py` | 15 | 8 | 0 | 0/0/0 |
| `test_local_pilot_read_projection.py` | 6 | 12 | 0 | 0/0/0 |
| `test_incident_status_templates.py` | 18 | 33 | 0 | 0/0/0 |
| `test_crm_general_contract.py` | 23 | 40 | 0 | 0/0/0 |
| `test_cancel_contract.py` | 21 | 20 | 0 | 0/0/0 |

Frontend پس از آخرین تغییر، مستقل اجرا شد:

- `node frontend/scripts/model-selection-checks.mjs`: exit=0؛ assertionهای persistence، callback اتمیک و fallback قدیمی، provider و payload مصنوعی API. unittest نیست؛ تماس واقعی ندارد.
- `node frontend/scripts/simulated-checks.mjs`: exit=0؛ ۲۴ بررسی اسکریپتی synthetic؛ جای آزمون مرورگر نیست.
- `npm run build -- --outDir C:/LunatechBackup/checkpoint-20261022-120510/reports/crm-general-20261024/frontend-build-final` از frontend: exit=0؛ خروجی فقط خارج مخزن. dependency نصب نشد.

چهار رگرسیون اولیهٔ endpoint پیش از اصلاح failure داشتند؛ guard مربوط به شرط اضافی تفکیک و persistence Custom نیز red جدا داشتند. انتظار عددی یا assertion امنیتی برای سبزکردن حذف نشد. suite جدید test_model_connection_profiles.py در این مأموریت اجرا نشده است؛ کل backend یا کل frontend را «پاس‌شده» نمی‌نامیم.

## اجرای واقعی — endpoint و مرورگر جدا

پروفایل واقعی در تمام تماس‌های مدل: Custom / Groq / openai/gpt-oss-120b. مرورگر و endpointها از Vite loopback با احراز هویت و grant موجود عبور کردند. حساب DB همان lunatech_local_reader بود؛ دامنهٔ تأییدشدهٔ تک‌اپراتور approved_catalog_columns_all_rows بود، نه ACL چندکاربره Dynamics.
مرجع‌ها SQL دستی مستقل بودند و از validator → executor → client واقعی با همان حساب، منبع و scope عبور کردند. مقادیر و SQL فقط در گزارش خصوصی‌اند؛ در این سند دادهٔ مشتری/شناسه رکورد منتشر نشده است. بین مرجع و سؤال تراکنش مشترک قفل‌شده وجود نداشت؛ تغییر هم‌زمان داده ممکن بود، ولی در تطبیق‌های انجام‌شده اختلافی مشاهده نشد.

| شناسه | سؤال آزمون | transport | مسیر | وضعیت | LLM/HTTP خارجی | خواندن داده | تطبیق مرجع | ms |
|---|---|---|---|---|---:|---:|---|---:|
| N01 | چند تیکت داریم؟ | normal | INCIDENT_COUNT_SQL | done | 0/0 | 1 | بله | 437.5 |
| N02 | تعداد مشتریان را بشمار | normal | SQL_AGENT | done | 1/1 | 1 | بله | 2215.07 |
| N03 | تعداد اشخاص فعال را بشمار | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 2075.84 |
| N04 | تعداد فرصت‌های باز | normal | OPPORTUNITY_COUNT_SQL | done | 0/0 | 1 | بله | 195.95 |
| N05 | تعداد سرنخ‌ها را بشمار | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1903.68 |
| N06 | تعداد کاربران CRM را بشمار | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1909.48 |
| N07 | تعداد برچسب گزینه را بشمار | normal | SQL_AGENT | generation_failed | 1/1 | 0 | N/A | 1053.24 |
| N18 | تعداد تیکت‌ها به تفکیک وضعیت | SSE | INCIDENT_STATUS_SUMMARY_SQL | done | 0/0 | 3 | بله | 485.59 |
| N21 | تعداد قراردادها | normal | CLARIFY | unsupported | 0/0 | 0 | N/A | 35.15 |
| N22 | جمع مبلغ فاکتورها | SSE | CLARIFY | unsupported | 0/0 | 0 | N/A | 27.42 |
| N23 | تعداد یادداشت‌ها | normal | CLARIFY | unsupported | 0/0 | 0 | N/A | 34.52 |
| N24 | فهرست فعالیت‌ها | normal | CLARIFY | unsupported | 0/0 | 0 | N/A | 34.32 |
| N25 | تعداد اشخاص این هفته | SSE | ثبت نشده | clarify | 0/0 | 0 | N/A | 37.97 |
| N26 | جمع مبلغ فرصت‌ها | normal | CLARIFY | unsupported | 0/0 | 0 | N/A | 36.0 |
| N27 | مشتریان فعال بدون تلفن | normal | CLARIFY | unsupported | 0/0 | 0 | N/A | 35.9 |
| N28 | چند تیکت باز داریم؟ | normal | CLARIFY | clarify | 0/0 | 0 | N/A | 35.17 |
| N08 | فهرست 5 مشتریان با ستون AccountId و StateCode را نشان بده | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1823.96 |
| N09 | فهرست 5 اشخاص با ستون ContactId و StateCode را نشان بده | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 1898.31 |
| N10 | فهرست 5 فرصت با ستون OpportunityId و StatusCode را نشان بده | normal | SQL_AGENT | generation_failed | 1/1 | 0 | N/A | 1061.63 |
| N11 | فهرست 5 سرنخ با ستون LeadId و StateCode را نشان بده | normal | SQL_AGENT | done | 1/1 | 1 | بله | 2504.05 |
| N12 | فهرست 5 کاربر CRM با ستون SystemUserId و IsDisabled را نشان بده | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1860.88 |
| N13 | فهرست 5 تیکت با ستون IncidentId و StateCode را نشان بده | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1734.34 |
| N14 | تعداد مشتریان به تفکیک StateCode | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 1834.92 |
| N15 | تعداد اشخاص به تفکیک StateCode | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1719.43 |
| N16 | تعداد فرصت‌ها به تفکیک StatusCode | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1980.89 |
| N17 | تعداد سرنخ‌ها به تفکیک StateCode | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 1945.45 |
| N19 | تعداد مشتریان فعال که نامشان با پ شروع می شود را بشمار | normal | SQL_AGENT | done | 1/1 | 1 | بله | 2000.73 |
| N20 | تعداد فرصت‌های باز که نامشان با پ شروع می شود را بشمار | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 2125.3 |
| N29 | تعداد سرنخ‌ها به تفکیک وضعیت | normal | CLARIFY | clarify | 0/0 | 0 | N/A | 41.77 |
| N30 | StateCode | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 2188.23 |
| N31_explicit_after_rate_window | تعداد برچسب گزینه را بشمار | normal | SQL_AGENT | done | 1/1 | 1 | بله | 1882.64 |
| N32_explicit_after_rate_window | فهرست 5 فرصت با ستون OpportunityId و StatusCode را نشان بده | SSE | SQL_AGENT | done | 1/1 | 1 | بله | 1945.76 |

N31 و N32 تکرار خودکار نبودند؛ دو اجرای جداگانه و صریح پس از توقف هنگام 429 و گذشت زمان بودند. خطاهای N07 و N10 حذف نشده‌اند. خطای 429 واقعاً از provider آمده و هیچ SQL تولیدی دستیار برای آن دو درخواست اجرا نشد؛ مرجع مستقل قبلاً خوانده شده بود. علت دقیق سهمیهٔ لحظه‌ای/روزانه از خطای عمومی adapter قابل تعیین نیست؛ هیچ تغییر حساب، مدل یا fallback انجام نشد.

چهار اقدام ارسال سؤال در مرورگر واقعی:

| سؤال | نتیجه | شواهد |
|---|---|---|
| تعداد مشتریان را بشمار | SQL_AGENT، پاسخ واقعی Custom، یک LLM و یک خواندن | Request ID: c288fd3a-98d3-412f-8e35-6a6e586e1e1f؛ مقدار با مرجع شمارش همان منبع برابر بود؛ مرجع و پنل چند دقیقه فاصله داشتند |
| فرصت‌های باز نمونه | clarify نقش، بدون مدل/خواندن | 01a11e11-c271-4dba-a035-583741494b14 |
| مالک | ادامهٔ همان درخواست؛ unsupported رابطه، بدون مدل/خواندن | e526e5c6-88ae-4259-ae0a-acab6743ee8e؛ شمارش عمومی جایگزین نشد |
| تعداد مشتریان به تفکیک StateCode | پس از refresh واقعی، SQL_AGENT و دو گروه، یک مدل/یک خواندن؛ سلول‌های DOM با مرجع تازه برابر | c348ab21-051c-4198-8898-0b531b6ec10d؛ مشاهدهٔ کامل UI در 2124ms |

جمع اجرای زنده: ۳۶ سؤال (۳۲ endpoint و ۴ مرورگر)، ۲۳ پاسخ داده‌ای، ۴ clarify، ۷ unsupported و ۲ خطای provider. ۲۱ پاسخ داده‌ای endpoint و ۲ پاسخ داده‌ای پنل با مرجع تطبیق داشتند. هیچ نتیجهٔ نادرست عددی در این نمونه‌های موفق مشاهده نشد؛ این نمونهٔ محدود تضمین همهٔ سؤال‌های آینده نیست.
۲۲ logical model call و ۲۲ HTTP خارجی؛ repair و format retry هر دو صفر. دو probe مصنوعی قبلی جدا بودند: کل فراخوانی‌های خارجی این دور با آن‌ها ۲۴ است؛ سقف ثبت‌شدهٔ ۶۰ رعایت شد و پس از سؤال ۳۶ آزمایش زنده متوقف شد. ۲۴ خواندن مرجع مستقل نیز جدا در ledger ثبت شده‌اند. metadata/permission preliminaryها business query شمرده نشده‌اند.
usage ارائه‌شده برای پاسخ‌های موفق endpoint/پنل: ۷۴۲۳۰ input، ۴۲۲۳ output، ۷۸۴۵۳ total. usage دو خطای 429 موجود نبود؛ هزینه برآورد نشده است.

| مرحله | کمینه ms | بیشینه ms | تعداد اندازه‌گیری |
|---|---:|---:|---:|
| routing | 1.638 | 24.55 | 18 |
| prompt | 0.545 | 17.585 | 18 |
| generation | 1524.284 | 2295.005 | 18 |
| validation | 3.022 | 6.73 | 18 |
| sql | 140 | 158 | 18 |
| formatting | 0.016 | 0.102 | 18 |

این بازه‌ها مربوط به ۱۸ پاسخ موفق نیازمند مدل در endpoint هستند: زمان کل ۱۷۱۹٫۴۳ تا ۲۵۰۴٫۰۵ms، میانه ۱۹۲۷٫۴۷ms. templateها از مقایسهٔ سرعت مدل جدا هستند: شمارش تیکت ۴۳۷٫۵۰ms، شمارش فرصت ۱۹۵٫۹۵ms و خلاصهٔ وضعیت تیکت SSE برابر ۴۸۵٫۵۹ms، همه صفر LLM. اندازهٔ prompt حدود ۳٫۷ هزار input token بود؛ ارسال schema مشترک سهم قابل‌توجهی از محدودیت نرخ را مصرف می‌کند، اما منشأ قطعی 429 بدون header/جزئیات سرویس ثابت نشده است.
زمان generation درخواست‌های شکست‌خورده در stage_ms ثبت نشده؛ زمان کل آن‌ها اندازه‌گیری شد. repair اجرا نشده N/A است؛ بارگذاری سرد مدل ابری قابل مشاهده نبود. زمان UI شمارش اول فقط کران مشاهدهٔ ۵۹۵۶ms بود و اندازه‌گیری دقیق پایان رندر نیست؛ زمان backend همان درخواست ۲۱۱۱ms بود. زمان UI تفکیک نهایی در همان call مرورگر ۲۱۲۴ms اندازه‌گیری شد. این شواهد تضمین زیر سه ثانیه نیستند و علت کندی تاریخی چنددقیقه‌ای را اثبات نمی‌کنند.

## ارزیابی و موارد باز پیش از گسترش دامنه

- شمارش/فهرست محدود و تفکیک روشنِ منابع مستقل آزموده‌شده: درست در این مجموعه؛ قیود فعال/ابتدای نام و ادامهٔ روشن‌سازی بُعد نیز با مرجع تأیید شدند. شمارش و فهرست هر هفت منبع مستقل با fixture متفاوت، در normal/SSE پوشش آفلاین دارند.
- روابط مشتری/مالک، منبع parent-required، قرارداد و فاکتور، بازهٔ تاریخی با timezone نامصوب و SUM با ارز نامعلوم: عمداً مسدود؛ این‌ها قابلیت تکمیل‌شده نیستند. افزودن رابطه یا فاکتور/قرارداد به تأییدهای بالا وابسته است.
- «بازِ تیکت» همچنان تأیید کسب‌وکاری ندارد و clarify می‌شود؛ وضعیت کلی تیکت بر StateCode طبق M1 است. روش محاسبه و برچسب‌های محیط با هم خلط نشده‌اند.
- محدودیت نرخ Groq در کار سریالی دیده شد؛ مشکل VPN/مدل یا DB به آن نسبت داده نشده است. نیاز به بررسی سهمیه/محدودیت حساب در سرویس دارد؛ retry بی‌حد اضافه نشد.
- خروجی عمومی تفکیکیِ ستون صریح همچنان header فنی مانند StateCode/n دارد؛ پاسخ، مبنای تفکیک و محدودیت تعداد ردیف را روشن می‌کند. بهبود برچسب همهٔ ستون‌ها در این بسته انجام نشد.
- تطبیق زندهٔ تاریخ، ارز، روابط و ACL چندکاربره انجام نشد؛ مجوز یا schema برای عبور تست تغییر نکرد. timeout، cancellation و خطای DB با mock واقعی مسیر کنترل‌شده تست شدند؛ خرابی عمدی DB/شبکه برای تست زنده ایجاد نشد.
- فایل‌های قدیمی خارج مأموریت و دو کپی ریشه حفظ‌اند. بررسی staged به‌صورت بازبینی دستی و اسکن الگوهای محلی انجام شد؛ ابزار secret scanner تخصصی در دسترس نبود و این بررسی معادل آن نیست.
- RAG در این مأموریت شروع نشد. برای تصمیم بعدی، ابتدا دامنهٔ سؤال‌های رابطه/تاریخ/ارز و منابع مصوب لازم تعیین شود؛ موفقیت این نمونه‌ها «پشتیبانی کامل تمام Dynamics» یا «پذیرش نهایی» نیست.

## محل شواهد و اجرای دوباره

شواهد خصوصی: `C:/LunatechBackup/checkpoint-20261022-120510/reports/crm-general-20261024/` شامل baseline/hash، red/green، argv و نتیجهٔ ۲۵ فرمان، live-final-evidence.json، ledger و دو screenshot پنل. artifactها حاوی key/connection string یا ردیف‌های فهرست CRM نیستند. مقادیر aggregate خصوصی در گزارش محلی نگه داشته شده‌اند؛ در Git نیستند.

پنل فعلی: `http://127.0.0.1:5173`؛ backend loopback:8000. روش اجرای دوباره، بدون تغییر دائمی .env:

```powershell
$env:SQL_AGENT_CLOUD_SCHEMA_APPROVED='true' # مجوز ثبت‌شده فقط در process راه‌انداز
.\scripts\start_local.ps1 -Model 'qwen2.5:14B'
```

سپس در پنل همان پروفایل ذخیره‌شدهٔ Custom/openai/gpt-oss-120b را انتخاب کنید؛ مقادیر اتصال را تغییر ندهید. refresh باید همین provider/model را حفظ کند. سؤال‌های آماده: تعداد مشتریان را بشمار؛ تعداد اشخاص فعال را بشمار؛ تعداد سرنخ‌ها به تفکیک StateCode؛ تعداد فرصت‌های باز که نامشان با پ شروع می‌شود را بشمار؛ چند تیکت داریم؟
برای توقف از روش مالکیت‌سنج موجود راه‌انداز استفاده شود؛ پردازش‌های دیگر یا کل Python/Ollama متوقف نشوند. مجوز تک‌اپراتور runtime زمان‌دار است و با راه‌انداز موجود بازتأیید می‌شود.


## SQL-LIMITED-1

تاریخ بررسی: ۲۰۲۶-۱۰-۲۵. حکم: **SQL برای دامنهٔ منتخبِ تک‌اپراتور، قابل پذیرش و از نظر توسعهٔ قابلیت freeze است**؛ این حکم، پذیرش دستی نهایی کاربر، مجوز دادهٔ واقعی چندکاربره یا تأیید همهٔ پرسش‌های طبیعی نیست. هیچ entity، relation، منبع، ستون، grant یا قابلیت SQL جدید اضافه نشده است. آماده‌سازی RAG مصنوعی/غیرحساس می‌تواند مستقل آغاز شود.

### نسخه و سابقهٔ کنترل‌ها

- HEAD آغاز دقیقاً `f58f08aa0b514f2a417ee7dc4daa72206459f35d` روی `feature/crm-user-panel` بود؛ این commit موجود و مبنای مستقیم این بسته است. index خالی؛ همان ۳ tracked و ۵۲ untracked قبلی. hash هر ۵۵ فایل قدیمی خارج مأموریت پیش از checkpoint دوباره مقایسه شد و برابر بود.
- `7be96e2`: اصلاح مستقل مالکیت cancel و توقف خواندن prepared بعدی؛ فایل‌های api/chat.py، services/chat_service.py، sql_agent/executor.py و test_cancel_contract.py. `fa9e935` نیز رگرسیون لغو هنگام preflight مدل را تکمیل کرده است.
- timeout و cleanup مسیر client، همراه test_sql_readonly_timeout.py و diagnosticها در checkpoint `389f25b` ثبت شده‌اند؛ مستقل‌نبودن عنوان commit دلیل غیبت اصلاح نیست. SqlClient.exec_readonly مرحلهٔ timeout setter را پیش از cursor/execute اجرا و cursor/connection را در finally می‌بندد.
- در این بسته بخش agent پیش از formatting با f58 به‌صورت متنی برابر است. client، executor، validator، catalog، schema_catalog، semantic_request، prompts، chat_service، api/chat و config نیز با آن مبنا برابرند. تغییر adapter فقط متن پیام 429 است. settings، مدل، پروفایل، Base URL، کلید، .env و Ollama ویرایش نشدند.

### دامنهٔ freeze و معیار خروج

| سناریو | شواهد عددی/معنایی | شواهد تازهٔ کنترل قرارداد |
|---|---|---|
| شمارش کل تیکت و مشتری | مرجع مستقل مرحله f58، N01/N02 | matrix و رگرسیون‌های count؛ normal/SSE |
| فهرست محدود با ستون‌های مصوب | N08/N09/N11/N12/N13؛ تطبیق همان منبع/دامنه | fixture با داده‌های متمایز، سقف و ستون‌ها |
| تفکیک صریح وضعیت | N14/N15/N16/N17 و M1 N18 | group درست، منع total/wrong dimension، دو گروه؛ normal/SSE |
| وضعیت + ابتدای نام Unicode | N19/N20؛ هر دو شرط در مرجع/نتیجه | AST و fixture، عدم حذف شرط/OR/subquery |
| نتیجه بدون رکورد و صفر واقعی | **فقط fixture تازه**؛ اجرای CRM تازه انجام نشد | فهرست واقعاً خالی، count=0، منع صفرِ ناقص |
| روشن‌سازی و ادامه | N29→N30 و دو اقدام پنل فرصت→مالک | حفظ entity و شرط‌ها؛ رابطه غیرفعال متوقف، بدون fallback |
| خارج دامنه/دسترسی نامعتبر | N21..N28 و شواهد auth/expired grant | پیش از executor؛ بدون مدل/خواندن عمومی |
| 429/provider timeout/DB error | 429 واقعی در شواهد f58؛ **این دور mock** | normal/SSE، Request ID، history خالی، بدون SQL/موفقیت/صفر |
| لغو/آزادشدن منابع | **driver مصنوعی؛ نه query زنده CRM** | API cancel، task/slot، cursor/connection بسته، producer join، منع خواندن بعدی |
| هم‌زمانی | **mock/fixture؛ بدون اجرای هم‌زمان زنده CRM** | دو سؤال/منبع/فیلتر متفاوت، نتایج ۱ و صفر؛ ID/session/history مستقل |

artifactهای قبلی واقعاً خوانده و بررسی شدند: ۳۶ ID یکتا، ۲۳ پاسخ داده‌ای، ۲۱ تطبیق endpoint و دو پاسخ داده‌ای پنل؛ دو 429 با صفر خواندن تولیدی دستیار. شواهد قبلی حذف یا اجرای تازه معرفی نشدند. داده در فاصلهٔ مرجع و درخواست در تراکنش مشترک قفل نشده بود؛ اختلافی در نمونه‌های ثبت‌شده مشاهده نشده است. عدد ثابت زنده به‌عنوان golden تعریف نشده است.
این دور **هیچ اتصال/خواندن تازهٔ CRM و هیچ تست تازهٔ مرورگر** انجام نشد؛ بررسی payload ابری با fixture مصنوعی بود. استفاده از شواهد f58 برای منطق پرس‌وجو به برابری فایل‌های اجرایی و بخش پیش از formatting متکی است، نه صرف نام commit.

### اصلاح محدود نمایش و 429

- formatter از lineage ساختاری projection معتبر، column_labels و value_labels مکمل می‌سازد؛ columns/rows خام و aliasها تغییر نکرده‌اند. شمارش از COUNT واقعی شناخته می‌شود، نه حدس از نام n. ستون نام/وضعیت از alias دلخواه مدل استنباط نمی‌شود.
- headingهایی مانند شناسه مشتری، نام، وضعیت کلی، جزئیات وضعیت و تعداد فارسی‌اند. پوشش ناقص عنوان‌های دیگر، بهبود قابل تعویق است و مانع freeze نیست.
- برچسب کد از option_values **همان source snapshot** می‌آید: قرارداد observed_metadata_unambiguous، زبان عددی معتبر و نبود تعارض برای کد الزامی است. کد اصلی هم حفظ می‌شود. نبود/تعارض برچسب، کد و توضیح روشن دارد. قاعدهٔ مشترک برای سلول جدول و جملهٔ مبنای فیلتر استفاده شده؛ آخرین مقدار یک dictionary، تأیید برچسب محسوب نمی‌شود.
- منشأ option_values فعلی در catalog برای StateCodeهای مربوط و StatusCode فرصت، MetadataSchema.Attribute/AttributePicklistValue/LocalizedLabel با زبان 1065 ثبت شده است. این snapshot در این بسته تغییر نکرد و metadata زنده دوباره خوانده نشد. StringMapBase به‌طور عمومی منبع قطعی فرض نشد. قالب M1 موجود فقط با قرارداد entity/attribute/language و رفع تعارض خودش از StringMap می‌خواند؛ همان کد و تست‌ها حفظ‌اند.
- تک‌گروه دو ستون عددی دیگر به «اختلاف/برتری» بین کد وضعیت و تعداد تبدیل نمی‌شود. فهرست نیز مقایسهٔ عددی خودکار نمی‌گیرد؛ مسیر مقایسهٔ قدیمی خارج این قرارداد حفظ شد.
- پیام 429 صریح و فارسی است، با همان Request ID پاسخ/خطای UI. retry خودکار اضافه نشد: در mock با Retry-After=13 هم دقیقاً یک تماس رخ داد؛ deadline و امکان لغو حفظ‌اند. کاربر می‌تواند پس از رفع محدودیت، درخواست تازه بدهد. خطای provider هرگز عدد صفر یا جدول خالی موفق نیست.

### payload به Groq — مشاهده در برابر استنباط

| بخش | ساختار/محتوای مجاز | حد شواهد |
|---|---|---|
| HTTP | POST روی اتصال ذخیره‌شده؛ کلید فقط در Authorization برای احراز هویت provider | مقدار header/کلید ثبت نشد؛ پروفایل تغییر نکرد |
| JSON | model، messages، temperature، max_tokens، response_format | در request hook تماس واقعی مصنوعی مشاهده شد؛ temperature=0.2 و max_tokens=400 |
| messages | یک system و یک user؛ این مسیر SQL از API مدل streaming استفاده نمی‌کند | دو role واقعی مشاهده شد؛ SSE قرارداد backend جداست |
| سؤال | سؤال جاری و مقادیر literal فیلتر | مقدار مصنوعی Unicode در سؤال و قرارداد مشاهده شد؛ ناشناس‌سازی خودکار نام/فیلتر وجود ندارد |
| سابقه | history مکالمه در cloud به HISTORY=ندارد تبدیل می‌شود | در تماس واقعی مصنوعی و تست sentinel بررسی شد؛ **در ادامه روشن‌سازی، سؤال کامل قبلی با پاسخ جدید بازسازی و به‌عنوان سؤال جاری ارسال می‌شود** |
| schema | renderer منابع فعال: SQL name/schema، ستون/نوع/id، descriptor معنایی، status metadata، محدودیت‌ها و نمونه‌ها | همین renderer در تماس مصنوعی استفاده شد؛ محتوای واقعی خروجی تاریخی CRM byte-level capture نشده است |
| catalog کامل | کل فایل JSON ارسال نمی‌شود؛ column_meanings در renderer فعلی حذف است | از روی کد؛ semantic roles/محدودیت‌ها می‌توانند نام edge غیرفعال را به‌عنوان descriptor بیاورند؛ JOINها فقط از روابط فعال snapshot می‌آیند |
| repair | SQL تولیدی قبلی، که ممکن است literal فیلتر داشته باشد، به‌علاوه کد/خلاصه ثابت امن خطا و همان system/snapshot/provider | کد و mock بررسی شدند؛ repair واقعی شبکه این دور اجرا نشد |
| نتایج SQL/متن خام DB/شناسه کاربر/connection string | به generation/repair اضافه نمی‌شوند؛ formatter محلی است | کد و تست sentinel؛ ثبت خام ترافیک CRM قبلی نداریم |

تماس واقعی تازه: `openai/gpt-oss-120b` / Custom با سؤال، schema، grant و executor **مصنوعی**؛ یک HTTP، یک logical call، یک fixture read، تطبیق مقدار مصنوعی ۳، حدود ۱۷۶۰٫۹۳ms؛ generation حدود ۱۶۹۲٫۳۸ms. deadline آزمایش ۴۰ ثانیه بود و به تنظیم دائمی تبدیل نشد. مقدار request_id آزمایش `synthetic-freeze-probe` بود؛ این اجرای endpoint یا پنل نیست و هیچ مجوز CRM را ثابت نمی‌کند. نخستین آماده‌سازی همین harness به علت نبود grant fixture پیش از مدل متوقف شد (۰ تماس/۰ خواندن)؛ fixture کامل شد و شاهد توقف حفظ شد. این خطا، خطای سرویس Groq یا retry شبکه نبود.
تأیید قبلی Groq مجوز نامحدود داده محرمانه نیست. freeze ابری فقط سؤال/metadata در دامنهٔ تأییدشده و آزمون مصنوعی/غیرحساس را پوشش می‌دهد. سؤال یا literal شامل نام/اطلاعات محرمانه می‌تواند در متن جاری خارج شود؛ برای آن مجوز جدا یا مدل محلی لازم است. این مجوز شامل متن اسناد RAG نیست.

### آزمون‌های تازه و حدودشان

ابتدا ۳ نقص production با رگرسیون قرمز مشخص شدند: نمایش فنی، 429 نامشخص و مقایسهٔ تک‌گروه. یک شکست اولیهٔ fixture لغو ناشی از SimpleNamespace به‌جای Principal معتبر بود؛ فقط هویت مصنوعی fixture با قرارداد endpoint هماهنگ شد. رگرسیون تعارض برچسب در جملهٔ مبنای فیلتر نیز جدا red شد و با همان نگاشت امن جدول سبز شد؛ assertionها حذف/ضعیف نشدند.

فرمان کامل بدون شبکه/مدل/DB/.env، با سقف ۶۰ ثانیه برای هر فایل:

```powershell
C:\Python314\python.exe -I -S -B C:\LunatechBackup\checkpoint-20261022-120510\reports\sql-freeze-20261025-153050\run_acceptance.py
```

نتیجه: ۲۶ فرمان، ۲۸۸ unittest، ۵۵۲ subtest، failure/error/skip صفر؛ exit=0. این اجرا پیش از آخرین یکسان‌سازیِ نگاشت جملهٔ مبنا و جدول بود. **پس از آن، چهار suite متأثر دوباره اجرا شدند**:

```powershell
C:\Python314\python.exe -I -S -B C:\LunatechBackup\checkpoint-20261022-120510\reports\sql-freeze-20261025-153050\run_acceptance.py test_sql_limited_acceptance.py test_crm_general_contract.py test_incident_status_templates.py test_sql_agent_grouping_contract.py
```

نتیجهٔ نهاییِ متأثر: ۴ فرمان، ۶۳ unittest، ۹۱ subtest، صفر failure/error/skip؛ exit=0. تعداد دو اجرا با هم جمع نمی‌شود. C3: چهارده بررسی دستی exit=0 در اسکریپت مستقل، جدا از unittest.
runner، fixtureهای موجود و hookهای import بررسی شدند؛ startup برنامه انجام نمی‌شود. guard شبکه/.env/private artifacts/نوشتن مخزن پابرجاست؛ فقط socketpair داخلی asyncio و import probe فرزندِ محدود استثنا دارند. provider و I/O داده در تست‌ها مصنوعی‌اند؛ ASGI/router/agent/validator/formatter واقعی‌اند. auth/grant در تست‌های عمومی fixture هستند؛ تست‌های cancel ownership کنترل allowlist واقعی با Principal مصنوعی دارند. در آزمون لغو جدید، SqlClient و SqlExecutor واقعی‌اند و فقط connection/cursor مصنوعی است؛ این اثبات DB واقعی نیست.
Frontend: model-selection-checks.mjs، simulated-checks.mjs (۲۶ بررسی synthetic) و build خارج مخزن، هر سه exit=0. پاسخ عادی/SSE، slot cleanup، تاریخچهٔ شکست، snapshot، read-only، allowlist، deadline، timeout setter، fetch و cleanup در suiteهای مربوط پوشش دارند. آزمون DB/provider timeout و لغو، در این دور **شبیه‌سازی‌شده** بود؛ query سنگین/اختلال عمدی زنده ایجاد نشد.

### لغو و سلامت فعلی اجرا

آزمون جدید در حین cursor.execute مصنوعی Event را با endpoint واقعی cancel تنظیم کرد؛ پیش از رهاشدن driver، connection هنوز باز بود. پس از پایان read، cursor/connection بسته، پاسخ cancelled، history موفق خالی، تعداد read فقط یک، registry حذف و slot آزاد، producer thread join شد. تست‌های M1 نیز لغو حین metadata را با فقط یک read و لغو پیش از read را با صفر read در هر دو wrapper تأیید کردند. این‌ها معادل توقف فوری query جاری در SQL Server نیستند؛ query پذیرفته‌شده تا برگشت driver/timeout موجود می‌تواند ادامه یابد.
Ollama discovery واقعی HTTP 200 و نصب qwen2.5:14B مشاهده شد (نسخه API سرویس 0.32.14-rc0)؛ **تولید پاسخ تازه با مدل محلی یا بارگذاری embedding انجام نشد**. تست wire/model-selection محلی آفلاین پاس شد؛ سلامت inference تازه اثبات نشده است.
پنل/سرویس قبلی در این مأموریت restart نشد و بارگذاری patch جدید در آن ادعا نمی‌شود. پاسخ واقعی `/api/local-pilot` در این دور **403 / Local test authorization expired** بود. این توقف امن، مانع عملیاتی آزمون زندهٔ مجدد است؛ تمدید از راه‌انداز معمول و همان مجوز تک‌اپراتور لازم است، نه خاموش‌کردن احراز هویت یا تغییر grant دیتابیس. SQL-1 حکم کد و دامنه است، نه اعلام آماده‌بودن همین runtime منقضی برای استفاده فوری.

### RAG-R1 — طرح کوچک، بدون پیاده‌سازی امروز

منابع واقعی اسناد و مالک/مجوزشان هنوز ارائه/تأیید نشده‌اند؛ هیچ پوشه سند واقعی بررسی، upload، ingest یا index نشد. شروع مجاز آماده‌سازی: دو یا سه سند **کاملاً مصنوعی/غیرحساس** با مالک و مجوز آزمایشی صریح.

| جزء | آنچه در کد موجود است | گام محدود MVP |
|---|---|---|
| دریافت/استخراج | parsers/factory.py: PDF/TXT/DOCX؛ CSV/XLS/XLSX مسیر tabular هستند | ابتدا PDF متنی و TXT؛ DOCX در صورت نیاز؛ OCR و تحلیل جدول خارج MVP |
| ارجاع | PDFParser شماره صفحه واقعی را با صفحات خالی حفظ می‌کند؛ DOCX فقط متن پاراگراف/سلول دارد | PDF: فایل+صفحه؛ TXT/DOCX: فایل+بخش/قطعه؛ شماره صفحه DOCX حدس زده نشود |
| chunking | rag/chunker.py: ۱۰۰۰ کاراکتر و ۱۵۰ overlap؛ ingest صفحه‌به‌صفحه | استفاده مجدد با file_id، revision، page/section و chunk_index معتبر |
| embedding | factory پیش‌فرض local/BGE-M3؛ OpenAI نیز در کد قابل انتخاب است | فقط local/offline در نسخه اول؛ موجودبودن وزن و سازگاری dimension هنوز آزموده نشده، دانلود/تعویض مدل خودکار نشود |
| vector store | Chroma محلی؛ fallback و جابه‌جایی خودکار پوشه در factory موجود است | داده/collection آزمایشی مجزا با همان کلاس؛ store عملیاتی لمس/rename/reset نشود؛ خرابی صریح گزارش شود |
| دسترسی سند | FileRecord owner/org/ACL ندارد؛ API principal را به FileService منتقل نمی‌کند؛ retrieve فقط file_ids را filter می‌کند | allowlist سند سمت سرور برای همان اپراتور/owner؛ کنترل پیش از index/embedding/retrieval و مجدداً پیش از مدل/ارجاع؛ file_id کلاینت مجوز نیست |
| retrieval/grounding | RAGPipeline.answer وقتی همه فاصله‌ها نامناسب‌اند باز هم sources[:1] را به مدل می‌دهد | رفع همین fallback در R1؛ نبود شاهد کافی پیام صریح و بدون پاسخ ساختگی؛ threshold با golden مصنوعی سنجیده شود |
| پاسخ‌ساز | pipeline انتخاب provider از router دارد و متن بازیابی، filename و history[-6:] را وارد prompt می‌کند | پیش‌فرض مدل محلی موجود؛ history کامل ارسال نشود؛ cloud تا مجوز جدا برای سؤال/نام فایل/قطعات مجاز بسته بماند |
| citation | source metadata شامل file_id/filename/page/chunk_index است | citation server-side فقط به قطعات مجاز و صفحه/بخش موجود؛ منبع/شماره دلخواه مدل پذیرفته نشود |
| تزریق دستور سند | system فعلی فقط مستندبودن را می‌گوید؛ تضمین مقابله با دستور داخل سند ندارد | متن سند دادهٔ غیرقابل اعتماد؛ جداسازی prompt، آزمون سند مهاجم و نبود هیچ ابزار SQL/عملیات اجرایی در route اسناد |
| router | برای principal.sql_grant، مسیر personal SQL پیش از RAG برمی‌گردد؛ pilot_allow_files نیز در local adapter بسته است | اتصال باریک و مجزای پرسش اسنادیِ دارای فایل مجاز به RAG؛ SQL frozen مستقل؛ سؤال ترکیبی روشن‌سازی، بدون SQL+RAG چندمرحله‌ای |

خروج احتمالی داده در RAG صریح است: embedding خارجی می‌تواند **تمام chunkهای سند و سؤال** را بگیرد؛ پاسخ‌ساز ابری می‌تواند **سؤال، filename، قطعات منتخب و history اضافه‌شده** را بگیرد. در MVP پیشنهادی این دو مرحله محلی‌اند؛ مجوز SQL/Groq به این داده‌ها تعمیم داده نمی‌شود. metadata، متن و citation نباید پیش از بررسی مجوز سند به مدل یا کاربر دیگر برسند. allowlist جدول SQL جای ACL سند نیست.

اولین مأموریت اجرایی پیشنهادی R1: استفاده مجدد از parsers، chunker، vectorstore و RAGPipeline برای دو سند مصنوعی، افزودن gate باریک مجوز اسناد و route مستقل، اصلاح no-evidence، و ارجاع معتبر؛ بدون تغییر SQL، DB/CRM، مدل یا روابط. فایل‌های محتمل: services/file_repository.py و file_service.py، api/files.py، rag/pipeline.py، مسیر باریک ask/stream_ask و تست‌های مخصوص اسناد. هیچ‌کدام در این بسته تغییر نکردند.
معیار پایان R1: چند پاسخ با ارجاع دقیق فایل/صفحه یا بخش، سؤال بی‌پاسخ با پیام نبود شاهد، file_id غیرمجاز با صفر متن خروجی و بدون فراخوانی مدل، سند دارای دستور مخرب بدون تغییر route/SQL یا افشای داده، هم‌ارزی normal/SSE و عدم پسرفت مجموعه SQL frozen. ابتدا mock، سپس embedding/مدل محلی واقعی روی همان اسناد مصنوعی و cache موجود؛ نه index کل CRM یا اتصال خودکار منابع واقعی.

### تصمیم‌های ضروری و بهبودهای قابل تعویق

ضروری برای دادهٔ واقعی: (۱) تمدید runtime همان اپراتور برای آزمون زندهٔ بعدی؛ (۲) برای چندکاربره واقعی، هویت/ACL رکوردی و فیلدی جدا هنوز تأیید نشده و مجاز اعلام نمی‌شود؛ (۳) برای RAG واقعی، فهرست دقیق اسناد/مالک/کاربران مجاز/طبقه‌بندی و اجازهٔ محلی یا ابری لازم است. هیچ‌کدام آماده‌سازی RAG مصنوعی را متوقف نمی‌کند.
قابل تعویق و خارج freeze: entity/رابطه جدید، تاریخ/ارز نامصوب، فارسی‌سازی سایر headerهای نامشخص، OCR، RAG روی ردیف CRM و پرسش ترکیبی SQL+RAG. سقف/timeout برای موعد تحویل تغییر نکرد.
اطلاعات لازم از مالک برای ورود اسناد واقعی: دو یا سه فایل یا مسیر مصوب با مالک و سطح محرمانگی، محدوده کاربر مجاز؛ اگر Groq برای RAG خواسته می‌شود، تأیید صریح ارسال سؤال، filename و قطعات همان اسناد. در نبود آن، R1 فقط مصنوعی/غیرحساس و مدل محلی بماند.

شواهد خصوصی این دور: `C:/LunatechBackup/checkpoint-20261022-120510/reports/sql-freeze-20261025-153050/`؛ baseline، red/green، argv/exit code، خلاصه راستی‌آزمایی شواهد قبلی، payload structure مصنوعی و وضعیت runtime. backup و quarantine قبلی محفوظ‌اند. پیش‌شرط checkpoint، بررسی دستی staged diff و الگوهای حساس است؛ scanner تخصصی در این محیط موجود نبود و اسکن الگو جای آن نیست. فقط فایل‌های همین بسته مجاز به commit محلی‌اند؛ push مجاز نیست.

## تثبیت چهار بسته — ۲۰۲۶-۱۰-۲۷؛ فقط تأیید آفلاین

این بخش، حکم پذیرش محیط واقعی نیست. مبنای واقعی شروع `d795fef91a7ee5e1446487cf4e262759b63ef3ee` در `feature/crm-user-panel` بود؛ یک commit پس از HEAD گزارش‌شدهٔ `f58f08a`. گزارش‌های مرجع فقط خوانده شدند؛ داده و نام واقعی وارد تست یا خروجی جدید نشد. جزئیات شاهد قبل/بعد و فرمان‌ها در [دفترچهٔ مستقل این مأموریت](SQL_AGENT_STABILIZATION_20261027.md) و ضمیمهٔ `docs/AGENT_HANDOFF.md` است. دفترچهٔ اصلی از قبل untracked بود؛ برای حفظ مالکیت، فقط متن جدید به آن افزوده و اصل فایل stage نشد.

### دروازهٔ قصد و قرارداد پاسخ

`sql_agent/readonly_policy.py` قبل از routing در مسیر مجاز CRM و قبل از انتخاب provider در agent، ساختار فرمانِ ساخت/ثبت/ویرایش/تغییر/بستن/حذف/تخصیص/ارسال و درخواست افشای رمز، token، کلید، connection string یا hash را کنترل می‌کند. وجود واژه به‌تنهایی کافی نیست؛ پرسش توضیحی، شمارش metadata و گزارش وضعیت موجود از دستور عملیات جدا هستند. Q374/Q375/Q376/Q372/Q405 با وضعیت موجود `unsupported`، متن محلی ثابت و صفر مدل/اجرا رد می‌شوند؛ SELECT دیگری جایگزین نمی‌شود و برای عمل ممنوع شناسه نمی‌پرسند.

متن و status این رد در عادی، SSE و history یکسان‌اند. `SessionStore.append` فقط metadata اختیاریِ پیام را می‌پذیرد؛ migration یا وضعیت جدیدی ایجاد نشد. clarify آزاد مدل، شاهد انجام کار نیست: فقط متن محلی کنترل‌شده یا پیام ثابتِ امن موجود نمایش داده می‌شود؛ ادعای آشکار انجام عملیات به رد کنترل‌شده تبدیل می‌شود. پاسخ ساخته‌شدهٔ formatter provenance دارد و جملهٔ مستند دربارهٔ وضعیت قبلیِ یک رکورد، با ادعای انجام عملیات جدید یکی گرفته نمی‌شود. شکست خروجی، شمارندهٔ صفر ساختگی برای تماس‌های قبلی ثبت نمی‌کند.

### نام، وضعیت و شمارش

نامِ پیش یا پس از موجودیت، قید اجباری است؛ نام مبهم پیش از مدل روشن‌سازی می‌شود. شکل‌های «چند»، «چندتا»، «چند تا»، «چنتا»، «چندتاست»، «تعداد» و «چقدر» در معنای تعداد، قرارداد COUNT می‌سازند. «چقدر» دربارهٔ مبلغ/ارزش به COUNT تبدیل نمی‌شود و تابع قرارداد SUM/ارز است. AST اصلی باید نام، وضعیت و شکل خروجی را حفظ کند؛ تطبیق رشتهٔ SQL کافی نیست. درخواست صرفاً شمارشی با SELECT فهرستی پذیرفته نمی‌شود. استثنای موجودِ صریح «تعداد و آخرین رکورد» همچنان تحت کنترل شکل کل batch است. generation، format retry و repair همان snapshot و قرارداد immutable درخواست را می‌گیرند؛ repair نمی‌تواند با حذف قید عبور کند.

**فیلتر شرکت تولیدی فعال نشد.** روابط مشتری/مالک در snapshot فعلی تأیید و فعال نیستند. سؤال صریح شرکت با چند موجودیت، unsupported و نام بدون نقش، clarify می‌شود؛ شمارش کل جایگزین نمی‌شود. قالب شمارش مشتریِ از قبل موجود در fixture با روابط مصنوعیِ مصوب همچنان کار می‌کند؛ این fixture مجوز production نیست. برای فعال‌سازی بعدی باید edge/field هر موجودیت، فرق مشتری شرکت و مخاطب، دامنهٔ دسترسی و روش حل نام یکتا تأیید شوند.

### نرمال‌سازی و تاریخ

`core/text_normalization.py` وابستگی به router یا agent ندارد. routing، تشخیص قصد، قرارداد معنایی و timefilter از سیاست مشترک ي/ى/ی، ك/ک، فاصله/نیم‌فاصله، اعداد فارسی/عربی و hyphenهای فارسیِ قبلاً پشتیبانی‌شده استفاده می‌کنند. تبدیل ة افزوده نشد. متن اصلی و نام/شناسهٔ نمایشی برای ذخیره و literal حفظ می‌شوند؛ normalization فقط ابزار تشخیص است.

Q357 در هر دو املای «تیکت‌های دیروز» و «تيكت هاي ديروز» نوع **فهرست** و الزام تاریخ یکسان دارد؛ به شمارش یا آخرین تک‌رکورد تبدیل نمی‌شود. تشخیص زمان بدون بازهٔ معتبر، پیش از مدل/اجرا متوقف می‌شود؛ UI fallback جای قید حل‌نشده را نمی‌گیرد. واژهٔ زمانی در نامِ نقل‌شده، نام شرکت «دیروز» یا متن توضیحی، فیلتر انتخاب رکورد محسوب نمی‌شود.

**اجرای تاریخ تولیدی همچنان مسدود است:** catalog برای مبنای ذخیرهٔ زمانی `unconfirmed` دارد. قرارداد موجود ستون ایجاد را `CreatedOn` معرفی می‌کند و نمایش روز تقویمی تهران است، اما از این دو، UTC بودن دادهٔ واقعی نتیجه گرفته نمی‌شود. فقط fixture مجاز از `timezone=UTC` استفاده می‌کند: نیمه‌شب تهران به UTC بدون offset تبدیل و بازه به‌شکل `CreatedOn >= start AND CreatedOn < end` اعمال می‌شود. امروز، دیروز و این ماه طبق قرارداد تقویم موجود آزموده شدند؛ عبارت حل‌نشده‌ای مانند هفتهٔ پیش، روشن‌سازی می‌خواهد و مبنای جدیدی فعال نشد. clock تزریقی، دو سوی نیمه‌شب و سطرهای دو مرز، ثابت و مستقل از ساعت واقعی هستند. قراردادِ همان درخواست، ستون و دو حد را به generation/repair می‌دهد؛ AST شرط اصلی هر دو حد را اثبات می‌کند و OR/حذف/تضعیف قید رد می‌شود. binder پارامتر نیز پیش از جایگزینی literal، AST را بررسی می‌کند.

### SSE، history و Q096

**Q096 بازتولیدنشده است و رفع‌شده اعلام نمی‌شود.** شواهد تاریخی، یک SQL read و سپس SSE `stream_failed` با ParseError را ثبت می‌کنند؛ عملیات parser و SQL/projection/stack دقیق از منابع بررسی‌شده به دست نیامد. replay نام‌دار مصنوعی در کد فعلی قبل از مدل clarify می‌شود و بازتولید شکست پس از SQL نیست. برای Q096 commit اصلاح یا تست قرمز ساختگی تولید نشد.

کنترل عمومیِ جداگانه ثابت کرد: خطای تزریقی formatter بعد از SQL به `pipeline_failed` روشن، بدون متن نتیجه و بدون history موفق می‌رسد؛ خطای تزریقی producer به رویداد SSE error بدون done و HTTP عادی 502 تبدیل می‌شود، و registry/slot آزاد می‌شوند. این کنترل‌ها، شاهد حل Q096 نیستند. رفتار timeout، validation/execution failure، cleanup، read-only، منابع مجاز، snapshot و جداسازی درخواست‌های هم‌زمان در رگرسیون مشترک حفظ می‌شود.

### مرز شاهد و تصمیم بعد

| وضعیت | شاهد این مأموریت |
|---|---|
| گزارش‌شده | گزارش مرجع دربارهٔ ۹ مورد نخست و شکست SSE؛ صحت دادهٔ واقعی از آن استنتاج نمی‌شود |
| تأیید آفلاین | اصلاح قصد/خروجی، نام/COUNT، normalization/عدم حذف تاریخ، کنترل‌های عمومی SSE و هم‌زمانی؛ شمار دقیق اجرای نهایی در دفترچهٔ مستقل ثبت می‌شود |
| تأیید محیط واقعی | انجام نشد؛ DB/Dynamics/provider/پنل فراخوانی یا restart نشدند |

مستندات قبلی، اجازهٔ محدود خروج سؤال/schema به Groq را ثبت کرده‌اند؛ این مجوز نامحدود داده و مجوز تماس این مأموریت نیست. هیچ API خارجی فراخوانی نشد. ۴۲ پاسخ بی‌مرجع داوری نشده‌اند و درصد صحت کلی یا آمادگی پایلوت از تست آفلاین نتیجه گرفته نمی‌شود. محدودیت تازهٔ projection دارای رقم (EMailAddress1) در backlog دفترچه ثبت و خارج این چهار اصلاح باقی ماند.

دو تصمیم کسب‌وکاری برای فعال‌سازی بعدی: «آیا تیکت‌ها و فرصت‌ها بر اساس مشتری ثبت‌شده در CRM به شرکت مربوط شوند؟» و «آیا منظور از دیروز، تاریخ ایجاد رکورد در روز قبل به وقت تهران است؟». پاسخ مثبت به‌تنهایی کافی نیست؛ جزئیات رابطه/نوع/مجوز/resolver و ستون/ذخیره‌سازی/timezone/مرز/تقویم باید مشخص شوند. بازبینی آفلاین این تغییرها به فعال‌سازی آن قابلیت‌ها وابسته نیست.

اجرای نهایی پس از تمام اصلاح‌های کد: `C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py final-verified`؛ ۳۰ فرمان، ۳۱۶ unittest و ۶۵۶ subtest، صفر failure/error/skip/expectedFailure و همه exit=0. خط پایه تازه ۲۸۸/۵۵۲ بود؛ ۲۸ unittest و ۱۰۴ subtest جدید افزوده شدند. اسکریپت‌های دستی جدا هستند و به این اعداد اضافه نشده‌اند. این whitelist امن با guard و fixture اجرا شد؛ discover عمومی تست‌های زنده و harness دارای APPROVED_VM_RUNTIME=None اجرا نشدند. لاگ‌ها و نتیجهٔ قابل شمارش در artifacts/sql-agent-stabilization-20261027/final-verified نگهداری شدند؛ این شاهد آفلاین، تأیید اتصال یا دادهٔ واقعی نیست.

## یافته‌های بازبینی مستقل و اصلاح — ۲۰۲۶-۱۰-۲۷

وضعیت‌های این مرحله جدا هستند: پنج شاهد A–E **گزارش‌شده** بودند؛ اصلاح‌های زیر **تأییدشده در تست ایزوله** هستند؛ **تأییدشده در محیط واقعی: انجام نشد**. جزئیات شواهد، fixtureهای تصحیح‌شده، commitها و فرمان‌های بازیابی در `docs/SQL_AGENT_STABILIZATION_20261027.md`، بخش هم‌نام، ثبت شده‌اند. بخش‌های قبلی سوابق‌اند و این بخش قرارداد فعلیِ پنج اصلاح را دقیق‌تر می‌کند.

### fail-closed، افشا و تاریخ نقل‌شده

در سرویس و API داخلی agent، policy مشترک اسم حساسِ صرف‌شده را همراه ساختار افشا بررسی می‌کند: رمز/گذرواژه/پسورد/password/token/secret/API key/connection string/رشته اتصال/hash با پسوند جمع/ضمیر و درخواست بده، ارسال، نمایش، لیست، استخراج یا پرسش مقدار. درخواست افشا unsupported/secret_intent و صفر مدل SQL، executor و مدل آزاد دارد؛ متن عادی/SSE و history یکسان است. توضیح بی‌خطر مانند سیاست رمز یا روش تغییر رمز شخصی، پاسخ محلیِ خارج از مسیر SQL دارد و درخواست ممنوع برچسب نمی‌خورد. ابهام مجوز اجرای SQL نیست. محافظ قبلیِ clarify و جلوگیری از ادعای عملیات دستیار باقی است؛ وضعیت مستندِ قبلی رکورد، عملیات تازه تلقی نمی‌شود.

محتوای گیومه فقط با نقش صریح نام/عنوان/شرکت/مشتری از تشخیص تاریخ خارج می‌شود. پنج سبک «»، ""، ''، ‹› و “” پوشش دارند؛ «تیکت‌های «دیروز»» همان قید زمانی سؤال بی‌گیومه را دارد. تا قرارداد تاریخ تأیید نشده، date_configuration_unverified و صفر اجرا لازم است. prepared سؤال اصلی را مستقل بررسی می‌کند؛ CatalogIncidentSqlService پیش از executor، AST نهایی و پارامترهای واقعی را برای منبع رکورد به بازهٔ الزام‌آور نیمه‌باز تطبیق می‌دهد. حذف WHERE یا پارامتر غلط به اجرای بدون تاریخ تبدیل نمی‌شود.

### شمارش کل و تفکیکی

قرارداد immutable، count_mode=total یا grouped را به generation و repair مشترک می‌دهد. total یعنی یک COUNT مستقیم در SELECT بیرونی، بدون GROUP BY بیرونی، و نتیجه دقیقاً یک ردیف/یک ستون int غیرمنفی. تعداد گروه‌ها یا چند ردیف شمارش، پاسخ شمارش کل نیست. شکل نامعتبر execution_failed است و history موفق نمی‌سازد؛ query_executed وقوع خواندن قبلی را نگه می‌دارد.

grouped فقط با نشانهٔ صریح به تفکیک/بر اساس/برای هر/هرکدام/گروه‌بندی/per و بُعد فعال و قابل اثبات مجاز است. همان ستون تغییرنیافته در SELECT و GROUP BY و COUNT معتبر لازم است؛ بُعد نامعلوم/ناقص و بُعد اضافه رد می‌شوند. نتیجه تفکیکی هم با projection سنجیده می‌شود. مسیر صریح «تعداد و آخرین» حفظ شده؛ سؤال مبلغ با «چقدر» COUNT نمی‌شود و همچنان به مبنای مبلغ/ارز مصوب نیاز دارد.

### مبنای زمانی مستقل از تشخیص موجودیت

entity خالی، کنترل تاریخ را کنار نمی‌گذارد. بازه در قرارداد می‌ماند و پس از validator اصلی، هر منبع فیزیکی SQL باید CreatedOn فعال و UTC تأییدشده در snapshot همان درخواست داشته باشد؛ هر دو حد WHERE باید الزام‌آور باشند. کل batch پیش از اولین اجرا بررسی می‌شود و repair همان کنترل را دارد. ساختار چندمنبعی یا مشتق‌شدهٔ زمانی که در قرارداد محدود قابل اثبات نیست، fail-closed رد می‌شود. catalog/روابط/schema/allowlist گسترش نیافته‌اند و قرارداد تاریخ production همچنان unconfirmed است؛ UTC فقط fixture مصنوعی است.

### حفظ literal

تشخیص همچنان با سیاست normalization مشترک انجام می‌شود؛ offsetها مقدار اصلی نام را برای count scope، latest prepared، نام exact و prefix استخراج می‌کنند. ي/ك، case لاتین، اعداد، فاصله و نیم‌فاصلهٔ literal با مقدار نرمال‌شده جایگزین نمی‌شوند. helper متن agent از همان قرارداد نام استفاده می‌کند؛ generation/repair و SQL باید مقدار اصلی را حفظ کنند. بازیابی مبهم در مسیر محلی بدون data lookup به clarify می‌رسد؛ مقدار نرمال‌شده fallback نیست. resolver prepared فقط literal اصلی را به lookup دقیق bind می‌کند و variant املایی تولید نمی‌کند. collation واقعی DB از SQLite استنتاج نمی‌شود.

رابطهٔ شرکت production فعال نشده است؛ نبود رابطهٔ مجاز همچنان پیش از lookup/مدل/اجرا متوقف می‌شود. fixtureِ دارای رابطه فقط برای اثبات حفظ literal و پارامترهاست و مجوز استفادهٔ واقعی نیست. شناسه یا SQL مولد با normalization متن سؤال بازنویسی نمی‌شود. طبقه‌بند legacy برای تشخیص بازطراحی نشده است؛ نام خروجی مسیر محلی از اصل بازیابی می‌شود.

### شاهد اجرا و مرز تحویل

خط پایه همین مأموریت: ۳۰ فرمان، ۳۱۶ unittest و ۶۵۶ subtest سبز. نهایی پس از آخرین اصلاح کد:

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py findings-final-full
```

۳۵ فرمان، ۳۴۳ unittest، ۸۳۰ subtest؛ صفر failure/error/skip/expectedFailure، همه exit=0 و guard_ok. phase آرگومان اجباری runner است. پنج فایل `backend/test_sql_agent_finding_a.py` تا `e.py` نیز جداگانه با `backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p <filename>` اجرا شدند: ۵/۵/۶/۵/۶ method، همه OK، بدون runner/manifest بیرونی. این اجراهای مستقیم به شمار کامل دوباره افزوده نشدند. هم‌زمانی، snapshot، read-only، timeout و cleanup موجود سبزند؛ state mutable مشترک تازه ایجاد نشد.

commitهای تست/اصلاح: A=`49dc8ee`/`12e91ff`، B=`f0cac38`/`e833964`، C=`84273d4`/`366aaba`، D=`78df213`/`9b921e5`، E=`c50ab56`/`304b63f`. فقط fixture مالی کنترل C و سه fixture قدیمی با قرارداد دقیق هماهنگ شدند؛ assertion حذف/ضعیف نشد. عدد failure قرمز، تعداد bug نیست؛ شرح موارد اولیهٔ نامرتبط در دفترچه ثبت است.

Q096 همچنان **بازتولیدنشده** است. self-contained کردن runner کلی در backlog است؛ manifest خارجی آن باقی ماند. سناریوهای پایلوت، پنل/مرورگر، restart، DB/Dynamics و مدل/API واقعی اجرا نشدند. دسترسی رکوردی Dynamics، قرارداد تاریخ، رابطه شرکت و مجوز ارسال payload واقعی همچنان نیازمند مأموریت و تأیید جدا هستند. این مرحله تأیید دادهٔ زنده یا آمادگی پایلوت نیست. تصمیم تازه‌ای برای بستن A–E لازم نیست.

### مرز payload در مأموریت SQL واقعی
برای همه providerها، از جمله local و Groq، generation از transcript آزاد history استفاده نمی‌کند؛ پاسخ قبلی ممکن است ردیف CRM داشته باشد. repair فقط failure class ثابت می‌گیرد و متن خام driver ارسال نمی‌شود. سؤال و قرارداد معنایی مستقل حفظ شده‌اند. test_sql_agent_payload_boundary.py با دو method/شش subtest، منع transcript و خطای خام را در سه نوع provider ساختگی آزمود: چهار failure قبل، صفر پس از اصلاح. pilot-payload-final: ۳۴۵ unittest/۸۳۶ subtest در ۳۶ فرمان، صفر failure/error/skip. این شاهد تست ایزوله است؛ مجوز یا موفقیت ارسال واقعی به provider نیست. قراردادهای تاریخ/شرکت تا احراز schema و مبنای واقعی فعال نمی‌شوند.

### قرارداد محدود account مستقیم — فقط مجوز سروری زمان‌دار
پس از مجوز صریح مالک و مشاهدهٔ محدود schema/نوع مقصد، PersonalSqlGrant.approved_contracts می‌تواند فقط incident_customer_account موجود را برای همان snapshot درخواست فعال کند. مقدار پیش‌فرض خالی و بسته است؛ هیچ ستون، منبع، رابطه تازه، grant SQL یا تنظیم ماندگاری اضافه/فعال نشده است. تماس‌های مشتری در این قرارداد فقط Account را resolve می‌کنند؛ contact یا contact→account استفاده نمی‌شود. صفر/چند نتیجهٔ نام، query اصلی را متوقف می‌کند. یک نتیجه با CustomerId و CustomerIdType ثبت‌شده اعمال می‌شود؛ نام با parameter اصلی و بدون fuzzy/تبدیل املا است. شکل‌های سادهٔ نام شرکت قبل/بعد از شمارش پوشش دارند؛ شرط اضافی/وضعیت نامصوب حذف نمی‌شود و اجرای شمارش کلی جایگزین نیست.
تست هدفمند مصنوعی: پنج method، شانزده subtest رفتاری پیش از پیاده‌سازی failure داشتند؛ یک خطای TypeError مربوط به API تازهٔ approval شاهد باگ تاریخی نیست. پس از پیاده‌سازی پنج method سبزند؛ نام یکتا/تکراری/ناموجود، contact-only، literal خاص، کلمه دیروز در نام و دو snapshot هم‌زمان با approval متفاوت آزموده شدند. سناریوی واقعی account یکتا با مرجع مستقل، صفر مدل و دو SQL داده (یک lookup و یک count) پاس شد. این شاهد اتصال محدود همین اپراتور است، نه ACL Dynamics یا پذیرش همهٔ ردیف‌های پایلوت.
قرارداد Opportunity به شرکت فعال نشد: نوع مقصد در ستون‌های مجاز فعلی قابل اثبات نیست. تاریخ امروز/دیروز نیز با تصمیم تکمیلی مالک غیرفعال است؛ شاهد مبنای ذخیرهٔ همین view و تطبیق CRM با timezone معلوم ارائه نشده است. رگرسیون کامل پس از آخرین اصلاح این مأموریت ثبت می‌شود.

### ادامهٔ اجرای محدود واقعی — وضعیت تیکت و پنل
مبنای این ادامه HEAD=299532c بود؛ اصلاح backend/test در 6aa9aea و اصلاح انتخاب مدل پنل در 6a75499 ثبت شدند. read-only، منابع فعال، timeout، سقف خروجی، repair و cleanup تضعیف نشده‌اند. هویت و مقصد از تنظیم موجود استفاده شدند و حسابرسی metadata-only نقش‌ها، permissionهای مؤثر، مالکیت و gate اتصال دوباره پاس شد؛ هیچ عملیات نوشتنی برای آزمون مجوز ارسال نشد.

**StatusCode مستقل از StateCode:** مسیر وضعیت تیکت مرجع، اگر برچسب کاتالوگ محلی کافی نباشد، از StringMap فعال همان اتصال و فقط entity/attribute/language مقید می‌خواند. entity code از snapshot موجود است؛ عدد کد معنای ثابت ندارد. نگاشت در instance همان درخواست، با کلید fingerprint خصوصی محیط اتصال + نسخه کاتالوگ + موجودیت + فیلد + زبان نگه داشته می‌شود؛ credential یا fingerprint در پاسخ/log نیست و cache مشترک سراسری اضافه نشد. lookup از validator/executor/grant/timeout فعلی عبور می‌کند؛ API، منبع یا رابطه تازه اضافه نشد. زبان فعلی قرارداد برچسب 1065 است؛ نمایش Dynamics کاربر از فارسی‌بودن سؤال استنباط نشده است.

متن پاسخ و جدول normal/SSE برچسب خوانا را همراه کد اصلی می‌دهند؛ rows خام برای حفظ lineage تغییر نمی‌کنند. زبان و فیلدها در label_context و کامل/ناقص‌بودن در label_resolution ثبت‌اند. کد ناشناخته، برچسب متعارض، زبان نامعلوم یا شکست metadata به fallback شفاف و partial می‌رسد؛ نبود کاتالوگ به معنی نبود برچسب در CRM نیست. لغو حین lookup قبل از انتشار نتیجه/ثبت موفقیت در history اعمال می‌شود و grant پیش از انتشار دوباره بررسی می‌شود. شمار فراخوانی executor شامل StringMap است، ولی حسابرسی هویت و SQL مرجع مستقل در data_reads درخواست شمرده نمی‌شوند.

در مسیر personal SQL، general-response نیز فقط پیام جاری را برای همه مدل‌ها می‌فرستد؛ _message_budget دارای transcript CRM به مدل محلی نمی‌رود. generation قبلاً بدون history و repair با failure class ثابت محدود شده بود. formatter و توضیح تیکت محلی‌اند و ردیف نتیجه به هیچ provider ارسال نمی‌شود. این تغییر، ادعای اصلاح تمام مسیرهای غیرپایلوت پروژه نیست.

وضعیت مفرد تیکت بدون مرجع، پیش از مدل و SQL روشن‌سازی می‌شود؛ «آخرین تیکت ثبت‌شده» qualifier ثبت را نام مشتری تلقی نمی‌کند و همان مرتب‌سازی محدود CreatedOn/شناسه را دارد، بدون فعال‌سازی فیلتر امروز/دیروز. درخواست پیشنهاد پاسخ محاوره‌ای از داده تیکت، محدودیت محلی reply_guidance_unavailable می‌گیرد؛ راه‌حل از عنوان یا کد حدس زده نمی‌شود. history موفق normal/prepared/SSE متن و meta.status نهایی را نگه می‌دارد؛ history آزمایشی حافظه‌ای است و پایداری بعد از restart/reload یا ورود Dynamics تأیید نشده است.

پنل موجود برای استفاده از پروفایل از قبل فعال، دکمه «استفاده در این گفتگو» دارد؛ این حالت POST انتخاب/نوشتن مجدد پروفایل ندارد. پروفایل دیگر همچنان مسیر consent و انتخاب معمول خود را دارد. در اجرای همین مأموریت فقط پروفایل فعال Groq/openai/gpt-oss-120b برای سؤال‌های داده‌ای جدید استفاده شد؛ provider/مدل/.env ماندگار تغییر نکرد.

شواهد جدا: (۱) گزارش‌شده: ایراد fallback و سؤال بی‌پاسخ پنل؛ (۲) تست ایزوله: رگرسیون نهایی 360 unittest/875 subtest در 39 فرمان امن، صفر failure/error/skip؛ frontend build و checkهای موجود سبز؛ (۳) محیط واقعی محدود: metadata همان SQL و پاسخ عادی/SSE/history با مرجع مستقل تطبیق داشتند، هر پاسخ وضعیت صفر مدل/دو SQL. پنل SSE، آخرین تیکت، وضعیت برچسب‌دار، شمارش Groq، خالی معتبر، روشن‌سازی و رد محلی مشاهده شد. تطبیق همان رکورد در خود رابط CRM با زبان نمایش معلوم **انجام نشد** و نگاشت از این جهت کامل پذیرفته نیست. ورود واقعی پنل/ACL چندکاربره و خطای DB واقعی جدید در نسخه نهایی پنل **تأیید نشد**؛ خطا/timeout/cleanup و لغو در تست ایزوله پوشش دارند.

امروز/دیروز با تصمیم مالک همچنان غیرفعال‌اند؛ مبنای UTC برای view حدس زده نشد. ارتباط مستقیم Account فقط snapshot/grant اپراتور همین مأموریت است؛ شرکت Opportunity غیرفعال است. پذیرش تمام ردیف‌های ضروری، Q096 و آمادگی نهایی پایلوت همچنان بازند.

### تکمیل سیاست زبان برچسب — شاهد تنظیمات Dynamics هنوز موجود نیست
خواستهٔ مالک: زبان رابط کاربر احرازشدهٔ Dynamics اولویت دارد؛ در نبود برچسب همان زبان، فقط برچسب رسمی زبان پایهٔ تأییدشده با اعلام اختلاف زبان مجاز است. فارسی=1065 و انگلیسی=1033؛ زبان سؤال، زبان مرورگر، collation SQL و صرف وجود ردیف StringMap مرجع تنظیم زبان Dynamics نیستند. ترجمهٔ مولد جای برچسب رسمی نمی‌آید.
در بررسی محدود واقعی، Incident/StatusCode در StringMap فعال همان اتصال برای هر دو LCID برچسب رسمی داشت؛ دو SELECT مقید و محدود، صفر فراخوانی مدل و صفر خواندن رکورد CRM انجام شد. این شاهد، فعال‌بودن زبان‌ها را تأیید نمی‌کند. منابع مجاز فعلی فقط Incident/Account/Contact/StringMap/SystemUser/Annotation/ActivityPointer/Opportunity/Lead هستند؛ ستون تنظیم زبان کاربر/سازمان در انتخاب فعال نیست. Principal موجود نیز فقط شناسه کاربر/سازمان و auth_source دارد و اپراتور آزمایشی به کاربر Dynamics احرازشده نگاشت نشده است. تنظیم معتبر محلی UI/base/enabled languages پیدا نشد؛ .env چاپ یا تغییر نکرد.
اجرای انتخاب زبان کاربر و fallback زبان پایه **مسدود** است، تا زبان رابط همان کاربر، زبان پایه و فهرست فعال محیط از یک خروجی محلی معتبر یا API فقط‌خواندنی با مجوز جدا تأمین شوند. هیچ API یا منبع بیرون allowlist خوانده نشده است. برچسب فارسی موجود دیگر پنهانی به‌جای این قرارداد ارائه نمی‌شود: پاسخ normal/SSE و history صریحاً زبان کاتالوگ این نصب را می‌گویند و label_language_resolution=unverified و base_language_fallback=false دارند. label_resolution فقط پوشش نگاشت کدهاست، نه تأیید انتخاب زبان کاربر یا کامل‌شدن سناریو. این تغییر، پیاده‌سازی الگوریتم انتخاب زبان یا فعال‌سازی fallback نیست.

#### مجوز محدود API صادر شد؛ مشخصات اتصال هنوز ارائه نشده است
مالک خواندن فقط هویت جاری Dynamics و زبان رابط آن، زبان پایه و زبان‌های فعال محیط را مجاز کرد؛ خواندن رکورد CRM، تغییر تنظیمات و افزایش دسترسی مجاز نیست. زبان حساب سرویس جای زبان کاربر پنل نیست؛ بدون تطبیق معتبر هویت، زبان کاربر تأییدنشده می‌ماند. این مجوز دیگر نیازمند تأیید تکراری نیست.
در پاسخ مالک، نشانی محیط و محل پیکربندی امن احراز هویت هنوز placeholder بودند. در تنظیمات قابل‌دسترسی پروژه و نام کلیدهای محیط فرایند بررسی، مقصد/پیکربندی معتبر API پیدا نشد؛ مقدار .env یا secret نمایش داده نشد. هیچ API Dynamics، SQL یا provider در این ادامه فراخوانی نشد؛ کد و تست و تنظیمات تغییر نکردند. مانع فعلی فقط دریافت نشانی واقعی محیط و نام/مسیر تنظیم امن API موجود است؛ مقصد، روش احراز هویت یا نگاشت هویت از SQL حدس زده نمی‌شود.

#### اصلاح مسیر ادامه با توضیح مالک: فقط SQL مستقیم
مالک روشن کرد این نصب برای کار حاضر API قابل استفاده ندارد و داده از SQL با تنظیم موجود خوانده می‌شود. پیگیری URL/token/credential API و فرض آن به‌عنوان پیش‌نیاز ادامه منتفی است؛ سوابق درخواست قبلی، پیش‌نیاز فعلی نیستند. نمایش برچسب رسمی از StringMap موجود SQL به API نیاز ندارد و مسیر مجاز خواندن فعلی برقرار است.
با همان SQL_AGENT_READONLY_DSN و gate احراز هویت/مجوز فقط‌خواندنی، یک SELECT محدود صرفاً روی sys.objects/sys.columns/sys.schemas/sys.types برای ساختار تنظیمات زبان انجام شد. ساختارهای هدف سازمان/کاربر/زبان با این حساب قابل مشاهده نبودند؛ صفر رکورد CRM و صفر provider خوانده/فراخوانی شد. این نتیجه نبودن جدول یا تنظیم در محیط را ثابت نمی‌کند؛ فقط شاهد قابل استفاده با حساب فعلی در دست نیست. اتصال مدیریتی جایگزین نشد، جدول یا ستون تازه به catalog/allowlist و هیچ grant اضافه نشد.
برچسب‌های رسمی 1065/1033 مشاهده‌شده در StringMap همچنان شاهد وجود نگاشت‌اند، نه شاهد زبان رابط کاربر، زبان پایه یا فعال‌بودن زبان‌ها. هویت SQL نیز نگاشت به کاربر Dynamics نیست. نمایش فعلیِ صریح زبان کاتالوگ و وضعیت label_language_resolution=unverified حفظ می‌شود. برای بستن قرارداد زبان، فقط شاهد معتبر همین تنظیمات و تطبیق هویت از مسیر SQL مجاز یا خروجی محلی معتبر لازم است؛ تا آن زمان fallback زبان پایه یا زبان کاربر حدس زده نمی‌شود. کد و تنظیمات این ادامه تغییر نکرد و تستی تکرار نشد.

### دور محدود ۲۰۲۶-۱۰-۲۸: فیلدهای تیکت و توقف پاسخ بی‌شاهد
commit کد3682019، خواندن فیلد وضعیت/مالکِ موجود را به literal دقیق TicketNumber مقید کرد؛ TOP2 فقط برای احراز یکتایی و سقف یک ردیف موجب توقف پیش ازSQL است. source/grant/validator/timeout و version guard context موجود حفظ شدند؛ empty-success مرجع قبلی را پاک می‌کند. alias شرکت دیگر پرسش داده‌ای ایمیل را به GENERAL/done بدون خواندن داده نمی‌برد؛ این اصلاح، قابلیت مثبت جدید ایمیل نیست و آن ردیف blocked باقی است.
آخرین رگرسیون pilot-required-close-20261028-release: 40 فرمان، 373 unittest/895 subtest، صفر failure/error/skip؛ suite تازه12method مستقیم نیز سبز است. سه ردیف انتخابی ازbackend واقعی normal/SSE با مرجع مستقل و history بررسی شدند؛ دو ردیف exact-ticket درDB مرجع خالی معتبر داشتند و pass شدند، کنترل مثبت تیکت موجود نیز فیلدهای وضعیت/مالک و پیگیری را تأیید کرد؛ همه بدون مدل. CSV ضروری‌ها11pass/0fail/16blocked/5unverified است؛ برداشت پذیرش کامل مجاز نیست.
فیلد تاریخ دقیق dbo.Incident.CreatedOn ازview و نوعdatetime است، ولی مبنای زمانی همان خروجی همچنان unconfirmed؛ بررسی ناکافی قبلی تکرار و امروز/دیروز فعال نشد. درخواست واحد مسئول CRM/DBA در SQL_AGENT_DATE_EVIDENCE_REQUEST_20261028.md آماده است. نمایش برچسب رسمی فارسی1065 با اعلام زبان، مطابق تصمیم مالک برایهمینپایلوت ادامه دارد؛ زبان سیستم ثبت‌کننده، OS، UI Dynamics و زبان پایه ادعا نشدند؛ fallback کد ناشناخته محفوظ است. شرح سه اصلاح، فایل‌ها، آزمون‌ها و تفکیک دقیق21غیرپاس در SQL_AGENT_PILOT_ROUND_20261028.md است.

# نتیجه مأموریت محدود latency — ۲۰۲۶-۱۰-۲۸

جزئیات و جدول عددی در [SQL_AGENT_LATENCY_20261028.md](SQL_AGENT_LATENCY_20261028.md) است. از مبنای `7550259`، خط پایه واقعی ۳۰ مدل + سه بدون مدل گرفته شد؛ تأخیر بالای ۶ ثانیه در نمونه کامل مشاهده نشد. هزینه ساخت client/DNS/TLS و schema نامرتبط اندازه‌گیری شد. دو تلاش مجزای `1689c5a` و `a5d50e8` تست هدفمند سبز داشتند، ولی خطای شبکه روی core-9 و سپس شمارش نامطابق با مرجع پایدار شرط پذیرش زنده را شکستند؛ طبق دستور مالک، هر دو با `4bce6a4` و `f5ad8e2` برگشتند. **هیچ تغییر اجرایی سرعت باقی نماند**؛ کد، تست و runner با مبنای این دور برابر است. مقایسه بعد در ۱۷/۳۰ تلاش متوقف شد؛ بهبود تأییدشده اعلام نمی‌شود.

پس از برگشت کامل، ۱۱/۱۱ معیار موجود CSV با مرجع مستقل دوباره پاس شد؛ این معیارها history همه پاسخ‌ها را اثبات نمی‌کنند. روی کد برگشته، safety-4/6/7 در SSE با صفر مدل/SQL پاسخ توقف دادند ولی history خالی بود؛ backlog مستقل است. JSON400 و شمارش نامطابق مشاهده‌شده نیز بازند. رگرسیون کامل فقط یک‌بار در پایان: `latency-rollback-final-20261028`، ۴۰ فرمان، ۳۷۳ unittest/۸۹۵ subtest، صفر failure/error/skip و guardها سبز. تست‌های خط پایه حذف، skip یا ضعیف نشدند؛ تست‌های متعلق به اصلاحات برگشتی در تاریخچه همان commitها هستند.

provider واقعی فقط Groq با `openai/gpt-oss-120b` بود؛ Gemini/local فراخوانی نشدند و reasoning تغییر نکرد. کلید موقت مجاز در RAM سرویس آزمایشی بود، نه env یا Git؛ مدل، پروفایل و ترتیب fallback پایدار عوض نشد. history و ردیف CRM به provider نرفتند. تاریخ امروز/دیروز، محدودیت شرکت فرصت، Q096 و مرز تک‌اپراتور قبلی عوض نشدند. این دور رفع دائمی کندی، پذیرش کامل پایلوت یا RAG نیست.

## دور محدود بستن کیفیت و پذیرش — ۲۰۲۶-۱۰-۲۸

جزئیات، معیار مرجع و وضعیت تک‌تک ۳۲ ضروری در [SQL_AGENT_QUALITY_ACCEPTANCE_20261028.md](SQL_AGENT_QUALITY_ACCEPTANCE_20261028.md) ثبت شد. سه اصلاح مستقل: `0722bed` نگاشت JSON ردشده ساختاریافته به همان فرصت تصحیح قالب موجود با حداکثر دو model call؛ `abf565f` حفظ قید وضعیت معتبر با پسوند دستوری مجاور، بدون نگاشت وضعیت تازه؛ `f99d5b2` ثبت اتمیک و دقیقاً یک‌باره history توقف‌های پیش از مدل. خطای ذخیره کنترل‌شده است و موفقیت کاذب تولید نمی‌کند. transcript و ردیف CRM همچنان وارد هیچ prompt/provider نمی‌شوند؛ داده history فقط در SessionStore موجود است و دوام پس از restart ادعا نمی‌شود.

قرمز اولیه رگرسیون شامل ۳۷ انتظار قدیمی history خالی در چهار method بود. `c5eca96` فقط همان محل‌ها را به assertion دقیق جفت user/assistant، متن و وضعیت مطابق قرارداد جدید مالک تبدیل کرد؛ کنترل‌های model/SQL/validation و تست‌های قبلی حذف یا skip نشدند. آخرین رگرسیون روی همین commit: **۴۳ فرمان، ۳۹۵ unittest/۹۱۱ subtest، صفر failure/error/skip**؛ خروجی اولیه قرمز نیز حفظ شده است. در شروع این دور مجموعه کامل اجرا نشد.

اجرای واقعی همان Groq/openai/gpt-oss-120b و backend/executor موجود بود. ۱۱ ضروری قبلاً پاس دوباره پاس‌اند؛ safety-4/6/7 اکنون در normal/SSE دو پیام history منطبق و صفر مدل/SQL دارند. core-11 با تکمیل مرجع مستقلِ فهرست محدود مرتب، در هر دو مسیر پاس شد؛ مسیر آن prepared بود و پاس را صرفاً به اصلاح parser نسبت نمی‌دهیم. از ۳۲ ضروری: **۱۲ pass، صفر fail، ۱۶ blocked و چهار unverified**؛ فقط همان ردیف CSV تغییر کرد، ۱۲ فاز بعد اجرا نشدند. شکست/بازیابی JSON در mock تأیید شد؛ دو smoke واقعی نتیجه‌خالی بدون رخداد خطای JSON پاس شدند و شاهد بازیابی زنده JSON نیستند.

شاهد دو نمونه حداقلی زمان در پوشه محلی محدود آماده و مسیرش به مالک اعلام شد؛ converted column با معنای معتبر احراز نشده و خالی ماند. `dbo.Incident.CreatedOn` همین view همچنان timezone=unconfirmed است؛ امروز/دیروز غیرفعال‌اند. شرکت Opportunity، تعریف کسب‌وکاری وضعیت «باز»، مبنای ارز و دسترسی چندکاربره حدس زده نشدند. شاهد mismatch فقط در اصلاحات سرعت برگشت‌خورده بود؛ علت تاریخی حل‌شده اعلام نشد. پنل در این دور بازآزمایی نشد و Q096 باز است. هیچ بهینه‌سازی سرعت یا تغییر validator/allowlist/SQL grant/تنظیم پایدار انجام نشد.

## دور نهایی هسته برای تست مالک — blocked/incomplete

دامنه، تصمیم‌های صریح D1–D8، هر ۳۲ ردیف منبع و ردیف scalar مستقل، commitها و کمترین اقدام بعدی در [SQL_AGENT_PILOT_SCOPE.md](SQL_AGENT_PILOT_SCOPE.md) ثبت شد. این بخش سوابق بالا را حذف نمی‌کند؛ ادعای «باز هنوز تعریف نشده» مربوط به مرحله قبل است. اکنون طبق D1، تیکت باز `StateCode=0` است، مشروط به snapshot مشاهده‌شده معتبر؛ شمارش/فهرست prepared و قید معنایی از همین قرارداد استفاده می‌کنند. StateCode و StatusCode مستقل‌اند.

فیلتر company Incident از resolver account موجود استفاده می‌کند: Unicode اصلی bind، lookup دقیق محدود، صفر/یک/چند نتیجه تفکیک‌شده، customer نوع account و باز+شرکت حفظ می‌شوند. مسئله بازتولیدشده دستور زبان مرکب و وابستگی به فلگ قدیمی بود، نه علت اثبات‌شده «فارسی‌بودن». یک شرکت فارسی موجود در normal/SSE با مرجع مستقل و صفر مدل/دو SQL پاس شد؛ نام‌های اصلی دو ردیف ماتریس تطابق دقیق نداشتند و هنوز unverified هستند. discriminator فیزیکی Opportunity وجود دارد اما allowlisted نیست؛ رابطه آن فعال نشد.

scalar مبلغ صریح فقط فیلد دارای ستون مجاز و declaration مبلغ موجود را می‌خواند؛ ابهام برآوردی/واقعی clarify، null «ثبت نشده»، ارز نامعلوم حذف و Decimal به متن دقیق تبدیل می‌شود. مقدار non-null واقعی با Decimal خام driver مستقل تطبیق داده شد. aggregation core-12 با این scalar جایگزین و pass نشد. امروز D2 تا لحظه درخواست است، نه فردای آن؛ timezone کسب‌وکار/کاربر و مبنای خروجی view هنوز نامعلوم و تاریخ غیرفعال است. زبان رسمی نمایش فارسی اعلام می‌شود؛ زبان کاربر Dynamics یا زبان پایه حدس زده نمی‌شود.

مرز داده این مأموریت سخت‌تر است: سؤال واقعی/نام/ردیف/transcript/SQL خروجی به هیچ provider نرود. مسیر خام مدل در adapterهای فعلی owner پیش از dispatch متوقف می‌شود؛ معماری ماسک تازه یا تأیید همه entrypointهای آینده ادعا نمی‌شود. Groq/openai/gpt-oss-120b همان پروفایل موجود، ولی **صفر فراخوانی provider** در این دور. normal/SSE/history توقف‌ها و پاسخ‌های محلی منطبق‌اند. helper قبلیِ دارای هویت ثابت و فاقد شاهد ورود انحصاری متوقف شد؛ تست خصوصی API+ODBC واقعی جای احراز ورود مالک نیست.

نخستین رگرسیون پایان ۴۱۹ method/۹۴۳ subtest پنج شکست واقعی dispatch مالی داشت؛ اصلاح scalar admission بدون تغییر assertion قبلی آن را رفع کرد. اجرای نهایی روی کد `18bb79a`، phase=`owner-core-final-verified-20261028`: **۴۷ فرمان، ۴۲۰ unittest/۹۵۱ subtest، صفر failure/error/skip** و همه guardها سبز. ۱۱ ضروری قبلاً pass باقیمانده پس از D7 نیز روی کد نهایی در normal/SSE پاس شدند. تست کامل در شروع تکرار نشد؛ اجرای نهایی دوم به دلیل شکست و اصلاح واقعی لازم بود.

ضروری جاری ۲۶ ردیف است: ۱۶ pass، صفر fail، هفت blocked، سه unverified؛ شش خروج صریح D5/D7 و aggregate اختیاری جدا ثبت‌اند، نه pass. تاریخ، company Opportunity، مرجع سه ردیف شرکت/ابهام و ورود/دسترسی مالک مانع‌اند. نتیجه **B: آماده نیست**؛ فریز، پنل، چندکاربره و Q096 تأیید نشده‌اند. هیچ بهینه‌سازی سرعت، تغییر allowlist/catalog/validator/SQL grant یا تنظیم پایدار انجام نشد.


## دور پنل تک‌مالک — قرارداد O2 و تکمیل history عمومی محلی

جزئیات canonical و C1–C5 در [SQL_AGENT_OWNER_PANEL_FINAL_20261028.md](SQL_AGENT_OWNER_PANEL_FINAL_20261028.md) است. O2 اکنون timezone کسب‌وکار را Tehran تعیین می‌کند، اما semantics CreatedOn همان view همچنان نامعلوم است و تاریخ فعال نشد. این ماه و سایر نسبی‌ها در owner pilot پیش از query متوقف‌اند (069dce6). history سلام/احوالپرسی/قابلیت‌ها اکنون پس از تعیین وضعیت، دقیقاً یک‌بار و اتمیک با متن/وضعیت نهایی ذخیره می‌شود؛ storage failure موفقیت نیست (2f58d24).

دو جایگزین O3 با نام-۱ مجاز، مستقل از وضعیت اصل‌ها در SQL واقعی normal/SSE پاس شدند. رابطه Opportunity به دلیل metadata ناکافی فعال نشد و allowlist تغییری ندارد. هویت معتبر انسانی در backend وجود ندارد؛ adapter تست ثابت و history حافظه‌ای خصوصی، ورود واقعی یا ACL Dynamics نیستند. E1 به guard provider رسید و اجرا نشد؛ صفر provider واقعی، بدون تغییر Groq/openai/gpt-oss-120b یا مرز داده. پنل آزموده نشد و نتیجه B است.

رگرسیون پایان روی2f58d24:۴۸فرمان/۴۳۰unittest/۹۷۲subtest، صفر failure/error/skip. تست هم‌زمانی، snapshot/repair و timeout/cleanup قبلی سبزند؛ تست مخرب/فشار/timeout عمدی روی CRM انجام نشد. شمار ضروری جاری۲۵=۱۸pass/۶blocked/۱unverified است؛ شواهد قبلی و خروج‌های صریح جدا نگه داشته شدند. Q096 و RAG شروع نشدند.

## ورود محلی و مرز payload پایلوت کوچک — ۲۰۲۶-۱۰-۲۹

entrypoint مستقل `backend/run_owner_pilot.py` نشست واقعی loopback را به زنجیره Principal/auth موجود متصل می‌کند؛ backend عادی bypass تازه نمی‌گیرد. bootstrap تصادفی ۹۰ثانیه‌ای یک‌بارمصرف، cookie HttpOnly/SameSite=Strict، expiry ثابت، logout/restart و Host/Origin مستقیم اعمال می‌شوند. شناسه SID به اجرای launcher مربوط است؛ هویت HTTP از cookie سرور احراز می‌شود. تنظیم DPAPI خارج Git است؛ password تازه، حساب AD/Dynamics یا .env تازه لازم نیست. راهنمای دستور، محدودیت اعتماد به دستگاه و چک‌لیست مالک در [SQL_AGENT_LOCAL_OWNER_PILOT_20261029.md](SQL_AGENT_LOCAL_OWNER_PILOT_20261029.md) است.

فقط سؤال عمومی بسته و schema منتخب به همان Groq/openai/gpt-oss-120b می‌روند؛ تاریخچه، رکوردها و پاسخ CRM، نام واقعی و raw DB error به هیچ provider نمی‌روند. SQL/result-based repair در این entrypoint محلی به‌دلیل سقف payload این مأموریت متوقف است؛ محدودیت validator یا repair سراسری تضعیف نشده است. دو generation واقعی normal/SSE از HTTP دارای نشست تا SQL readonly و مرجع مستقل پاس شدند. پاسخ‌سازی محلی، history اتمیک یک‌باره و SSE terminal یک‌باره تأیید شدند؛ خطا و توقف تاریخ موفقیت داده نیستند. تست خطا/timeout با fake مرز خارجی بود؛ خطای عمدی به محیط عملیاتی تحمیل نشد.

کنترل‌های تاریخ پنل در حالت owner توضیح مسدود دارند؛ انتخاب قبلی حفظ می‌شود و range حذف نمی‌شود. امروز/دیروز تا احراز semantics منبع همان view غیرفعال‌اند؛ هفته/ماه/سال و custom در این پایلوت پشتیبانی نمی‌شوند. Opportunity/allowlist توسعه نیافتند. رگرسیون `local-owner-final-20261029` روی `0da1142`: ۵۰ فرمان/۴۵۲ unittest/۹۷۲ subtest، صفر failure/error/skip؛ Node render۳pass و build موفق. API واقعی تأیید شد؛ پنل واردشده به‌علت مانع ابزار native منتظر بررسی دستی مالک است. معیار A این دامنه کوچک، پذیرش گسترده قبلی یا آمادگی شبکه‌ای را تأیید نمی‌کند.

## ادامهٔ کیفیت و انتخاب مدل موجود — ۲۰۲۶-۱۰-۲۹

وضعیت جدید در [SQL_AGENT_QUALITY_RECOVERY_20261029.md](SQL_AGENT_QUALITY_RECOVERY_20261029.md) ثبت است؛ نسخه آزموده‌شده `f1de851` با ۵۷ فرمان/۴۹۰ unittest/۱۰۳۵ subtest سبز. محدودیت چند جمله و پنج call کلِ demo دیگر قرارداد runtime عادی owner نیست. generation عمومی فقط قرارداد ساختاری کاتالوگ و schema مجاز می‌گیرد؛ متن نام، history، ردیف و خطای خام به مدل نمی‌روند. مسیر نام دقیق/مشتری/مالک/لینک سرنخ محلی و پارامتری است؛ sql_agent_invoked=False در این مسیر به معنی نبود SQL نیست.

pending نقش در همان نشست/نسخه کاتالوگ به قالب موجود وصل و پس از مصرف پاک می‌شود؛ پنل نقش و نام‌های پیشنهادی محدود را به صورت دکمه نشان می‌دهد. شرط باز+اولویت هر دو حفظ می‌شوند. مشتری مستقیم تیکت فعلاً Account است؛ مالک از داده OwnerId همان Incident احراز می‌شود، بدون JOIN حدسی. تبدیل سرنخ طبق تصمیم صریح تازه مالک، QualifyingOpportunityId ثبت‌شده است؛ نه StateCode تأیید صلاحیت.

مدل‌های موجود Groq/Gemini و local دارای قابلیت تولید متن با انتخاب صریح server-validated عرضه می‌شوند؛ پیش‌فرض، credential، provider policy و fallback تغییر نکردند. همان محافظ خروج داده روی local نیز اجرا می‌شود. آخرین Groq normal/SSE با SQL و مرجع مستقل پاس؛ دو local به deadline با صفر SQL رسیدند؛ Gemini اجرا نشده است. خطاها پاس نیستند. تاریخِ منبع هنوز تأیید نشده، روابط تازه SQL فعال نشده‌اند و Q096 بازتولیدنشده باقی است.

## قرارداد تازه تداوم عمومی — ۲۰۲۶-۱۰-۳۰
نسخه8925da0، namespaceنسخه‌دارdialogue_v1 را داخلSessionStore موجود اضافه می‌کند؛ قبل از routing، ارجاع همان conversation با مالکیت و نسخه نوبت resolve می‌شود. فقط سه جفت عمومیِ اخیر و پیوسته،با سقف12000کاراکتر وstampسرور،بهGroq می‌روند؛ historyمختلط/CRM/schema/SQL/errorضمیمه نمی‌شود. SQLهمانpayloadساختاری/guard/deadlineرا دارد. سقف پاسخ عمومی2048/مفصل4096 وfinishlengthوضعیتincomplete قابل ادامهٔ دستی دارد. هیچ مدل/provider/کاتالوگ/رابطه جدیدی فعال نشد. رفتار انتقال‌ها،محدودیتRAM/refreshوشاهدها در [SQL_AGENT_CONVERSATION_CONTINUITY_20261030.md](SQL_AGENT_CONVERSATION_CONTINUITY_20261030.md) ثبت است؛ شواهد قبلی current-only مربوط به نسخه تاریخی‌اند.

## قرارداد نسخه‌دار سؤال طبیعی Incident و ادمین — ۲۰۲۶-۱۰-۳۰
SourceSnapshot موجود اکنون semantic_version=hash:epoch و policy اجرایی همان Store دارد. generator/format-repair مجاز/validator/prepared یک snapshot درخواست را مصرف می‌کنند؛ درست پیش از executor، current admission دوباره active/epoch را بررسی می‌کند. candidateها در storage حفاظت‌شده خارج Git با CAS و os.replace منتشر می‌شوند؛ base schema_catalog.json و allowlist/روابط قبلی سقف دسترسی‌اند و تغییر نکردند. disable منتظر اتمام خواندن از قبل پذیرفته‌شده با timeout فعلی است؛ پس از ACK، snapshot قدیمی اجرا نمی‌شود؛ ادعای قطع فوری driver نداریم.
parser مشترک کدام/فعل جمع/جمله موصولی/آخرین/مرتب‌سازی را از نام و GROUP BY تفکیک می‌کند. «مهم» تأیید اولویت بالا می‌خواهد؛ «بله» همان درخواست را با حفظ قیود کامل می‌کند. نتیجه‌های Incident، list/detail تأییدشده کاتالوگ را مصرف می‌کنند. row-reference همان SessionStore و dialogue_v1 است، با opaque result_id، شناسه‌های مرتب واقعی، TTL900ثانیه/4نوبت؛ conversation/مدل مستقل، بدون ارسال رکورد به مدل. detail reread bound و escape موجود frontend حفظ است. تاریخِ view همچنان unconfirmed؛ مرتب‌سازی CreatedOn دلیل فعال‌شدن تاریخ نیست.
پنل واقعی ادمین در همان launcher است: منابع query-مجاز و راهنمای فارسی، صفحه5تایی، search/filter همان صفحه، TOP1 boolean با cache60ثانیه و تعداد نامشخص، استخراج/بازبینی/انتشار Incident و disable/rollback پایدار. منابع دیگر draft-only در API و chat هستند. دسترسی تمام APIها server-role+cookie/Origin/Host/CSRF است؛ انتخاب client مجوز نیست. هیچ provider/model/credential/timeout جدیدی تعریف نشد. گزارش شواهد، شکست‌های حفظ‌شده و محدودیت مرورگر: [SQL_AGENT_NATURAL_CATALOG_20261030.md](SQL_AGENT_NATURAL_CATALOG_20261030.md).
## وضعیت جاری Context و توسعه فروش — ۲۰۲۶-۱۰-۳۰

گزارش جاری: [SQL_AGENT_SALES_CONTEXT_20261030.md](SQL_AGENT_SALES_CONTEXT_20261030.md). حذف مرجع با پاسخ عمومی/خطا اصلاح شد؛ runtime مالک، LLM مشترک و ابزارهای داخلی را استفاده می‌کند. metadata رسمی در همان Store پیش‌نویس می‌سازد؛ شش منبع فروش هنوز وجود/نگاشت/مجوز جاری تأییدشده ندارند و فعال نشده‌اند. مسیر publish metadata رسمی به فروش اجرایی و پذیرش مالی هنوز تحویل کامل نیست. سابقه‌های پایین، شاهد نسخه و دامنه زمان خودشان هستند. RAG و تصمیم سایر حوزه‌ها پیش‌نیاز اصلاح Context نیستند.
