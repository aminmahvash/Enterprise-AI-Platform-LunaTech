-- مرجع مستقل برای مالک. در دیتابیس مجاز CRM با حساب Reader اجرا شود.
DECLARE @AccountType int = 1, @ContactType int = 2, @OpenState int = 0;
DECLARE @CompanyName nvarchar(200) = N'ملک مقوا';
DECLARE @OwnerSurname nvarchar(200) = N'%مختاری%';
DECLARE @RankingLimit int = 5;

-- ۱. شمارش تیکت‌های گزینهٔ ملک مقوا با نام ثبتی یکتا.
WITH ChosenCompany AS (
    SELECT AccountId
    FROM dbo.Account
    WHERE Name = @CompanyName
      AND (SELECT COUNT_BIG(AccountId) FROM dbo.Account WHERE Name = @CompanyName) = 1
)
SELECT @CompanyName AS CustomerName, COUNT_BIG(i.IncidentId) AS TicketCount
FROM ChosenCompany a
LEFT JOIN dbo.Incident i ON i.CustomerId = a.AccountId AND i.CustomerIdType = @AccountType
GROUP BY a.AccountId;

-- ۲. تیکت‌های باز به تفکیک هر شناسهٔ مالک منطبق با نام خانوادگی مختاری.
WITH Owners AS (
    SELECT DISTINCT i.OwnerId, i.OwnerIdName
    FROM dbo.Incident i
    WHERE i.OwnerId IS NOT NULL
      AND REPLACE(REPLACE(i.OwnerIdName, N'ي', N'ی'), N'ك', N'ک') LIKE @OwnerSurname
)
SELECT o.OwnerIdName AS OwnerName, COUNT_BIG(i.IncidentId) AS OpenTickets
FROM Owners o
LEFT JOIN dbo.Incident i ON i.OwnerId = o.OwnerId AND i.StateCode = @OpenState
GROUP BY o.OwnerId, o.OwnerIdName
ORDER BY o.OwnerIdName, o.OwnerId;
WITH Owners AS (
    SELECT DISTINCT i.OwnerId, i.OwnerIdName
    FROM dbo.Incident i
    WHERE i.OwnerId IS NOT NULL
      AND REPLACE(REPLACE(i.OwnerIdName, N'ي', N'ی'), N'ك', N'ک') LIKE @OwnerSurname
)
SELECT i.TicketNumber, o.OwnerIdName, i.StateCode, i.CreatedOn
FROM Owners o
JOIN dbo.Incident i ON i.OwnerId = o.OwnerId AND i.StateCode = @OpenState
ORDER BY o.OwnerIdName, i.CreatedOn DESC, i.IncidentId DESC;

-- ۳. پنج مشتری برتر با شناسهٔ نوع و نام خوانده‌شده از منبع همان نوع.
WITH CustomerCounts AS (
    SELECT i.CustomerId, i.CustomerIdType, COUNT_BIG(i.IncidentId) AS TicketCount
    FROM dbo.Incident i
    WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType, @ContactType)
    GROUP BY i.CustomerId, i.CustomerIdType
)
SELECT TOP (@RankingLimit) COALESCE(a.Name, c.FullName) AS CustomerName, t.TicketCount
FROM CustomerCounts t
LEFT JOIN dbo.Account a ON t.CustomerIdType = @AccountType AND a.AccountId = t.CustomerId
LEFT JOIN dbo.Contact c ON t.CustomerIdType = @ContactType AND c.ContactId = t.CustomerId
ORDER BY t.TicketCount DESC, t.CustomerId, t.CustomerIdType;

-- ۴. فاکتور برتر فقط در صورت وجود یک ارز، همراه نام مشتری و تاریخ ذخیره‌شده. نام ارز در scope فعلی ثبت نشده است.
WITH CurrencyBasis AS (
    SELECT MIN(CONVERT(char(36), f.TransactionCurrencyId)) AS CurrencyKey
    FROM dbo.InvoiceBase f
    WHERE f.TotalAmount IS NOT NULL
    HAVING COUNT(DISTINCT f.TransactionCurrencyId) = 1
       AND COUNT_BIG(f.InvoiceId) = COUNT_BIG(f.TransactionCurrencyId)
), HighestInvoice AS (
    SELECT TOP (1) f.InvoiceNumber, f.CustomerId, f.CustomerIdType, f.TotalAmount,
                   f.TransactionCurrencyId, f.CreatedOn
    FROM dbo.InvoiceBase f
    JOIN CurrencyBasis b ON CONVERT(char(36), f.TransactionCurrencyId) = b.CurrencyKey
    WHERE f.TotalAmount IS NOT NULL
    ORDER BY f.TotalAmount DESC, f.InvoiceId DESC
)
SELECT h.InvoiceNumber, COALESCE(a.Name, c.FullName) AS CustomerName, h.TotalAmount,
       h.TransactionCurrencyId AS StoredCurrencyId, h.CreatedOn AS StoredCreatedOn
FROM HighestInvoice h
LEFT JOIN dbo.Account a ON h.CustomerIdType = @AccountType AND a.AccountId = h.CustomerId
LEFT JOIN dbo.Contact c ON h.CustomerIdType = @ContactType AND c.ContactId = h.CustomerId;

