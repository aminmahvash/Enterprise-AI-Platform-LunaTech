-- اجرا در دیتابیس مجاز CRM با Reader. این فایل فقط مرجع مستقل است.
-- «باز» = Incident.StateCode 0، «بسته» = وضعیت حل‌شدهٔ همین منبع؛ لغوشده جداست.
DECLARE @OpenState int = 0, @ClosedState int = 1;
DECLARE @AccountType int = 1, @ContactType int = 2;
DECLARE @ListLimit int = 50, @FollowupLimit int = 10, @RankingLimit int = 5;
DECLARE @CompanyName nvarchar(200) = N'نیرو فراب پاسارگاد';
DECLARE @SatinName nvarchar(200) = N'ساتین';
DECLARE @MalekChoice nvarchar(200) = N'ملک مقوا';
DECLARE @PeriodStart datetime = '2026-10-22T20:30:00', @PeriodEnd datetime = '2026-11-21T20:30:00';

-- ۱. تعداد تیکت‌های باز
SELECT COUNT_BIG(i.IncidentId) AS OpenTickets FROM dbo.Incident AS i WHERE i.StateCode = @OpenState;

-- ۲. فهرست تیکت‌های باز؛ CreatedOn خام UTC است و رابط آن را شمسی/تهران نشان می‌دهد.
SELECT TOP (@ListLimit) i.TicketNumber, COALESCE(a.Name, c.FullName) AS CustomerName, i.OwnerIdName, i.StateCode,
       CASE WHEN i.StateCode = @OpenState THEN N'باز' END AS StateLabel, i.CreatedOn AS CreatedOnUtc
FROM dbo.Incident AS i
LEFT JOIN dbo.Account AS a ON a.AccountId = i.CustomerId AND i.CustomerIdType = @AccountType
LEFT JOIN dbo.Contact AS c ON c.ContactId = i.CustomerId AND i.CustomerIdType = @ContactType
WHERE i.StateCode = @OpenState
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- ۳. شمارش و ده ردیف بعدی برای همان شرکت با تطبیق یکتای نام کامل.
DECLARE @CompanyId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @CompanyName) = 1
    SELECT @CompanyId = AccountId FROM dbo.Account WHERE Name = @CompanyName;
SELECT COUNT_BIG(i.IncidentId) AS CompanyTickets
FROM dbo.Incident AS i WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @CompanyId
HAVING @CompanyId IS NOT NULL;

SELECT TOP (@FollowupLimit) i.TicketNumber, a.Name AS CustomerName, i.OwnerIdName, i.StateCode, i.CreatedOn AS CreatedOnUtc
FROM dbo.Incident AS i
JOIN dbo.Account AS a ON a.AccountId = i.CustomerId
WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @CompanyId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- ۴. فهرست ساتین و نام مالک اولین ردیف همان ترتیب.
DECLARE @SatinId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @SatinName) = 1
    SELECT @SatinId = AccountId FROM dbo.Account WHERE Name = @SatinName;
SELECT TOP (@ListLimit) i.TicketNumber, a.Name AS CustomerName, i.OwnerIdName, i.StateCode, i.CreatedOn AS CreatedOnUtc
FROM dbo.Incident AS i
JOIN dbo.Account AS a ON a.AccountId = i.CustomerId
WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @SatinId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
SELECT TOP (1) i.TicketNumber, i.OwnerIdName FROM dbo.Incident AS i
WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @SatinId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- ۵. گزینه‌های مجاز ملک؛ ترتیب گروه‌ها مانند نمایش و سقف ۵ گزینه است.
WITH Candidates AS (
    SELECT 1 AS RoleOrder, N'مشتری حقوقی' AS EntityRole, a.Name AS DisplayName, a.AccountId AS EntityId
    FROM dbo.Account AS a WHERE a.Name LIKE N'%ملک%'
    UNION ALL
    SELECT 2, N'مخاطب', c.FullName, c.ContactId FROM dbo.Contact AS c WHERE c.FullName LIKE N'%ملک%'
    UNION ALL
    SELECT DISTINCT 3, N'کارشناس', i.OwnerIdName, i.OwnerId FROM dbo.Incident AS i WHERE i.OwnerIdName LIKE N'%ملک%'
)
SELECT TOP (5) EntityRole, DisplayName FROM Candidates
WHERE EntityId IS NOT NULL ORDER BY RoleOrder, DisplayName, EntityId;

DECLARE @MalekId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @MalekChoice) = 1
    SELECT @MalekId = AccountId FROM dbo.Account WHERE Name = @MalekChoice;
SELECT COUNT_BIG(i.IncidentId) AS ChosenCustomerTickets
FROM dbo.Incident AS i WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @MalekId
HAVING @MalekId IS NOT NULL;
SELECT TOP (@ListLimit) i.TicketNumber, a.Name AS CustomerName, i.OwnerIdName, i.StateCode, i.CreatedOn AS CreatedOnUtc
FROM dbo.Incident AS i
JOIN dbo.Account AS a ON a.AccountId = i.CustomerId
WHERE i.CustomerIdType = @AccountType AND i.CustomerId = @MalekId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- ۶. کارشناس با بیشترین تیکت باز، با کلید تعیین تساوی.
WITH OwnerTotals AS (
    SELECT i.OwnerId, MAX(i.OwnerIdName) AS OwnerName, COUNT_BIG(i.IncidentId) AS OpenTickets
    FROM dbo.Incident AS i WHERE i.StateCode = @OpenState AND i.OwnerId IS NOT NULL GROUP BY i.OwnerId
)
SELECT TOP (1) OwnerName, OpenTickets FROM OwnerTotals ORDER BY OpenTickets DESC, OwnerId;

-- ۷. پنج مشتری برتر برای مجموعه‌ای که همهٔ مبلغ‌هایش در یک ارز ثبت شده‌اند.
WITH CurrencyBasis AS (
    SELECT MIN(CONVERT(char(36), f.TransactionCurrencyId)) AS CurrencyKey
    FROM dbo.InvoiceBase AS f WHERE f.TotalAmount IS NOT NULL
    HAVING COUNT(DISTINCT f.TransactionCurrencyId) = 1
       AND COUNT_BIG(*) = COUNT_BIG(f.TransactionCurrencyId)
), Totals AS (
    SELECT f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId, SUM(f.TotalAmount) AS TotalAmount
    FROM dbo.InvoiceBase AS f JOIN CurrencyBasis AS b ON CONVERT(char(36), f.TransactionCurrencyId) = b.CurrencyKey
    WHERE f.CustomerId IS NOT NULL AND f.CustomerIdType IN (@AccountType, @ContactType) AND f.TotalAmount IS NOT NULL
    GROUP BY f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId
)
SELECT TOP (@RankingLimit) COALESCE(a.Name, c.FullName) AS CustomerName, cur.CurrencyName, t.TotalAmount
FROM Totals AS t
LEFT JOIN dbo.Account AS a ON a.AccountId = t.CustomerId AND t.CustomerIdType = @AccountType
LEFT JOIN dbo.Contact AS c ON c.ContactId = t.CustomerId AND t.CustomerIdType = @ContactType
LEFT JOIN dbo.TransactionCurrencyBase AS cur ON cur.TransactionCurrencyId = t.TransactionCurrencyId
ORDER BY t.TotalAmount DESC, t.CustomerId, t.CustomerIdType, t.TransactionCurrencyId;

-- ۸. میانگین مبلغ هر مشتری به تفکیک ارز؛ میانگین با SUM/COUNT مستقل محاسبه می‌شود.
WITH Totals AS (
    SELECT f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId,
           SUM(f.TotalAmount) / NULLIF(COUNT_BIG(f.TotalAmount), 0) AS AverageAmount
    FROM dbo.InvoiceBase AS f WHERE f.CustomerId IS NOT NULL AND f.CustomerIdType IN (@AccountType, @ContactType)
    GROUP BY f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId
)
SELECT COALESCE(a.Name, c.FullName) AS CustomerName, cur.CurrencyName, t.AverageAmount
FROM Totals AS t
LEFT JOIN dbo.Account AS a ON a.AccountId = t.CustomerId AND t.CustomerIdType = @AccountType
LEFT JOIN dbo.Contact AS c ON c.ContactId = t.CustomerId AND t.CustomerIdType = @ContactType
LEFT JOIN dbo.TransactionCurrencyBase AS cur ON cur.TransactionCurrencyId = t.TransactionCurrencyId
ORDER BY t.CustomerId, t.CustomerIdType, t.TransactionCurrencyId;

-- ۹. شمارش باز و بسته برای هر کارشناس، حتی اگر یکی از شمارش‌ها صفر باشد.
SELECT MAX(i.OwnerIdName) AS OwnerName,
       SUM(CONVERT(bigint, CASE WHEN i.StateCode = @OpenState THEN 1 ELSE 0 END)) AS OpenCount,
       SUM(CONVERT(bigint, CASE WHEN i.StateCode = @ClosedState THEN 1 ELSE 0 END)) AS ClosedCount
FROM dbo.Incident AS i WHERE i.OwnerId IS NOT NULL
GROUP BY i.OwnerId ORDER BY OpenCount DESC, i.OwnerId;

-- ۱۰. شمارش ثبت‌شده در آبان ۱۴۰۵ بر اساس بازهٔ نیمه‌باز UTC.
SELECT MAX(i.OwnerIdName) AS OwnerName, COUNT_BIG(i.IncidentId) AS TicketCount
FROM dbo.Incident AS i
WHERE i.CreatedOn >= @PeriodStart AND i.CreatedOn < @PeriodEnd
GROUP BY i.OwnerId ORDER BY TicketCount DESC, i.OwnerId;
