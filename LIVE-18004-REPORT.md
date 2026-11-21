# گزارش LIVE ۱۸۰۰۴ — text2sql-live-18004-20261110

## تصمیم

**توقف در الف۱ و ادامهٔ کار با همان build اصلی و SQL آزاد خاموش.** در چت عادی، «تیکت‌های باز را نشان بده» ۱۰ ردیف نمایش داد. Reader در همان دقیقه، با تعریف `Incident.StateCode=0`، ۱۲ ردیف برگرداند. طبق شرط توقف، چهار سؤال بعدی اجرا نشدند و هیچ cherry-pick، تغییر کد، روشن‌کردن فلگ یا گسترش scope انجام نشد. این اختلاف پیش از انتقال کد Text-to-SQL رخ داد.

۱۸۰۰۴ هنگام شروع شنونده نداشت. لانچر رسمی، همان build پیشین را با حالت عادی بالا آورد. در آخرین بررسی ۱۵:۰۶ به وقت تهران، PID `18324` و build `dd9a1f2c675d0cf7` آمادهٔ پاسخ بودند. سلامت هر شش سؤال احراز نشد و SQL آزاد برای تصمیم ساعت ۲۰ قابل تأیید نیست.

## مرحلهٔ صفر

| مورد | مقدار ثبت‌شده |
|---|---|
| شروع بررسی | ۲۰۲۶/۱۱/۱۰، حدود ۱۴:۵۸ تهران |
| worktree ۱۸۰۰۴ | `codex/dialogue-time-stage2-20261103`، تمیز، HEAD برابر `ed38d2d5ac31be69b9710e78a25ea21ebbfab345` |
| تگ پیش از تغییر | `pre-text2sql-20261110` روی همان HEAD |
| وضعیت اولیه | لانچر `running=false` و `ready=false` گزارش داد. ثبت مانده از اجرای قبل PID `17876` و build `dd9a1f2c675d0cf7` داشت. |
| فلگ اولیه و نهایی | در فایل محیط و محیط فرایند بررسی‌کننده تعریف نشده بود. build تگ مسیر SQL آزاد ندارد. راه‌اندازی الف۱ با `TEXT2SQL_ENABLED=false` انجام شد و پاسخ قابلیت نیز آن را اعلان نکرد. |
| شروع سرویس اصلی | ۱۵:۰۱:۲۰ تهران، PID `18324`، build `dd9a1f2c675d0cf7`، کد بارگذاری‌شده تأییدشده، Reader فقط‌خواندنی و ثبت مستمر فعال |
| پروفایل | `gemini-3.5-flash-lite` از فهرست پروفایل‌های مجاز ۱۸۰۰۴ صریحاً انتخاب شد و مدل اجراشده در هر دو پاسخ تأیید شد. |
| marker | فعال، مقید به پورت ۱۸۰۰۴ و همین worktree، با مسیر `C:\Lunatech\review_out\dynamics-sales-b-20261104\acceptance-budget.json` |
| scope ثبت‌شده | ۱۸ منبع و ۵۲ رابطه در `scope-baseline.json`. Reader و snapshot مؤثر همان ثبت برای کوئری‌های مرجع استفاده شدند. `Incident.IncidentId`، `TicketNumber`، `StateCode` و `CreatedOn` در scope هستند. `OpportunityBase.StateCode` در scope ثبت‌شده نیست. |

پشتیبان پیش از راه‌اندازی شامل **۵۹ فایل** است. ۵۶ فایل از state و ۳ فایل marker و دفتر پذیرش کپی شدند. SHA-256 هر فایل با مبدأ برابر بود و ACL محافظت‌شده با همان ورودی‌های مجاز تأیید شد. `owner.bin` در پشتیبان به‌صورت باینری کپی و هش شد. محتوای آن برای گزارش باز یا چاپ نشد. پشتیبان برای بازیابی خرابی است و جایگزین دفترهای مصرف‌شده نشده است. [فهرست هش‌های خصوصی](<C:/Lunatech/review_out/backup-state-20261110/pre-text2sql/sha256.json>) · [scope پشتیبان](<C:/Lunatech/review_out/backup-state-20261110/pre-text2sql/state/scope-baseline.json>)

## الف۰. بودجه

شناسهٔ فعال واقعی در دفتر `demo-20261111` بود. افزایش سقف آن ۲۰٬۰۰۰ SQL و ۱۰٬۰۰۰ Provider بود. چون ظرفیت هر دو بالاتر از ۵۰۰ بود، ثبت مأموریت بودجهٔ تازه لازم نشد.

| شمارنده | قبل | بعد از توقف | سقف و ظرفیت باقی‌مانده |
|---|---:|---:|---|
| پذیرش، SQL | ۱٬۶۲۰ | ۱٬۶۲۴ | ۲۱٬۵۸۴، باقی‌مانده ۱۹٬۹۶۰ |
| پذیرش، Provider | ۱٬۲۲۵ | ۱٬۲۲۵ | ۱۱٬۲۲۵، باقی‌مانده ۱۰٬۰۰۰ |
| پذیرش، چرخهٔ زنده | ۱۳ | ۱۳ | ۱۵، باقی‌مانده ۲ |
| دفتر native ثبت مستمر | ۳٬۷۱۰ | ۳٬۷۸۹ | سقف مستقل در این دفتر تعریف نشده است. |

افزایش native شامل ۷۵ preflight، دو SELECT مرجع و دو SELECT محصول بود. خطاهای ثبت‌شدهٔ native روی ۵۸ باقی ماندند. فرایند فعال ۲۷ تلاش SQL و **دو درخواست واقعی Gemini** ثبت کرد. سقف تشخیصی فرایند در حالت `launch_b.py start` برابر ۳۶۰ SQL و ۱۶۰ Provider است. شمارندهٔ Provider در دفتر پذیرش تغییر نکرد، چون مسیر موجود درخواست تعاملی مالک را از آن شمارنده معاف می‌کند. هیچ شمارنده‌ای صفر یا جایگزین نشد. [گارد شمارش Provider](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/trace.py:122>) · [گارد دفتر پذیرش](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/acceptance_budget.py:78>)

## الف۱. چت عادی در برابر Reader

مرجع‌ها با `SELECT` پارامتری، از Reader تأییدشده و بودجه‌دارِ ترکیب رسمی مالک اجرا شدند. چت از endpoint عادی و cookie رسمی مالک روی همان فرایند ۱۸۰۰۴ بود. هر جفت در یک دقیقه ارسال شد. اعداد صبح معیار مقایسه نبودند. شماره‌های واقعی تیکت در گزارش نیامده‌اند.

| سؤال | request id | مدل اجراشده | خروجی مرجع | خروجی چت | زمان تهران و مدت | وضعیت |
|---|---|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `dcc7abfc7905` | `gemini-3.5-flash-lite` | ۱۲ | ۱۲، HTTP 200 | ۱۵:۰۴:۲۴، مرجع ۳۹۸ ms، چت ۲٬۸۱۶٫۵۸ ms | برابر |
| تیکت‌های باز را نشان بده | `21bd264c27cc` | `gemini-3.5-flash-lite` | ۱۲ ردیف، بدون truncation | ۱۰ ردیف، HTTP 200. چندمجموعهٔ شمارهٔ تیکت‌ها یکسان نبود. | ۱۵:۰۶:۰۵، مرجع ۳۹۰ ms، چت ۲٬۹۸۶٫۱۲ ms | نابرابر |
| نیرو فراب چند تیکت زده؟ | — | — | — | پس از توقف اجرا نشد | — | قابل‌مقایسه نیست |
| چند فرصت باز داریم؟ | — | — | — | پس از توقف اجرا نشد | — | قابل‌مقایسه نیست |
| بزرگ‌ترین فرصت باز کدومه؟ | — | — | — | پس از توقف اجرا نشد | — | قابل‌مقایسه نیست |
| بیشترین مبلغ فاکتور | — | — | — | پس از توقف اجرا نشد | — | قابل‌مقایسه نیست |

### کوئری‌های مرجع برای SSMS

`DECLARE` فقط برای بازتولید در SSMS است. به Reader برنامه فقط SELECT با پارامتر bind‌شدهٔ `0` ارسال شد.

```sql
DECLARE @StateCode int = 0;
SELECT COUNT_BIG(i.IncidentId) AS TicketCount
FROM [dbo].[Incident] AS i
WHERE i.StateCode = @StateCode;
```

```sql
DECLARE @StateCode int = 0;
SELECT TOP (50) i.TicketNumber
FROM [dbo].[Incident] AS i
WHERE i.StateCode = @StateCode
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
```

trace درخواست دوم، اجرای یک پرس‌وجوی فهرست `Incident` با `TOP`، قید `StateCode` و مرتب‌سازی بر اساس `CreatedOn` و `IncidentId` را ثبت کرد. مقدار عددی `TOP` در trace عمداً ماسک شده است. مقدار پیش‌فرض ۱۰ در مسیر فهرست فعلی وجود دارد و با خروجی ۱۰ ردیفی سازگار است. این علت محتمل است و مقدار واقعی `TOP` از trace استخراج نشده است. [incident_natural.py:41](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/incident_natural.py:41>) · [owner_tools.py:159](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_tools.py:159>)

## مراحل بعد و سؤال‌های دمو

- **الف۲ تا الف۴ اجرا نشدند.** HEAD و worktree ۱۸۰۰۴ در آخرین بررسی همان نسخهٔ اولیه و تمیز بودند. commitی برای revert وجود ندارد. ریستارت دیگری پس از اختلاف انجام نشد.
- **ب اجرا نشد.** الف به پایان نرسید. review، enroll، `EXECUTE AS` و GRANT/REVOKE انجام نشدند.
- **سؤال امن بر اساس شواهد این مأموریت** فقط «تیکت‌های باز چند تاست؟» در **چت عادی** است. عدد ۱۲ نتیجهٔ لحظهٔ آزمایش بود.
- **سؤال‌های خارج از فهرست امن دمو** «تیکت‌های باز را نشان بده» به‌دلیل اختلاف، و «نیرو فراب چند تیکت زده؟»، «چند فرصت باز داریم؟»، «بزرگ‌ترین فرصت باز کدومه؟» و «بیشترین مبلغ فاکتور» به‌دلیل اجرا نشدن پس از توقف هستند.
- **تمام سؤال‌های حالت SQL آزاد** از فهرست دمو خارج‌اند. گروه ۱ شامل «تیکت‌های باز چند تاست؟»، «تیکت‌های باز را نشان بده»، «نیرو فراب چند تیکت زده؟»، «فاکتورهای نیرو فراب پاسارگاد»، «مشتری‌هایی که بیشترین تیکت را دارند» و «شمارهٔ تلفن اصلی نیروفراب» است. گروه ۲ شامل «فرصت‌های باز»، «بزرگ‌ترین فرصت باز»، «بیشترین مبلغ فاکتور ریالی»، «مخاطب‌های نیرو فراب» و «شماره‌های کامل شرکت» است.

۱۸۰۰۱، `launcher.bat`، فایل محیط، مجوزهای SQL و محتوای CRM تغییر نکردند. هیچ داده‌ای از Annotation خوانده نشد.
---

## تکمیل ۱۸۰۰۴ · `text2sql-complete-18004-20261110` · ۲۰۲۶/۱۱/۱۰

**برای دموی ۲۰۲۶/۱۱/۱۲، چهار سؤال چت عادی با مرجع Reader همان دقیقه برابر بودند.** فهرست تیکت‌های باز اکنون هر ۱۲ ردیف را با ترتیب مرجع برمی‌گرداند. دو سؤال فرصت فروش با تعریف مصوب قابل مقایسه نبودند. SQL آزاد در وضعیت کنونی قابل ارائه نیست. دفتر پذیرش فعال است و گارد مسیر جدید در این وضعیت پیش از Reader و Gemini متوقف می‌شود. سرویس ۱۸۰۰۴ با فلگ خاموش و چت عادی فعال باقی ماند.

### ۱. فهرست تیکت‌های باز

- trace قبلی `1b295c636785`، درخواست `21bd264c27cc`، پیشنهاد معنایی `incident/list`، فیلتر `StateCode`، پرس‌وجوی دارای `COUNT_BIG(*) OVER ()` و خروجی ۱۰ ردیف را ثبت کرده بود. مقدار `TOP` در trace ماسک شده است. در کد مبدأ `ed38d2d`، `owner_tools.py:375` مقدار غایب را با ۱۰ پر می‌کرد و `owner_tools.py:159` نیز همان پیش‌فرض را داشت. این همان مسیر دارای window count برای درخواست عمومی است.
- `0f89fcc` تعداد غایب فهرست عمومی تیکت را به سقف موجود مالک وصل می‌کند. مقدار ۵۰ در ثابت تنظیمات متمرکز شد. تعداد صریح کاربر همچنان با سقف محدود می‌شود. فهرست و شمارش همان predicate مصوب باز را به‌کار می‌برند. window count تعداد کل را قبل از `TOP` می‌دهد و از ستون‌های نمایش حذف می‌شود. اگر ردیف‌ها بیشتر باشند، متن پاسخ و زیرنویس جدول «۵۰ مورد از N» را نشان می‌دهند.
- آزمون رگرسیون با SQLite در حافظه، همان سازندهٔ SQL و validator و دادهٔ مصنوعی را برای ۱۲، ۵۰ و ۵۷ تیکت باز، دو تیکت غیر‌باز در هر نمونه و تعداد صریح ۳ اجرا کرد. نتیجهٔ زنده برای ۱۲ ردیف از HTTP واقعی ۱۸۰۰۴ است. آزمون بیش از ۵۰ آفلاین بود.
- مسیر فهرست نمایشی در مرورگر جداگانه اجرا نشد. جدول API، ترتیب و زیرنویس از پاسخ زنده استخراج و آزمون‌های فرانت‌اند جداگانه اجرا شدند.

[سقف تنظیمات](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/core/config.py:18>) · [پرس‌وجوی فهرست](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_tools.py:160>) · [درخواست معنایی](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_tools.py:384>) · [آزمون رگرسیون](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/test_owner_general_chat.py:60>)

### ۲. کامیت‌های اعمال‌شده

| مبدأ | کامیت ۱۸۰۰۴ | تغییر |
|---|---|---|
| — | `0f89fcc` | سقف فهرست و آزمون رگرسیون |
| `16d2444` | `affec5d` | پایهٔ Text-to-SQL |
| `7d3feb3` | `c693ba4` | مقیدکردن کاتالوگ به scope مالک |
| `a1ae2c6` | `9ae0640` | مسیر و نشست مالک، دفتر و گاردها |
| `6203984` | `9386d03` | قابلیت UI و انتخاب مدل |
| `9267896` | `61944b1` | آزمون‌های wire و UI |

هر پنج cherry-pick بدون تعارض انجام شد. Git دو فایل مشترک را خودکار ادغام کرد. worktree پس از انتقال تمیز بود. تگ پشتیبان `pre-text2sql-20261110` و بکاپ خصوصی ۵۹ هش همان پشتیبان قبلی‌اند. [WIRE-REPORT](<C:/Lunatech/review_out/dynamics-text2sql-20261110/WIRE-REPORT.md>)

### ۳. چت عادی، فلگ خاموش

ریستارت رسمی با `launch_b.py start` و `TEXT2SQL_ENABLED=false` انجام شد. PID `13632`، build `bed8922655bde7f1`، runtime `b636443af1c94b1a`. scope مالک فعال بود و `/api/local-pilot` اتصال Reader را آماده و فقط‌خواندنی و قابلیت SQL آزاد را غایب گزارش کرد. مدل موفق هر پاسخ جدول `gemini-3.5-flash-lite` بود و صریح از پروفایل موجود انتخاب شد. زمان‌ها تهران و مدت‌ها مرجع / چت هستند.

| سؤال | Request ID | ساعت | مدت مرجع / چت | خروجی Reader | خروجی چت | وضعیت |
|---|---|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `5ecf7584ae70` | ۱۵:۲۴:۰۲ | ۳۹۰ / ۷٬۷۶۶ ms | ۱۲ | ۱۲ | برابر |
| تیکت‌های باز را نشان بده | `3e3f33d62c8d` | ۱۵:۲۴:۱۰ | ۵۰۰ / ۳٬۱۵۶ ms | ۱۲ ردیف | ۱۲ ردیف، عضویت و ترتیب شماره‌های تیکت برابر، زیرنویس نمایش همهٔ ۱۲ مورد | برابر |
| نیرو فراب چند تیکت زده؟ | `642c950e4683` | ۱۵:۲۴:۱۵ | ۴۲۲ / ۴٬۵۰۰ ms | دو صورت کوتاه نام در جست‌وجوی دقیق حسابی نداد | ۵۱۷ | در انتظار SSMS مالک در این اجرا |
| نیرو فراب چند تیکت زده؟، تکرار با مرجع هویتی | `43035facc756` | ۱۵:۲۵:۳۶ | ۷۹۷ / ۳٬۴۶۸ ms | حساب یکتا و ۵۱۷ | ۵۱۷ و نام همان حساب | برابر |
| چند فرصت باز داریم؟ | `daa6bf550e6c` | ۱۵:۲۴:۲۰ | — / ۱۵٬۴۰۶ ms | `Opportunity.StateCode` در scope ثبت‌شده غایب است | ۳۵ با `StatusCode IN (?, ?)` | در انتظار SSMS مالک، ممنوع در دمو |
| بزرگ‌ترین فرصت باز کدومه؟ | `4395935d9d9f` | ۱۵:۲۴:۳۵ | — / ۳٬۱۷۲ ms | همان مانع scope | ۱۳٬۳۳۰٬۰۰۰٬۰۰۰ بر پایهٔ `EstimatedValue` و `StatusCode IN (?, ?)` | در انتظار SSMS مالک، ممنوع در دمو |
| بیشترین مبلغ فاکتور، اجرای نخست | `ba787199f1cc` | ۱۵:۲۵:۰۱ | ۳۹۱ / ۵٬۸۱۲ ms | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | Gemini در دو تلاش داخلی HTTP 503 داد. SQL محصول اجرا نشد. | بدون مقایسه |
| بیشترین مبلغ فاکتور، تکرار | `78dc3fd62a71` | ۱۵:۲۶:۲۱ | ۴۰۶ / ۶٬۸۵۹ ms | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | برابر |

برای فرصت‌ها، template ثبت‌شده در traceهای `f5971e92cd60` و `2ea223854b38` ستون `StatusCode` را نشان می‌دهد. مطابقت ظاهری اعداد با مرجع قدیمی، برابری با `StateCode=0` در آن دقیقه را ثابت نمی‌کند. Reader در گارد ثبت‌شده برای اجرای این مرجع به همان ستون در scope برنامه نیاز دارد. مجوز SQL مستند روی ستون با scope اجرای برنامه متفاوت است. [دامنهٔ مجوز Reader](<C:/Lunatech/review_out/dynamics-sales-b-20261104/fix-grant-scope-20261110.md>) · [شواهد شش سؤال](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/live-flag-off.jsonl>) · [مرجع هویتی نیرو فراب](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/live-company-reference.jsonl>) · [تکرار فاکتور](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/live-invoice-retry.jsonl>)

#### SQL مرجع SSMS

`DECLARE`، کنترل یکتایی و جداکننده‌های زیر برای SSMS هستند. مسیر Reader فقط SELECT با پارامترهای bind‌شده اجرا کرد. نمونه‌های فرصت برای مقایسهٔ مالک آمده‌اند و در این مأموریت اجرا نشدند.

```sql
DECLARE @StateCode int = 0;
SELECT COUNT_BIG(i.IncidentId) AS n
FROM dbo.Incident AS i WHERE i.StateCode = @StateCode;

SELECT TOP (50) i.TicketNumber, COUNT_BIG(*) OVER () AS n
FROM dbo.Incident AS i WHERE i.StateCode = @StateCode
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
```

```sql
DECLARE @Name1 nvarchar(160) = N'نیرو فراب پاسارگاد';
DECLARE @Name2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @AccountId uniqueidentifier, @Matches bigint;
SELECT @AccountId = c.AccountId, @Matches = COUNT_BIG(*) OVER ()
FROM (
    SELECT TOP (2) a.AccountId, a.Name FROM dbo.Account AS a
    WHERE a.Name IN (@Name1, @Name2)
    ORDER BY a.AccountId
) AS c;
IF COALESCE(@Matches, 0) <> 1
    THROW 51000, N'حساب باید یکتا باشد.', 1;
DECLARE @AccountType int = 1;
SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i
WHERE i.CustomerId = @AccountId AND i.CustomerIdType = @AccountType;
```

در مرجع نخست همان SELECT جست‌وجو با `N'نیرو فراب'` و `N'نیروفراب'` به کار رفت و خالی بود. برای اجرا از سمت برنامه، حساب یکتا در حافظه استخراج شد.

```sql
DECLARE @StateCode int = 0;
SELECT COUNT_BIG(o.OpportunityId) AS n
FROM dbo.OpportunityBase AS o WHERE o.StateCode = @StateCode;
SELECT MAX(o.EstimatedValue) AS amount
FROM dbo.OpportunityBase AS o WHERE o.StateCode = @StateCode;

SELECT MAX(i.TotalAmount) AS amount FROM dbo.InvoiceBase AS i;
```

### ۴. SQL آزاد و توقف گارد

ظرفیت پیش از اجرا ۱۹٬۹۶۰ SQL و ۱۰٬۰۰۰ Provider بود. ثبت مأموریت جدید شرط لازم نداشت. marker فعال برای worktree همین پورت، `activate_runtime` را به دفتر پذیرش وصل می‌کند. `install_live.authorized` وقتی `runtime_ledger_active()` درست باشد، `budget_conflict` می‌دهد. آزمون آفلاین با همین وضعیت، رد پیش از هر SQL و Provider را ثابت کرد. ریستارت با فلگ روشن و مقایسهٔ دوبارهٔ شش سؤال در آن وضعیت انجام نشد. گارد و marker حفظ شدند و دفتر SQLite حالت SQL آزاد ایجاد نشد. [فعال‌سازی دفتر پذیرش](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/acceptance_budget.py:5>) · [گارد مسیر](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/live.py:94>) · [آزمون گارد](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/test_text2sql_wire.py:198>)

| سؤال SQL آزاد | Request ID | مدل | SQL/DECLARE | کوئری و خروجی مرجع | نتیجه | زمان | وضعیت |
|---|---|---|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| تیکت‌های باز را نشان بده | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| نیرو فراب چند تیکت زده؟ | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| فاکتورهای نیرو فراب پاسارگاد | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| مشتری‌هایی که بیشترین تیکت را دارند | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| شمارهٔ تلفن اصلی نیروفراب | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| فرصت‌های باز | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| بزرگ‌ترین فرصت باز | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| بیشترین مبلغ فاکتور ریالی | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| مخاطب‌های نیرو فراب | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |
| شماره‌های کامل شرکت | — | — | — | — | اجرا نشد | — | در انتظار SSMS مالک |

### ۵. پیشنهاد scope برای بررسی مالک

baseline، کاتالوگ اجرایی و semantic catalog در هش scope ثبت موجود دخیل‌اند. `review` سند هش‌دار می‌نویسد. `enroll` تأیید تعاملی مالک را می‌خواهد. مسیر `--configure-owner` برای ثبت continuous، تغییر هش scope را با `OWNER_SCOPE_REAPPROVAL_REQUIRED` رد می‌کند. CLI زیر مسیر رسمی **review و ثبت زمان‌دار** را نشان می‌دهد. جایگزین مستقیم ثبت continuous فعلی نیست. آماده‌سازی scope جدید و راه رسمی تأیید مجدد continuous باید جداگانه تعیین شوند. روی state فعال اجرا نشد. [سقف ثبت](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:95>) · [ثبت زمان‌دار](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:207>) · [چک continuous](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:327>)

پس از آماده‌شدن scope پیشنهادی در پنجرهٔ نگهداری، مالک باید نام فیزیکی، ستون‌ها، روابط، قرارداد `StateCode=0`، ارز از `ISOCurrencyCode`، تشخیص نوع رابطهٔ Contact و سیاست masked Account.Description را در سند review بسنجد. `Description` خام از پیش‌نویس مجوز کنار گذاشته شد تا نمایش ماسک‌شده از مسیر جداگانه تأیید شود. فایل SQL فقط پیش‌نویس غیرفعال است و REVOKE صرفاً برای مجوزهای تازهٔ ثبت‌شده پیشنهاد شده است. ستون‌های از قبل مجاز در rollback نباید حذف شوند. [پیش‌نویس GRANT و REVOKE](<C:/Lunatech/review_out/dynamics-text2sql-20261110/grant-text2sql-20261110.sql>)

```powershell
$py = 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
$wt = 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree'
$review = 'C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\text2sql-scope-review-20261110.json'
$launch = 'C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
$withLauncherEnv = @'
import json, os, subprocess, sys
from pathlib import Path
from dotenv import dotenv_values
launch, worktree = (Path(value) for value in sys.argv[1:3])
canonical = Path(sys.executable).resolve().parents[3]
sys.path.insert(0, str(canonical / 'backend'))
from app.core.config import get_settings
settings = get_settings()
env = dict(os.environ)
env.update({k: v for k, v in dotenv_values(canonical / '.env').items() if v is not None})
for field in ('data_dir', 'upload_dir', 'vector_store_path'):
    value = Path(getattr(settings, field))
    env[field.upper()] = str(value if value.is_absolute() else (canonical / value).resolve())
env.pop('PYTHONPATH', None)
env['LUNATECH_OWNER_STATE_DIR'] = json.loads((launch.parent / 'isolated-state.json').read_text())['path']
env['LUNATECH_ACCEPTANCE_BUDGET'] = str(launch.parent / 'acceptance-budget.json')
env['TEXT2SQL_ENABLED'] = 'false'
command = [sys.executable, '-B', str(worktree / 'backend/run_owner_pilot.py'), '--port', '18004', *sys.argv[3:]]
raise SystemExit(subprocess.run(command, cwd=worktree, env=env).returncode)
'@
& $py -B -c $withLauncherEnv $launch $wt --review-enrollment $review
# فقط برای ثبت زمان‌دارِ مجاز و در پنجرهٔ نگهداری، پس از بررسی مالک
& $py -B -c $withLauncherEnv $launch $wt --no-browser --enroll-review $review
```

فرمان دوم با مجوز ثبت‌شدهٔ فعالِ زمان‌دار هم‌پوشانی را رد می‌کند. هیچ review، enroll، GRANT، REVOKE یا تغییر کاتالوگ فعال انجام نشد.

### تصمیم دمو و بازگشت

- **امن برای دمو در چت عادی با فلگ خاموش** «تیکت‌های باز چند تاست؟»، «تیکت‌های باز را نشان بده»، «نیرو فراب چند تیکت زده؟» و «بیشترین مبلغ فاکتور». برابری فقط مربوط به زمان ثبت‌شده است. برای سؤال آخر یک خطای موقت Gemini ثبت شد.
- **ممنوع در دمو** «چند فرصت باز داریم؟» و «بزرگ‌ترین فرصت باز کدومه؟» در چت عادی، و هر ۱۱ سؤال جدول SQL آزاد در آن حالت.
- برای بازکردن همان ۱۸۰۰۴، `launch_b.py open` از مسیر زیر با فلگ خاموش. اگر نیاز به ریستارت است، ابتدا `stop` و بعد از آزادشدن پورت `start` یا `open` را بزنید. اکنون ریستارت برای خاموش‌کردن فلگ لازم نیست.
- برای برگشت کد wire و حفظ اصلاح فهرست، با worktree تمیز پنج کامیت wire را از جدید به قدیم revert کنید. برای برگشت کامل کار این مأموریت، `0f89fcc` را هم پس از آن‌ها revert کنید. دفترها از پشتیبان جایگزین نمی‌شوند.

```powershell
$env:TEXT2SQL_ENABLED = 'false'
$py = 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
$launch = 'C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
$wt = 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree'
# فقط در صورت نیاز به بازگشت کد و با worktree تمیز
git -C $wt revert --no-edit 61944b1 9386d03 9ae0640 c693ba4 affec5d
# برای بازگشت کامل این مأموریت، پس از revertهای بالا
# git -C $wt revert --no-edit 0f89fcc
& $py -B $launch stop
# پس از آزاد شدن پورت 18004
& $py -B $launch open
```

### آزمون‌ها و مصرف نهایی

| شاهد آفلاین | خط مبنای `demo-freeze-20261111b` | ۱۸۰۰۴ پس از تغییر |
|---|---:|---:|
| فرمان‌های backend | ۱۰۳ | ۱۰۵ |
| فرمان‌های با خروجی ناموفق | ۴۸ | ۴۸ |
| failure گزارش‌شده | ۸۹ | ۸۹ |
| error گزارش‌شده | ۱۱ | ۱۰ |
| آزمون‌های unittest اجراشده | ۶۷۳ | ۷۰۳ |

فهرست ۴۸ اسکریپت با خروجی ناموفق در دو اجرا یکسان است. تنها تغییر در شمار خطاهای اسکریپت‌های مشترک، کاهش یک error در `test_owner_general_chat.py` بود. آزمون تازهٔ فهرست و هر چهار زیرآزمون آن موفق بودند. `test_fix_i_offline.py` شش آزمون، Text-to-SQL بیست‌وسه آزمون، wire شش آزمون و frontend سی‌ویک آزمون موفق داشتند. build فرانت‌اند و build لانچر مالک انجام شدند. اجرای backend آفلاین با منع ODBC، شبکهٔ خارجی و خواندن .env بود. [مقایسه با تگ](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/tag-full-summary.log>) · [اجرای کامل فعلی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/complete-full-summary.log>) · [آزمون‌های اختصاصی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/complete-wire-targeted/selected-results.json>)

| دفتر | شروع | پایان | سقف و مانده |
|---|---:|---:|---|
| پذیرش، تلاش SQL شمارش‌شده | ۱٬۶۲۴ | ۱٬۶۴۴ | ۲۱٬۵۸۴، مانده ۱۹٬۹۴۰ |
| پذیرش، Provider شمارش‌شده | ۱٬۲۲۵ | ۱٬۲۲۵ | ۱۱٬۲۲۵، مانده ۱۰٬۰۰۰ |
| پذیرش، چرخه | ۱۳ | ۱۳ | ۱۵، مانده ۲ |
| native ثبت continuous | ۳٬۷۸۹ | ۳٬۹۰۹ | سقف مستقل ندارد |
| دفتر wire | ایجاد نشده | ایجاد نشده | ۰ تلاش SQL آزاد و ۰ تلاش Provider در این مسیر |

افزایش ۱۲۰ تلاش native شامل ۱۰۰ عملیات preflight معاف از شمارندهٔ پذیرش، ۱۳ تلاش SQL چت و ۷ SELECT مرجع بود. فرایند فعال در پایان ۳۸ تلاش native ثبت کرده بود که ۲۵ مورد آن preflight شروع سرویس بود. این فرایند ۱۱ تلاش واقعی Provider ثبت کرد. گارد موجود تعامل مالک را از دفتر پذیرش Provider معاف می‌کند. سقف تشخیصی فرایند `start` برابر ۳۶۰ SQL و ۱۶۰ Provider بود. مأموریت فعال دفتر پذیرش `demo-20261111` باقی ماند. [سیاست ثبت شمارنده](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/trace.py:122>)

۱۸۰۰۴ در پایان ready و دارای مجوز فعال بود. HEAD `61944b1` و worktree تمیز بود. `18001`، `launcher.bat`، `.env`، ثبت مالک و تاریخچهٔ دفترها حفظ شدند. بررسی نهایی مالک در SSMS همچنان باقی است.

---

## مأموریت `text2sql-budget-live-18004-20261110` · ۲۰۲۶/۱۱/۱۰

### وضعیت روی دیسک پیش از تغییر

`git status --short --branch` فقط `## codex/dialogue-time-stage2-20261103` را نشان داد. worktree تمیز بود.

```text
61944b1 Test owner SQL mode and budget guards offline
9386d03 Use owner capability and model selection in SQL mode
9ae0640 Wire gated SQL mode through the existing 18004 owner runtime
c693ba4 Bind reviewed Text-to-SQL catalog to the existing owner scope
affec5d Add isolated catalog-driven Text-to-SQL pilot on 18006
0f89fcc Show full open incident lists up to the owner row cap
ed38d2d chore: demo-20261111 budget mission
2492bdb freeze: demo sample questions
22dbe0e merge: ui-redesign 7aa394c into fix-i 55f8946
7aa394c Redesign owner CRM chat and add offline demo preview
55f8946 fix(budget): fix-i exempt interactive owner and local models from provider ceilings and preserve owner list followups
636c6b4 fix(dialogue): fix-h disambiguation continuation, spacing normalization, named latest, list after count, and restore Persian error strings
d97169d fix(dialogue): persist list reference across single-record queries and disambiguate owner vs customer (fix-g)
2b9b981 fix(badge): add executed_model and executed_provider to TurnPlan dataclass
4ec2e59 fix(groq): stabilize gpt-oss-120b execution and error reporting
```

`git range-diff` تطبیق پنج patch را تأیید کرد. `16d2444 → affec5d`، `7d3feb3 → c693ba4`، `a1ae2c6 → 9ae0640`، `6203984 → 9386d03`، `9267896 → 61944b1`. اصلاح فهرست `0f89fcc` از قبل وجود داشت. تگ `pre-text2sql-20261110` به `ed38d2d5ac31be69b9710e78a25ea21ebbfab345` اشاره داشت و پوشهٔ بکاپ و فایل manifest آن موجود بودند. PID قبلی `13632`، build `bed8922655bde7f1`، runtime `b636443af1c94b1a` بود. همان فرایند از مشاهدهٔ قبلی با فلگ خاموش برقرار مانده بود. [بکاپ خصوصی](<C:/Lunatech/review_out/backup-state-20261110/pre-text2sql/sha256.json>)

### اصلاح بودجه و قرارداد مرجع

- `37055f6` شرط قبلی `if runtime_ledger_active(): raise BudgetError("budget_conflict")` در `live.py:94–95` نسخهٔ `61944b1` را با شمارش از طریق مسیر رسمی `reserve` جایگزین کرد. در حالت دفتر پذیرش فعال، همان hook نزدیک ارسال یک رزرو برای هر تلاش انجام می‌دهد. معافیت Provider تعاملی در چت عادی حفظ شد. حالت SQL آزاد تحت همان سقف پذیرش حساب می‌شود. شمارندهٔ native و بررسی اتصال Reader مستقل و برقرارند. بسته‌شدن یا تغییر marker از رزرو SQL آزاد جلوگیری می‌کند. دفتر wire فقط در نبود دفتر پذیرش مصرف ثبت می‌کند. [Meter](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/live.py:18>) · [Provider](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/trace.py:137>) · [SQL](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/trace.py:171>) · [دفتر پذیرش](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/acceptance_budget.py:29>)
- `51e5212` قراردادهای مرجع را برای هر مفهوم به ستون‌ها و رابطهٔ لازم متصل کرد. «فرصت باز» بدون `StateCode` پیش از ارسال رد می‌شود. مسیر معنایی داخلی هم اجازهٔ جایگزین کردن `StatusCode` را در درخواست باز نمی‌دهد. برای مبلغ ریالی، مخاطب مرتبط و شماره‌های کامل، مجوز ستون‌ها و رابطه در projection همان مسیر بررسی می‌شود. [قراردادهای مرجع](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/concept_scope.py>) · [چت عادی](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/services/chat_service.py:3549>)
- مرحلهٔ آفلاین بودجه، پذیرش و سازگاری چت ۲۵ آزمون موفق داشت. مرحلهٔ قرارداد مرجع و validator مجموعاً ۳۵ آزمون موفق داشت. تست پرچم خاموش سطح API و capabilities تگ را بررسی می‌کند. اصلاح قرارداد مرجع فرصت، تفاوت درخواستی رفتار چت عادی است. [شاهد بودجه](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/budget-live-targeted/selected-results.json>) · [شاهد مرجع](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/budget-live-scope/selected-results.json>)


### چت عادی با فلگ خاموش و روشن

مدل صریح انتخاب‌شده `gemini-3.5-flash-lite` بود. برای ردهای قبل از dispatch مدل اجرا نشد. PID خاموش `1860`، PID روشن `3720` و build هر دو `334e5a3198429ea8` بود. کوئری‌های مرجع همان بخش «SQL مرجع SSMS» در مأموریت قبل‌اند. زمان ارسال به وقت تهران است.

| سؤال | خاموش، request id و زمان | روشن، request id و زمان | مرجع و نتیجه در هر دو حالت | وضعیت |
|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `86bc302b196e` ۱۵:۵۲:۲۶ | `be5894d87ad5` ۱۵:۵۵:۰۷ | ۱۲ | برابر |
| تیکت‌های باز را نشان بده | `7810485df30d` ۱۵:۵۲:۳۰ | `ee16c24f25e5` ۱۵:۵۵:۱۱ | ۱۲ ردیف و همان ترتیب شماره‌ها | برابر |
| نیرو فراب چند تیکت زده؟ | `2e13180303ef` ۱۵:۵۳:۰۲ | `4de3a65204b6` ۱۵:۵۵:۱۵ | ۵۱۷ روی همان حساب یکتا | برابر |
| چند فرصت باز داریم؟ | `83ef56010ffe` ۱۵:۵۳:۱۰ | `d5f78a3346f2` ۱۵:۵۵:۱۹ | ستون `StateCode` در scope نیست، هیچ عددی برنگشت | رد امن |
| بزرگ‌ترین فرصت باز کدومه؟ | `17ee9e156a09` ۱۵:۵۳:۱۱ | `9e601e6f1f04` ۱۵:۵۵:۲۰ | همان مانع scope، هیچ مبلغی برنگشت | رد امن |
| بیشترین مبلغ فاکتور | `84d42fc58124` ۱۵:۵۴:۰۱ | `8cda21f236fc` ۱۵:۵۵:۲۱ | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | برابر |

درخواست اول فاکتور با فلگ خاموش `65665a5c3d75` در ۱۵:۵۳:۱۲ با خطای موقت `gemini_service_error` پاسخ داد. مرجع همان دقیقه ۷٬۹۷۰٬۰۰۰٬۰۰۰ بود. همان سؤال یک بار با مرجع تازه تکرار شد. [خاموش](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-off.jsonl>) · [تکرار](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-off-retry.jsonl>) · [روشن](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-on-ordinary.jsonl>)


### نخستین اجرای SQL آزاد

حالت SQL آزاد از مسیر واقعی مالک، با فلگ سرور روشن و `enabled=true` روی API اجرا شد. پروفایل Gemini صریح انتخاب شد. این آزمون HTTP است. تعامل مرورگر جداگانه آزمایش نشد. اجرای نخست ۸ تلاش Provider و یک خواندن شناسایی حساب در خود مسیر SQL آزاد داشت. هیچ پاسخ جدولی نهایی به کاربر برنگشت. دفتر پذیرش در این بازه با احتساب مرجع‌ها از ۱٬۶۷۱/۱٬۲۲۵ به ۱٬۶۸۲/۱٬۲۳۳ رسید. ۱۰ تلاش SQL برای مرجع مستقل و یک تلاش برای lookup محصول ثبت شد.

| سؤال | request id · مدل اجراشده | ساعت تهران · زمان پاسخ | SQL پاسخ | مرجع Reader | نتیجه | وضعیت |
|---|---|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `5fb0cc61-2a74-4029-af0c-d2b22dce7d55` · Gemini | ۱۵:۵۶:۰۱ · ۶٫۵۶ ثانیه | — | شمارش باز ۱۲ | ابهامِ اعلام‌شدهٔ مدل، بدون عدد | در انتظار SSMS مالک |
| تیکت‌های باز را نشان بده | `22e601ba-d5cf-4c82-8281-1cba652f9be0` · — | ۱۵:۵۶:۰۹ · ۲٫۲۰ ثانیه | — | ۱۲ ردیف | خطای Provider در طرح اولیه | در انتظار SSMS مالک |
| نیرو فراب چند تیکت زده؟ | `615b46f5-3f2d-43c3-840d-9b27e86be55b` · — | ۱۵:۵۶:۱۲ · ۱٫۸۳ ثانیه | — | ۵۱۷ | خطای Provider در طرح اولیه | در انتظار SSMS مالک |
| فاکتورهای نیرو فراب پاسارگاد | `6ed882a6-4abb-43c0-bb40-c4bdd12f3f3b` · Gemini | ۱۵:۵۶:۱۶ · ۶٫۸۴ ثانیه | فقط lookup حساب، بدون SQL جواب | ۲ فاکتور | رد با دلیل نامرتبط تلفن کامل | رد امن |
| مشتری‌هایی که بیشترین تیکت را دارند | `7210a33f-4d82-4c26-9739-33a0900c06e5` · Gemini | ۱۵:۵۶:۲۳ · ۱۱٫۳۵ ثانیه | — | بیشترین شمارش ۵۱۷ | خطای Provider هنگام تولید | در انتظار SSMS مالک |
| شمارهٔ تلفن اصلی نیروفراب | `34c82135-657f-4e40-8b00-0b6b49d2a4ec` · Gemini | ۱۵:۵۶:۳۶ · ۲٫۴۱ ثانیه | — | تلفن اصلی موجود است. مقدار خصوصی است. | رد با قرارداد تلفن کامل | رد امن |
| فرصت‌های باز | `402c8b1c-42b0-4064-8fe1-0059a8021869` · — | ۱۵:۵۶:۳۹ · ۰٫۲۱ ثانیه | — | `StateCode` در scope نیست | رد قبل از dispatch | رد امن |
| بزرگ‌ترین فرصت باز | `8406a430-6279-4759-accc-59e6794c84fd` · — | ۱۵:۵۶:۴۰ · ۰٫۲۲ ثانیه | — | `StateCode` در scope نیست | رد قبل از dispatch | رد امن |
| بیشترین مبلغ فاکتور ریالی | `d854f569-dd39-43a6-ac44-45a45febc4ee` · — | ۱۵:۵۶:۴۱ · ۰٫۲۳ ثانیه | — | ۷٬۹۷۰٬۰۰۰٬۰۰۰ با `ISOCurrencyCode` | رابطه و ارز در projection SQL آزاد فعال نیستند | رد امن |
| مخاطب‌های نیرو فراب | `ed8e726b-3086-4650-8018-31ee61609bdb` · — | ۱۵:۵۶:۴۲ · ۰٫۳۳ ثانیه | — | رابطهٔ نوع‌دار مصوب در scope نیست | رد قبل از dispatch | رد امن |
| شماره‌های کامل شرکت | `35f0c745-2129-493a-890e-fa9ea9ce0d8b` · — | ۱۵:۵۶:۴۲ · ۰٫۲۲ ثانیه | — | ستون‌ها و رابطهٔ فهرست کامل در scope نیستند | رد قبل از dispatch | رد امن |

«Gemini» در جدول همان `gemini-3.5-flash-lite` است. خط تیره در ستون مدل یعنی پاسخ مدل قابل ثبت نبود یا مدل اصلاً فراخوانی نشد. وضعیت «رد امن» برای دو دلیل نامرتبط یعنی داده یا عددی صادر نشد. آن دو مورد پاسخ مناسب برای دمو نبودند. [شاهد دور اول](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-on-sql.jsonl>)

#### SELECTهای مستقل برای SSMS

برای شمارش، فهرست باز، شناسایی یکتای حساب، شمارش نیرو فراب و فرصت به کوئری‌های بخش قبلی همین گزارش رجوع کنید. در اجرای زنده، هر مقدار با پارامتر bind‌شده به Reader رسید. پس از اثبات یکتایی، از همان `@AccountId` در دو SELECT زیر استفاده می‌شود. برای سؤال‌های فرصت و مخاطب و تلفن کامل، نبود مجوز یا رابطه مانع اجرای مرجع شد.

```sql
-- @AccountId پس از اثبات یکتایی در SELECT شناسایی حساب مقدار می‌گیرد.
DECLARE @AccountType int = 1, @ContactType int = 2;
SELECT TOP (200) i.InvoiceId, i.InvoiceNumber, i.TotalAmount, i.TransactionCurrencyId
FROM dbo.InvoiceBase AS i
WHERE i.CustomerId = @AccountId AND i.CustomerIdType = @AccountType
ORDER BY i.CreatedOn DESC, i.InvoiceId DESC;

SELECT TOP (2) a.Telephone1 FROM dbo.Account AS a WHERE a.AccountId = @AccountId;

SELECT TOP (200) i.CustomerId, i.CustomerIdType, COUNT_BIG(i.IncidentId) AS n
FROM dbo.Incident AS i
WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType, @ContactType)
GROUP BY i.CustomerId, i.CustomerIdType
ORDER BY n DESC, i.CustomerIdType, i.CustomerId;

DECLARE @Currency nvarchar(3) = N'IRR';
SELECT MAX(i.TotalAmount) AS amount
FROM dbo.InvoiceBase AS i
INNER JOIN dbo.TransactionCurrencyBase AS c
    ON i.TransactionCurrencyId = c.TransactionCurrencyId
WHERE c.ISOCurrencyCode = @Currency;
```


### دور اصلاح و تکرار SQL آزاد

کامیت `27b3897` معنی وضعیت تأییدشده را از metadata موجود به کاتالوگ رساند و قراردادهای تلفن اصلی، فهرست باز و رتبه‌بندی را در پرامپت روشن‌تر کرد. همچنین خطای موقت Gemini را جدا کرد. تلاش آفلاین برای ارسال `json_schema` از مسیر Provider مالک با `CATALOG_PAYLOAD_BLOCKED` رد شد. نسخهٔ ثبت‌شده از `json_mode` موجود استفاده می‌کند و گارد Provider را تغییر نمی‌دهد. آزمون بعد از این اصلاح ۳۵ مورد موفق داشت.

| سؤال | request id · مدل اجراشده | ساعت تهران · زمان پاسخ | SQL جواب | مرجع همان دقیقه | نتیجه | وضعیت |
|---|---|---|---|---|---|---|
| شمارش باز | `f6751c98-7fe3-40ae-a48d-cc7e257a4db1` · — | ۱۶:۰۰:۰۱ · ۱٫۹۲ ثانیه | — | ۱۲ | `GEMINI_SERVICE_ERROR` در طرح اولیه | در انتظار SSMS مالک |
| فهرست باز | `b9a533b1-1f40-497f-a64a-a7df3235542e` · Gemini | ۱۶:۰۰:۰۴ · ۲٫۱۶ ثانیه | — | ۱۲ ردیف | طرح منبع را نپذیرفت | رد امن |
| شمارش نیرو فراب | `04ce27be-2bdf-4e4d-ae59-721813e50f48` · Gemini | ۱۶:۰۰:۰۸ · ۸٫۰۷ ثانیه | فقط lookup حساب | ۵۱۷ | تولید و یک اصلاح مجاز هر دو `model_json`، بدون اجرای SQL جواب | در انتظار SSMS مالک |
| فاکتورهای نیرو فراب | `8bb979d2-9522-4b54-8b95-7b23b0b9fa7d` · Gemini | ۱۶:۰۰:۱۷ · ۵٫۹۵ ثانیه | فقط lookup حساب | ۲ ردیف | تولید و اصلاح دوباره `model_json`، بدون اجرای SQL جواب | در انتظار SSMS مالک |
| رتبه‌بندی مشتری‌ها | `6a5bde29-4e1f-4683-b7c2-7793c753073d` · Gemini | ۱۶:۰۰:۲۴ · ۵٫۴۹ ثانیه | — | بیشترین شمارش ۵۱۷ | طرح منبع را نپذیرفت | رد امن |
| تلفن اصلی نیروفراب | `f3d0137a-b4a6-464b-94f4-a33af12b13f7` · Gemini | ۱۶:۰۰:۳۱ · ۵٫۱۴ ثانیه | SQL زیر | تلفن اصلی یک حساب یکتا موجود بود | صفر ردیف | نابرابر |

SQL تلفن نابرابر از خروجی واقعی برداشته شده است. `@NameFilter` پارامتر تولید مدل بود و مقدار دقیقش در audit ثبت نشده است. مقدار زیر نمونهٔ نام کوتاه برای بازتولید شرط است. `@AccountId` با SELECT یکتایی گزارش تعیین می‌شود. نتیجهٔ تلفن چاپ نشده است.

```sql
DECLARE @NameFilter nvarchar(160) = N'نیروفراب';
-- @AccountId همان متغیر تعیین‌شده در SELECT یکتایی حساب است.
SELECT TOP (200) T1.Telephone1 AS p_phone
FROM [dbo].Account AS T1
WHERE T1.Name = @NameFilter AND T1.AccountId = @AccountId;
```

پس از دو خروجی `model_json` در هر درخواست، تلاش‌های شمارش مشتری و فهرست فاکتور متوقف شدند. تلاش بعدی تلفن، اصلاح مشخصِ شرط زائد در SQL مشاهده‌شده است. [شاهد دور اصلاح](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-on-sql-retry.jsonl>) · [آزمون بازبینی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/budget-live-prompt-recheck/selected-results.json>)


### تکرار نهایی و وضعیت ۱۸۰۰۴

کامیت `93bcaea` پس از مشاهدهٔ اختلاف، قرارداد تلفن اصلی را به یک ستون `Account.Telephone1` و فیلتر شناسهٔ حسابی که سرور تأیید کرده محدود کرد. فیلتر `Name` پیشنهادی مدل رد می‌شود. ۳۶ آزمون backend و دو آزمون UI اختصاصی موفق بودند. تکرار شمارش باز صرفاً برای خطای موقت Gemini بود و با همان خطای موقت دوباره پایان یافت. تلاش دیگری برای آن انجام نشد.

| سؤال | request id · مدل اجراشده | زمان تهران · زمان پاسخ | SQL جواب | کوئری و خروجی مرجع | نتیجه | وضعیت |
|---|---|---|---|---|---|---|
| شمارش تیکت‌های باز | `482366d1-8ab3-4a22-b069-5e7f9a792075` · Gemini | ۱۶:۰۲:۲۵ · ۴٫۱۳ ثانیه | — | شمارش `Incident.StateCode=0`، ۱۲ | طرح دریافت شد، تولید با `GEMINI_SERVICE_ERROR` متوقف شد | در انتظار SSMS مالک |
| تلفن اصلی نیروفراب | `854de610-63c3-4c7d-b983-cd389286968e` · Gemini | ۱۶:۰۲:۳۱ · ۹٫۷۵ ثانیه | SQL زیر | تلفن اصلی همان حساب با SELECT مرجع در ۱۶:۰۲:۳۰ | یک ردیف، برابری مقدار در حافظه بررسی شد | برابر |

```sql
DECLARE @Name1 nvarchar(160) = N'نیرو فراب پاسارگاد';
DECLARE @Name2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @AccountId uniqueidentifier, @Matches bigint;

SELECT @AccountId = c.AccountId, @Matches = COUNT_BIG(*) OVER ()
FROM (
    SELECT TOP (2) a.AccountId, a.Name
    FROM dbo.Account AS a
    WHERE a.Name IN (@Name1, @Name2)
    ORDER BY a.AccountId
) AS c;
IF COALESCE(@Matches, 0) <> 1
    THROW 51000, N'حساب باید یکتا باشد.', 1;

SELECT TOP (200) Account.Telephone1 AS p_telephone
FROM [dbo].Account AS Account WHERE Account.AccountId = @AccountId;

-- مرجع مستقل همان دقیقه
SELECT TOP (2) a.Telephone1 FROM dbo.Account AS a WHERE a.AccountId = @AccountId;
```

[شاهد زندهٔ نهایی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/budget-on-sql-final-retry.jsonl>) · [آزمون قرارداد تلفن](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/wire/evidence/budget-live-phone/selected-results.json>)

### بودجه و تصمیم دمو

| شمارنده | قبل | بعد | سقف و مانده |
|---|---:|---:|---|
| SQL دفتر پذیرش | ۱٬۶۴۴ | ۱٬۷۰۰ | سقف ۲۱٬۵۸۴، مانده ۱۹٬۸۸۴ |
| Provider دفتر پذیرش | ۱٬۲۲۵ | ۱٬۲۴۸ | سقف ۱۱٬۲۲۵، مانده ۹٬۹۷۷ |
| چرخهٔ پذیرش | ۱۳ | ۱۳ | سقف ۱۵، مانده ۲ |
| native ثبت مالک | ۳٬۹۰۹ | ۴٬۲۱۵ | ثبت پیوستهٔ مستقل |

سقف‌های مأموریت فعال `demo-20261111` ظرفیت کافی داشتند. ۵۶ تلاش SQL شمارش‌شده شامل محصول و مرجع مستقل بودند. ۲۳ تلاش Provider در دفتر پذیرش ثبت شد، همگی از SQL آزاد. در فرایند نهایی دو SQL محصول و چهار تلاش Provider ثبت شد. دو SQL محصول، شناسایی حساب و خواندن تلفن آن بودند. گارد native مستقلاً فعال بود. هیچ سقف یا تاریخچه‌ای بازنشانی نشد.

- **سؤال‌های امن برای دمو در چت عادی:** «تیکت‌های باز چند تاست؟»، «تیکت‌های باز را نشان بده»، «نیرو فراب چند تیکت زده؟»، «بیشترین مبلغ فاکتور». چهار برابری در هر دو وضعیت فلگ ثبت شد.
- **سؤال امن در SQL آزاد:** «شمارهٔ تلفن اصلی نیروفراب». برابری پس از اصلاح ثبت شد. مقدار تلفن در گزارش نیامده است.
- **ممنوع در دمو در چت عادی:** شمارش فرصت باز و بزرگ‌ترین فرصت باز، تا زمان تأیید مرجع `StateCode`.
- **ممنوع در دمو در SQL آزاد:** شمارش تیکت‌های باز، فهرست تیکت‌های باز، شمارش نیرو فراب، فاکتورهای نیرو فراب پاسارگاد، رتبه‌بندی مشتری‌های پرتیکت، فرصت‌های باز، بزرگ‌ترین فرصت باز، بیشترین مبلغ فاکتور ریالی، مخاطب‌های نیرو فراب و شماره‌های کامل شرکت. علت هر مورد در جدول ثبت شده است.

پس از اصلاح تلفن، پاسخ نابرابر دیگری ثبت نشد. فلگ برای تنها سؤال SQL آزادِ برابر روشن ماند. این وضعیت تأیید ۱۱ سؤال نیست. در پایان PID `19104`، build `a0c6fe2cf992075c` و runtime `abe49d7481369533` آماده و مجوز continuous فعال بود. HEAD `93bcaea` و worktree تمیز بود.

### Scope، تأیید مالک و بازگشت

[پیش‌نویس GRANT/REVOKE](<C:/Lunatech/review_out/dynamics-text2sql-20261110/grant-text2sql-20261110.sql>) و [فرمان دقیق PowerShell برای review و enroll](<C:/Lunatech/review_out/dynamics-text2sql-20261110/LIVE-18004-REPORT.md:194>) از بخش قبل بازبینی شدند. فرمان‌ها محیط رسمی `launch_b.py` را فقط در حافظه بار می‌کنند. مالک باید اثر انگشت review، Reader، دیتابیس، ستون‌ها، نوع رابطه‌ها، سیاست Provider و پنجرهٔ مجوز را تأیید کند. `--enroll-review` ثبت زمان‌دار است. مسیر `--configure-owner` برای تغییر scope ثبت continuous به `OWNER_SCOPE_REAPPROVAL_REQUIRED` می‌رسد. scope فعال، فایل محیط و ثبت مالک در این مأموریت تغییر نکردند. گسترش کاتالوگ و آزمون مجدد به ثبت رسمی و اعلام مالک موکول‌اند. [گارد ثبت continuous](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:327>)

کامیت‌های این مأموریت به‌ترتیب `37055f6`، `51e5212`، `27b3897` و `93bcaea` هستند. خاموش‌کردن فلگ و ریستارت به‌تنهایی SQL آزاد را غیرفعال می‌کند و رد امن فرصت را حفظ می‌کند. در صورت نیاز به بازگشت تمام کد این مأموریت، فقط چهار کامیت زیر را از جدید به قدیم revert کنید.

```powershell
$py = 'C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe'
$launch = 'C:/Lunatech/review_out/dynamics-sales-b-20261104/launch_b.py'
$wt = 'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree'
$env:TEXT2SQL_ENABLED = 'false'
# فقط اگر بازگشت کد هم لازم است
# git -C $wt revert --no-edit 93bcaea 27b3897 51e5212 37055f6
& $py -B $launch stop
# پس از آزادشدن پورت 18004
& $py -B $launch start
```

