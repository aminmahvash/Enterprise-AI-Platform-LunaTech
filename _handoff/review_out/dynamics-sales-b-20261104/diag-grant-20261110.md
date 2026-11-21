# تشخیص خطای مجوز Reader در دمو

**۱۹ آبان ۱۴۰۵** · سرویس `18004` · نسخهٔ فریز `2492bdb`

## علت خطا

آخرین درخواست ناموفق پس از ریستارت، trace `faa5f2bd9aaf` در **۰۹:۳۹:۱۷ تهران** با PID `8364` است. درخواست شمارش تیکت از اعتبارسنجی SQL گذشت. برنامه سپس مجوزهای اتصال را بررسی کرد و پیش از ارسال SQL شمارش، `PermissionError` را در `query_execute` ثبت کرد. نتیجه `semantic_tool_failed / permission_denied` و `query_executed=false` بود. درخواست `bbd13f281502` در ۰۹:۳۸:۵۶ همین الگو را دارد. کد پیگیری اعلام‌شدهٔ `08170b3f8fd3` به رخداد ۰۹:۲۱:۱۷ با PID پیشین `6400` تعلق دارد و همان الگو را نشان می‌دهد. [trace](<C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004/trace-18004/owner-trace.jsonl>)

آخرین دستور ثبت‌شده با آخرین چک `verify_owner_readonly_surface` تطبیق دارد. این چک روی همهٔ اشیای کاربری قابل مشاهده در پایگاه CRM دنبال مجوز مؤثر `INSERT`، `UPDATE`، `DELETE`، `ALTER`، `CONTROL`، `EXECUTE`، `TAKE OWNERSHIP` یا `IMPERSONATE` می‌گردد. اگر حتی یک ردیف پیدا کند، کد برنامه `SQL_OWNER_OBJECT_WRITE_OR_EXECUTE_PERMISSION` را صادر می‌کند. این شاخه با ترتیب رخدادها و نوع استثنا سازگار است. خود کد استثنا و نام شیء در trace ذخیره نشده‌اند. پرس‌وجوی داخلی هم فقط مقدار ثابت `1` را برمی‌گرداند. بنابراین شیء یا ستون مقصر و متن اصلی SQL Server قابل استخراج نیست. در این trace هیچ SQLSTATE یا کد بومی SQL Server برای خطا ثبت نشده است. این چک بعد از بررسی ستون‌های هر ۱۸ منبع اجرا می‌شود، پس trace شاهد کمبود SELECT روی `Incident` یا ستون مشخص دیگری نیست. [چک داخلی](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql/client.py:534>)

## اشیاء و ستون‌های لازم

این جدول ستون‌های مسیر کسب‌وکار را از کاتالوگ فعال، کد و trace استخراج می‌کند. پیش‌بررسی اتصال علاوه بر این ستون‌ها، کل دامنهٔ ۱۸ منبع تأییدشده را بررسی می‌کند. `Opportunity`، `Invoice` و `Lead` با اشیای `OpportunityBase`، `InvoiceBase` و `LeadBase` یکی نیستند. `Lead` و `LeadBase` در SQL این شش سؤال استفاده نمی‌شوند.

| سؤال | شیء و ستون‌های مسیر ثبت‌شده | وضعیت فعلی Reader |
|---|---|---|
| تیکت‌های باز چند تاست؟ | `dbo.Incident` — `IncidentId, StateCode`؛ `PriorityCode` در شکل دارای اولویت | مالک SELECT کامل ویو را گزارش کرده است. بررسی مستقل فعلی انجام نشد. |
| تیکت‌های باز را نشان بده | `dbo.Incident` — `IncidentId, TicketNumber, Title, CreatedOn, OwnerIdName, CustomerIdName, PriorityCode, StateCode, StatusCode` | همان وضعیت ویوی Incident |
| نیرو فراب چند تیکت زده؟ | `dbo.Account` — `AccountId, Name`. `dbo.Incident` — `IncidentId, CustomerId, CustomerIdType`. ابزار همچنین وجود `CreatedOn` را در نگاشت کاتالوگ بررسی می‌کند. | SELECT روی Incident طبق گزارش مالک. وضعیت فعلی ستون‌های Account تأیید مستقل نشد. |
| چند فرصت باز داریم؟ | `dbo.OpportunityBase` — `OpportunityId, StatusCode` | مالک بقای دسترسی Base را گزارش کرده است. بررسی مستقل فعلی انجام نشد. |
| بزرگ‌ترین فرصت باز کدومه؟ | `dbo.OpportunityBase` — `OpportunityId, Name, EstimatedValue, StatusCode, CreatedOn` | همان وضعیت OpportunityBase |
| بیشترین مبلغ فاکتور | `dbo.InvoiceBase` — `InvoiceId, CustomerId, CustomerIdType, TransactionCurrencyId, TotalAmount`. `dbo.Account` — `AccountId, Name`. `dbo.TransactionCurrencyBase` — `TransactionCurrencyId, ISOCurrencyCode, CurrencyName`. | دسترسی Base طبق گزارش مالک. وضعیت فعلی ستون‌های Account و Baseها تأیید مستقل نشد. |

اتصال تازه با هویت ویندوز به مقصد نشست SSMS با خطای ورود `18456` رد شد. این خطا مربوط به اتصال تشخیصی است. نشست باز SSMS با Reader نبود و ابزار دسترسی متنِ قابل استفاده از ویرایشگر آن برنگرداند. در نتیجه مقایسهٔ جاری مجوزها در SQL انجام نشد. گزارش مالک و گذر درخواست ثبت‌شده از چک ستون‌ها شواهد جداگانه‌اند.

### بررسی فقط‌خواندنی در SSMS

مالک می‌تواند دستور اول را در پایگاه `LunaGroup_MSCRM` با نشست مدیریتیِ دارای دید فراداده اجرا کند. این دستور مجوزهای صریح Reader و `public` را نشان می‌دهد. سطح پایگاه یا طرح و مجوزهای ارثی نیز باید هنگام تفسیر در نظر گرفته شوند. دستور دوم فقط در نشست خود Reader معنی دارد. نتیجهٔ `0` یعنی مجوز مؤثر SELECT وجود ندارد و `NULL` می‌تواند نشانهٔ شیء یا ستونی باشد که قابل مشاهده یا معتبر نیست.

~~~sql
SELECT USER_NAME(p.grantee_principal_id) AS principal_name,
       p.class_desc, p.state_desc, p.permission_name,
       CASE WHEN p.class = 1 THEN OBJECT_SCHEMA_NAME(p.major_id)
            WHEN p.class = 3 THEN SCHEMA_NAME(p.major_id) END AS schema_name,
       CASE WHEN p.class = 1 THEN OBJECT_NAME(p.major_id) END AS object_name,
       CASE WHEN p.class = 1 AND p.minor_id > 0
            THEN COL_NAME(p.major_id, p.minor_id) END AS column_name
FROM sys.database_permissions AS p
WHERE p.grantee_principal_id IN
      (DATABASE_PRINCIPAL_ID(N'lunatech_local_reader'), DATABASE_PRINCIPAL_ID(N'public'))
  AND p.permission_name IN
      (N'SELECT', N'INSERT', N'UPDATE', N'DELETE', N'ALTER', N'CONTROL',
       N'EXECUTE', N'TAKE OWNERSHIP', N'IMPERSONATE')
ORDER BY principal_name, p.permission_name, schema_name, object_name, column_name;
~~~

~~~sql
SELECT x.object_name, c.value AS column_name,
       HAS_PERMS_BY_NAME(x.object_name, N'OBJECT', N'SELECT', c.value, N'COLUMN') AS has_select
FROM (VALUES
  (N'dbo.Incident', N'IncidentId,TicketNumber,Title,CreatedOn,OwnerIdName,CustomerIdName,PriorityCode,StateCode,StatusCode,CustomerId,CustomerIdType'),
  (N'dbo.Account', N'AccountId,Name'),
  (N'dbo.OpportunityBase', N'OpportunityId,Name,EstimatedValue,StatusCode,CreatedOn'),
  (N'dbo.InvoiceBase', N'InvoiceId,CustomerId,CustomerIdType,TransactionCurrencyId,TotalAmount'),
  (N'dbo.TransactionCurrencyBase', N'TransactionCurrencyId,ISOCurrencyCode,CurrencyName')
) AS x(object_name, columns_csv)
CROSS APPLY STRING_SPLIT(x.columns_csv, N',') AS c
ORDER BY x.object_name, c.value;
~~~

## اسکریپت و نیاز به ریستارت

[grant-reader-20261110.sql](<C:/Lunatech/review_out/grant-reader-20261110.sql>) فعلاً فقط توضیح دارد، چون هیچ کمبود SELECT برای شیء یا ستون مشخصی تأیید نشده است. GRANT اجرا نشد و اسکریپت مجوزی برای Annotation ندارد. اگر چکِ مجوز اضافی علت باشد، افزودن SELECT آن چک را برطرف نمی‌کند.

برای این خطا **ریستارت معمولاً لازم نیست**. مسیر اتصال، کانکشن مردود را می‌بندد و آن را در حافظه نگه نمی‌دارد. پس از اصلاح مجوز مؤثر، درخواست بعدی اتصال تازه می‌سازد و چک‌ها را دوباره اجرا می‌کند. این رفتار از کد به دست آمده و پس از اصلاح مجوز در این مأموریت آزمون زنده نشد. [مسیر اتصال](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_runtime.py:45>)

[SQL شش سؤال و اعداد مرجع](./sample-questions-sql.md). بخش‌هایی که trace مقدارشان را حذف کرده، در آن فایل به‌عنوان بازسازی مشخص شده‌اند.
