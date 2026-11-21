-- مرجع مستقل برای مالک. در همان دیتابیس مجاز CRM و با Reader اجرا شود.
DECLARE @Open int = 0, @Closed int = 1;
DECLARE @Account int = 1, @Contact int = 2;
DECLARE @PageSize int = 50, @FollowupSize int = 10, @RankSize int = 5, @Ordinal int = 4;
DECLARE @ChoiceLimit int = 5;
DECLARE @ExcludedTicket nvarchar(40) = N'CAS-03935%';
DECLARE @FStart datetime = '2026-09-22T20:30:00', @FEnd datetime = '2026-10-22T20:30:00';
DECLARE @BCompany nvarchar(200) = N'نیرو فراب پاسارگاد';
DECLARE @CCompany nvarchar(200) = N'ملک مقوا';
DECLARE @GCompany nvarchar(200) = N'ساتین';
DECLARE @DOwner nvarchar(200) = N'مائده خراسانی';
DECLARE @HOwner nvarchar(200) = N'صبا شیخی';

-- A و J. شمارش، فهرست و مرجع ردیف چهارم. رکورد مستثنا هرگز در خروجی جزئیات نمی‌آید.
SELECT COUNT_BIG(i.IncidentId) AS OpenCount FROM dbo.Incident i WHERE i.StateCode = @Open;
SELECT TOP (@PageSize) i.TicketNumber, i.CustomerIdName, i.OwnerIdName, i.StateCode, i.CreatedOn
FROM dbo.Incident i WHERE i.StateCode = @Open ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
WITH Ranked AS (
    SELECT i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn,
           ROW_NUMBER() OVER (ORDER BY i.CreatedOn DESC, i.IncidentId DESC) AS RowNumber
    FROM dbo.Incident i WHERE i.StateCode = @Open
)
SELECT TicketNumber, OwnerIdName, StateCode, CreatedOn FROM Ranked
WHERE RowNumber = @Ordinal AND TicketNumber NOT LIKE @ExcludedTicket;

-- B. تعداد تمام تیکت‌های شرکت، ده ردیف نخست و شمارش بسته‌ها در همان دامنه.
DECLARE @BId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @BCompany) = 1
    SELECT @BId = AccountId FROM dbo.Account WHERE Name = @BCompany;
SELECT COUNT_BIG(i.IncidentId) AS CompanyTotal FROM dbo.Incident i
WHERE i.CustomerIdType = @Account AND i.CustomerId = @BId HAVING @BId IS NOT NULL;
SELECT TOP (@FollowupSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn
FROM dbo.Incident i WHERE i.CustomerIdType = @Account AND i.CustomerId = @BId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
SELECT COUNT_BIG(i.IncidentId) AS CompanyClosed FROM dbo.Incident i
WHERE i.CustomerIdType = @Account AND i.CustomerId = @BId AND i.StateCode = @Closed HAVING @BId IS NOT NULL;

-- C. گزینه‌ها، تعداد برای گزینهٔ انتخاب‌شده و دو صفحه با همان مرتب‌سازی.
DECLARE @CFragment nvarchar(200) = N'%ملک%';
WITH Candidates AS (
    SELECT 1 AS Priority, a.AccountId AS EntityId, a.Name AS DisplayName, N'مشتری حقوقی' AS EntityRole
    FROM dbo.Account a WHERE a.Name LIKE @CFragment
    UNION ALL
    SELECT 2, c.ContactId, c.FullName, N'مخاطب' FROM dbo.Contact c WHERE c.FullName LIKE @CFragment
    UNION ALL
    SELECT DISTINCT 3, i.OwnerId, i.OwnerIdName, N'کارشناس' FROM dbo.Incident i WHERE i.OwnerIdName LIKE @CFragment
)
SELECT TOP (@ChoiceLimit) DisplayName, EntityRole FROM Candidates WHERE EntityId IS NOT NULL
ORDER BY Priority, DisplayName, EntityId;
DECLARE @CId uniqueidentifier, @CTotal bigint, @CRemaining int;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @CCompany) = 1
    SELECT @CId = AccountId FROM dbo.Account WHERE Name = @CCompany;
SELECT @CTotal = COUNT_BIG(i.IncidentId) FROM dbo.Incident i
WHERE i.CustomerIdType = @Account AND i.CustomerId = @CId;
SELECT @CTotal AS ChosenCustomerTotal WHERE @CId IS NOT NULL;
SELECT TOP (@PageSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn
FROM dbo.Incident i WHERE i.CustomerIdType = @Account AND i.CustomerId = @CId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
SET @CRemaining = CASE WHEN @CTotal > @PageSize AND @CTotal - @PageSize <= 2 * @PageSize
                       THEN CONVERT(int,@CTotal - @PageSize) ELSE @PageSize END;
SELECT i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn
FROM dbo.Incident i WHERE i.CustomerIdType = @Account AND i.CustomerId = @CId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC OFFSET @PageSize ROWS FETCH NEXT @CRemaining ROWS ONLY;

-- D. تیکت‌های باز و سپس تقاطع همان StateCode با کارشناس.
DECLARE @DId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM (SELECT DISTINCT OwnerId FROM dbo.Incident WHERE OwnerIdName = @DOwner AND OwnerId IS NOT NULL) d) = 1
    SELECT DISTINCT @DId = OwnerId FROM dbo.Incident WHERE OwnerIdName = @DOwner AND OwnerId IS NOT NULL;
SELECT COUNT_BIG(i.IncidentId) AS OwnerOpenCount FROM dbo.Incident i
WHERE i.StateCode = @Open AND i.OwnerId = @DId HAVING @DId IS NOT NULL;
SELECT TOP (@PageSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn
FROM dbo.Incident i WHERE i.StateCode = @Open AND i.OwnerId = @DId
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- E. فهرست حساب‌های مشتری.
SELECT COUNT_BIG(a.AccountId) AS CustomerTotal FROM dbo.Account a;
SELECT TOP (@PageSize) a.Name, a.StateCode
FROM dbo.Account a ORDER BY a.AccountId DESC;

-- F. تیکت‌های باز ثبت‌شده در ماه شمسی قبل در زمان آزمون.
SELECT COUNT_BIG(i.IncidentId) AS OpenCreatedLastMonth FROM dbo.Incident i
WHERE i.StateCode = @Open AND i.CreatedOn >= @FStart AND i.CreatedOn < @FEnd;
SELECT TOP (@PageSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn FROM dbo.Incident i
WHERE i.StateCode = @Open AND i.CreatedOn >= @FStart AND i.CreatedOn < @FEnd
ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- G. نتیجهٔ املای اصلاح‌شده و تعداد فاکتورهای ملک مقوا.
DECLARE @GId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM dbo.Account WHERE Name = @GCompany) = 1
    SELECT @GId = AccountId FROM dbo.Account WHERE Name = @GCompany;
SELECT COUNT_BIG(i.IncidentId) AS SatinTickets FROM dbo.Incident i
WHERE i.CustomerIdType = @Account AND i.CustomerId = @GId HAVING @GId IS NOT NULL;
SELECT TOP (@PageSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn FROM dbo.Incident i
WHERE i.CustomerIdType = @Account AND i.CustomerId = @GId ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
SELECT COUNT_BIG(f.InvoiceId) AS MalekInvoices FROM dbo.InvoiceBase f
WHERE f.CustomerIdType = @Account AND f.CustomerId = @CId HAVING @CId IS NOT NULL;

-- H. گزینه‌ها و سپس شمارش و فهرست همان کارشناس پس از انتخاب یکتا.
DECLARE @HFragment nvarchar(200) = N'%شیخی%';
WITH Candidates AS (
    SELECT 1 AS Priority, a.AccountId AS EntityId, a.Name AS DisplayName, N'مشتری حقوقی' AS EntityRole
    FROM dbo.Account a WHERE a.Name LIKE @HFragment
    UNION ALL
    SELECT 2, c.ContactId, c.FullName, N'مخاطب' FROM dbo.Contact c WHERE c.FullName LIKE @HFragment
    UNION ALL
    SELECT DISTINCT 3, i.OwnerId, i.OwnerIdName, N'کارشناس' FROM dbo.Incident i WHERE i.OwnerIdName LIKE @HFragment
)
SELECT TOP (@ChoiceLimit) DisplayName, EntityRole FROM Candidates WHERE EntityId IS NOT NULL
ORDER BY Priority, DisplayName, EntityId;
DECLARE @HId uniqueidentifier;
IF (SELECT COUNT_BIG(*) FROM (SELECT DISTINCT OwnerId FROM dbo.Incident WHERE OwnerIdName = @HOwner AND OwnerId IS NOT NULL) h) = 1
    SELECT DISTINCT @HId = OwnerId FROM dbo.Incident WHERE OwnerIdName = @HOwner AND OwnerId IS NOT NULL;
SELECT COUNT_BIG(i.IncidentId) AS ChosenOwnerTotal FROM dbo.Incident i
WHERE i.OwnerId = @HId HAVING @HId IS NOT NULL;
SELECT TOP (@PageSize) i.TicketNumber, i.OwnerIdName, i.StateCode, i.CreatedOn FROM dbo.Incident i
WHERE i.OwnerId = @HId ORDER BY i.CreatedOn DESC, i.IncidentId DESC;

-- I. رتبه‌بندی فقط با ارز واحد و میانگین مستقل هر مشتری در هر ارز.
WITH Basis AS (
    SELECT MIN(CONVERT(char(36),TransactionCurrencyId)) AS CurrencyKey FROM dbo.InvoiceBase
    WHERE TotalAmount IS NOT NULL
    HAVING COUNT(DISTINCT TransactionCurrencyId) = 1 AND COUNT_BIG(*) = COUNT_BIG(TransactionCurrencyId)
), Totals AS (
    SELECT f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId, SUM(f.TotalAmount) AS TotalAmount
    FROM dbo.InvoiceBase f JOIN Basis b ON CONVERT(char(36),f.TransactionCurrencyId) = b.CurrencyKey
    WHERE f.CustomerId IS NOT NULL AND f.CustomerIdType IN (@Account,@Contact) AND f.TotalAmount IS NOT NULL
    GROUP BY f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId
)
SELECT TOP (@RankSize) COALESCE(a.Name,c.FullName) AS CustomerName, cur.CurrencyName, t.TotalAmount
FROM Totals t
LEFT JOIN dbo.Account a ON t.CustomerIdType = @Account AND a.AccountId = t.CustomerId
LEFT JOIN dbo.Contact c ON t.CustomerIdType = @Contact AND c.ContactId = t.CustomerId
LEFT JOIN dbo.TransactionCurrencyBase cur ON cur.TransactionCurrencyId = t.TransactionCurrencyId
ORDER BY t.TotalAmount DESC, t.CustomerId, t.CustomerIdType, t.TransactionCurrencyId;
WITH Means AS (
    SELECT f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId,
           SUM(f.TotalAmount) / NULLIF(COUNT_BIG(f.TotalAmount),0) AS AverageAmount
    FROM dbo.InvoiceBase f WHERE f.CustomerId IS NOT NULL AND f.CustomerIdType IN (@Account,@Contact)
    GROUP BY f.CustomerId, f.CustomerIdType, f.TransactionCurrencyId
)
SELECT COALESCE(a.Name,c.FullName) AS CustomerName, cur.CurrencyName, m.AverageAmount
FROM Means m
LEFT JOIN dbo.Account a ON m.CustomerIdType = @Account AND a.AccountId = m.CustomerId
LEFT JOIN dbo.Contact c ON m.CustomerIdType = @Contact AND c.ContactId = m.CustomerId
LEFT JOIN dbo.TransactionCurrencyBase cur ON cur.TransactionCurrencyId = m.TransactionCurrencyId
ORDER BY m.AverageAmount DESC, m.CustomerId, m.CustomerIdType, m.TransactionCurrencyId;
