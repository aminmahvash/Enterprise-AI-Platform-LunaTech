# text2sql-engine-18004-20261110

۱۸۰۰۴ در پایان با فلگ روشن. آزمون از مسیر HTTP نشست مالک با پروفایل صریح Gemini انجام شد. scope ثبت‌شده تغییر نکرد.
کامیت‌ها به‌ترتیب `1adb216، c5c762c، 37e0ccc، 621d4a7، 14518ed، f81b322`. شروع `93bcaea`.
آفلاین: آزمون validator نمونه ۲۳ مورد و wire نهایی ۲۰ مورد موفق. یک شکست آزمون عمومی Gemini با همان نام در تگ مبدأ دیده شد.

علت خطاهای پیشین
- پروتکل دو مرحله‌ای چند بار خروجی خارج از شکل JSON دریافت کرد و `model_json` تولید و اصلاح را متوقف کرد.
- خطای موقت `GEMINI_SERVICE_ERROR` در حمل‌ونقل رخ داد. پروفایل جایگزین نشده است.
- در آزمون نخست موتور، مقادیر literal و bind نام شرکت نامعتبر بودند و رتبه‌بندی یک نوع مشتری را حذف کرده بود.

| سؤال | request id | نتیجه | مرجع | وضعیت |
|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `a4fa822b-8ce5-4aee-a9c5-eddb1bd24a66` | 12 | 12 | برابر با مرجع |
| تیکت‌های باز را نشان بده | `3fc9ebf8-9757-467e-96e7-50bbc06c5901` | 12 | 12 | برابر با مرجع |
| نیرو فراب چند تیکت زده؟ | `2d30c1f1-3138-4254-8ba8-7941c99a4295` | 517 | 517 | برابر با مرجع |
| فاکتورهای نیرو فراب پاسارگاد | `62498816-9c50-4a66-bf2d-4c967a4d3e2a` | 2 | 2 | برابر با مرجع |
| مشتری‌هایی که بیشترین تیکت را دارند | `5b1953a7-997f-44cc-8e89-053d9bed0ec1` | validation (SQL_VALIDATION_REJECTED, SQL_VALIDATION_REJECTED)، TOP پارامتری در هر دو پیشنهاد | 517 | خطا |
| شماره تلفن اصلی نیروفراب | `da8f2868-4d72-4860-8cb8-eff75f159f0e` | مقدار یکسان، خصوصی | تلفن ثبت‌شده | برابر با مرجع |
| بیشترین مبلغ فاکتور و مشتری آن | `f91792fa-8886-4096-80e4-45eaa3839510` | 7970000000.0000 و همان مشتری | 7970000000.0000 | برابر با مرجع |
| هر مالک چند تیکت باز دارد؟ | `3b4b1611-a975-4ff9-a22c-084f8b61004b` | reference_scope_unavailable | ۵ گروه مالک | رد امن |

SQL آمادهٔ SSMS و مرجع همان دقیقه در [ENGINE-SSMS.sql](<C:/Lunatech/review_out/dynamics-text2sql-20261110/ENGINE-SSMS.sql>) آمده‌اند. متغیر حساب از lookup یکتا پر می‌شود.

1. `DECLARE @Engine1_p1 bigint = 0; SELECT COUNT_BIG(*) AS [OpenIncidentCount] FROM [dbo].Incident WHERE [StateCode] = @Engine1_p1;`
2. `DECLARE @Engine2_p1 bigint = 0; SELECT TOP 100 [IncidentId], [TicketNumber], [CustomerId], [CustomerIdType], [StateCode], [CreatedOn] FROM [dbo].[Incident] WHERE [StateCode] = @Engine2_p1;`
3. `SELECT COUNT_BIG([IncidentId]) AS [IncidentCount] FROM [dbo].[Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;`
4. `SELECT TOP 200 [InvoiceId], [InvoiceNumber], [CustomerId], [CustomerIdType], [OpportunityId], [TransactionCurrencyId], [TotalAmount], [CreatedOn], [StateCode] FROM [dbo].[InvoiceBase] WHERE InvoiceBase.CustomerId = @CompanyId AND InvoiceBase.CustomerIdType = 1;`
5. SQL پاسخ صادر نشد. مرجع در فایل SSMS آمده است.
6. `SELECT TOP 200 [Telephone1] FROM [dbo].[Account] WHERE Account.AccountId = @CompanyId;`
7. `SELECT TOP 1 [InvoiceBase].[CustomerId] AS [CustomerId], [InvoiceBase].[CustomerIdType] AS [CustomerIdType], [InvoiceBase].[TotalAmount] AS [TotalAmount], [InvoiceBase].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [InvoiceBase] ORDER BY [InvoiceBase].[TotalAmount] DESC;`
8. SQL پاسخ صادر نشد. مرجع در فایل SSMS آمده است.

چت عادی · count-open خطا (80837ce444c6, gemini_timeout)، list-open برابر با مرجع (58d13ff94e5d)، company-count برابر با مرجع (2002e0b81e2f)، opportunity-count رد امن (76d3ac663031)، opportunity-max رد امن (13c98f65f1db)، invoice-max برابر با مرجع (6823222ac401).
مصرف دفتر پذیرش · SQL ۱۷۰۰ → 1757، Provider ۱۲۴۸ → 1275، چرخه ۱۳ → 13.
بازگشت کد در worktree ۱۸۰۰۴ · `git revert --no-edit f81b322 14518ed 621d4a7 37e0ccc c5c762c 1adb216`. سپس `$env:TEXT2SQL_ENABLED = 'false'` و `launch_b.py stop` و پس از آزاد شدن ۱۸۰۰۴، `launch_b.py start`.

[دور نخست](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/engine-live.jsonl>) · [دور اصلاح](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/engine-live-correction.jsonl>) · [تکرار نهایی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/engine-live-domain.jsonl>) · [چت عادی](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/engine-ordinary.jsonl>)
