# مسیر عمومی پرسش CRM — شواهد ۲۰۲۶-۱۰-۲۵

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
