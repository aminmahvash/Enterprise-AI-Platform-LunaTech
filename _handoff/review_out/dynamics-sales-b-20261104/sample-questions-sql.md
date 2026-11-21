# پرس‌وجوهای شش سؤال نمونه در ۱۸ آبان ۱۴۰۵

این فایل شکل SQL ثبت‌شده در trace را کنار نسخهٔ قابل اجرا در SSMS می‌گذارد. trace مقدار پارامترها و بعضی شناسه‌ها و اعداد ثابت، از جمله TOP، را حذف می‌کند. مقادیر قابل بازیابی از قرارداد کد و کاتالوگ جایگذاری شده‌اند. متن دقیق سؤال و مقدار برگشتی در trace خام ثبت نمی‌شوند. تطبیق از نوع عملیات، شکل SQL و شواهد اجرای قبلی است. اعداد مرجع را مالک داده است. کوئری‌های این فایل در این مأموریت اجرا نشدند.

## ۱. تیکت‌های باز چند تاست؟

عدد مرجع **۹**. آخرین شکل موفق قابل تطبیق `dc2f941971a4` است. پارامتر وضعیت فعال طبق قرارداد تیکت `0` است.

~~~sql
SELECT COUNT_BIG([IncidentId]) AS [total_count]
FROM [dbo].[Incident]
WHERE [StateCode] IN (0);
~~~

## ۲. تیکت‌های باز را نشان بده

عدد مرجع **۹ ردیف**. اجرای تطبیق‌یافته در تست دود `8e79378415d4` نه ردیف داشت. در آن اجرا SQL علاوه بر وضعیت، `AND [PriorityCode] IN (?)` داشت و حد TOP و مقدار اولویت پنهان شده‌اند. نمونهٔ زیر همهٔ تیکت‌های باز را تا سقف پیش‌فرض ۱۰ ردیف نشان می‌دهد. شکل بدون فیلتر اولویت نیز در `0673e742bf3b` ثبت شده و آن اجرا ۹ ردیف داشت. نسخهٔ زیر بازسازی آن شکل است.

~~~sql
SELECT TOP (10) [IncidentId], [TicketNumber], [Title], [CreatedOn],
       [OwnerIdName], [CustomerIdName], [PriorityCode], [StateCode], [StatusCode],
       COUNT_BIG(*) OVER () AS [_full_count]
FROM [dbo].[Incident]
WHERE [StateCode] IN (0)
ORDER BY [CreatedOn] DESC, [IncidentId] DESC;
~~~

## ۳. نیرو فراب چند تیکت زده؟

عدد مرجع **۵۱۷**. شاهد شکل مسیر شمارش مشتری `56e112b91802` است. trace جست‌وجوی دقیق با دو صورت نام، سپس جست‌وجوی LIKE، و در پایان شمارش با `CustomerId = ? AND CustomerIdType = ?` را نشان می‌دهد. چون GUID پارامتر ثبت نشده، نسخهٔ زیر آن را از حساب یکتا به دست می‌آورد و برای نام ناموجود یا مبهم عددی نمایش نمی‌دهد. کد نوع مشتری حقوقی در کاتالوگ `1` است. متن کامل سؤال و مقدار دقیق الگوی LIKE از trace قابل بازیابی نیست.

~~~sql
;WITH exact_match AS (
    SELECT TOP (6) [AccountId]
    FROM [dbo].[Account]
    WHERE [Name] IN (N'نیرو فراب', N'نيرو فراب')
    ORDER BY [AccountId]
), fallback_match AS (
    SELECT TOP (6) [AccountId]
    FROM [dbo].[Account]
    WHERE [Name] LIKE N'%نیرو فراب%'
      AND NOT EXISTS (SELECT 1 FROM exact_match)
    ORDER BY [AccountId]
), candidates AS (
    SELECT [AccountId] FROM exact_match
    UNION
    SELECT [AccountId] FROM fallback_match
), unique_match AS (
    SELECT [AccountId] FROM candidates
    WHERE (SELECT COUNT(*) FROM candidates) = 1
)
SELECT (SELECT COUNT_BIG(i.[IncidentId])
        FROM [dbo].[Incident] AS i
        WHERE i.[CustomerId] = a.[AccountId] AND i.[CustomerIdType] = 1) AS [total_count]
FROM unique_match AS a;
~~~

## ۴. چند فرصت باز داریم؟

عدد مرجع **۳۵**. شکل موفق `63be88aae4f2` است. فیلتر نسخهٔ ایزوله `StatusCode IN (1,2)` است، طبق نگاشت «باز» در کاتالوگ همان سرویس.

~~~sql
SELECT COUNT_BIG([OpportunityId]) AS [total_count]
FROM [dbo].[OpportunityBase]
WHERE [StatusCode] IN (1, 2);
~~~

## ۵. بزرگ‌ترین فرصت باز کدومه؟

عدد مرجع **حدود ۱۳٫۳۳ میلیارد ریال**. شکل موفق `73329ffe70ff` است. این trace یک ردیف برگشتی را ثبت کرده و TOP در متن حذف شده است. TOP 1 از شکل سؤال و یک ردیف برگشتی بازسازی شده است. SQL ثبت‌شده ستون نام مالک یا شرط مبلغ مثبت جداگانه ندارد.

~~~sql
SELECT TOP (1) [OpportunityId], [Name], [EstimatedValue], [StatusCode], [CreatedOn],
       COUNT_BIG(*) OVER () AS [_full_count]
FROM [dbo].[OpportunityBase]
WHERE [StatusCode] IN (1, 2)
ORDER BY [EstimatedValue] DESC, [OpportunityId] DESC;
~~~

## ۶. بیشترین مبلغ فاکتور

عدد مرجع **حدود ۷٫۹۷ میلیارد ریال**. شکل موفق `5faa4cffadad` است. ابزار `customer_extreme` نوع مشتری `1`، رتبهٔ `1` و سقف `20` دارد و برای هر ارز جداگانه رتبه‌بندی می‌کند. trace برای نام مشتری و ارز دو خواندن جدا ثبت کرده است. در نسخهٔ قابل اجرا، همان شناسه‌ها با اتصال به جدول‌های مجاز به دست می‌آیند تا GUID حدس زده نشود.

~~~sql
;WITH ranked AS (
    SELECT [InvoiceId], [CustomerId], [CustomerIdType], [TransactionCurrencyId], [TotalAmount],
           DENSE_RANK() OVER (PARTITION BY [TransactionCurrencyId]
                              ORDER BY [TotalAmount] DESC) AS [metric_rank]
    FROM [dbo].[InvoiceBase]
    WHERE [TotalAmount] IS NOT NULL AND [TransactionCurrencyId] IS NOT NULL
      AND [CustomerId] IS NOT NULL AND [CustomerIdType] = 1
), winners AS (
    SELECT TOP (20) [InvoiceId], [CustomerId], [CustomerIdType],
           [TransactionCurrencyId], [TotalAmount]
    FROM ranked
    WHERE [metric_rank] = 1
    ORDER BY [TransactionCurrencyId], [InvoiceId]
)
SELECT w.[InvoiceId], w.[CustomerId], w.[CustomerIdType],
       w.[TransactionCurrencyId], w.[TotalAmount], a.[Name] AS [CustomerName],
       COALESCE(c.[ISOCurrencyCode], c.[CurrencyName]) AS [CurrencyName]
FROM winners AS w
LEFT JOIN [dbo].[Account] AS a ON a.[AccountId] = w.[CustomerId]
LEFT JOIN [dbo].[TransactionCurrencyBase] AS c
    ON c.[TransactionCurrencyId] = w.[TransactionCurrencyId]
ORDER BY w.[TransactionCurrencyId], w.[InvoiceId];
~~~
