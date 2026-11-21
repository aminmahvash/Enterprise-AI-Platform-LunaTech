-- 18004. Run these read-only references in the approved database before the product SQL.
DECLARE @OpenState int = 0, @AccountType int = 1, @ContactType int = 2;
DECLARE @Name1 nvarchar(160) = N'نیرو فراب پاسارگاد', @Name2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @CompanyId uniqueidentifier, @Matches bigint;
DECLARE @AbanStartUtc datetime2(0) = '2026-10-22T20:30:00', @AbanEndUtc datetime2(0) = '2026-11-21T20:30:00';
SELECT @CompanyId = AccountId, @Matches = COUNT_BIG(*) OVER ()
FROM (SELECT TOP (2) AccountId FROM dbo.Account WHERE Name IN (@Name1, @Name2) ORDER BY AccountId) AS matched;
IF COALESCE(@Matches, 0) <> 1 THROW 51000, N'حساب باید یکتا باشد.', 1;
-- 1. شمارش کل تیکت‌های حساب
SELECT COUNT_BIG(i.IncidentId) AS TicketCount FROM dbo.Incident i
WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType;
-- 2. تیکت باز هر مالک
SELECT TOP (200) i.OwnerId,
 CASE WHEN COUNT(DISTINCT i.OwnerIdName)=1 THEN MAX(i.OwnerIdName) END AS OwnerName,
 COUNT_BIG(i.IncidentId) AS TicketCount
FROM dbo.Incident i WHERE i.StateCode=@OpenState
GROUP BY i.OwnerId ORDER BY TicketCount DESC,i.OwnerId ASC;
-- 3. تیکت باز هر مشتری
;WITH counts AS (
 SELECT TOP (200) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS TicketCount
 FROM dbo.Incident i WHERE i.StateCode=@OpenState AND i.CustomerId IS NOT NULL
 AND i.CustomerIdType IN (@AccountType,@ContactType)
 GROUP BY i.CustomerId,i.CustomerIdType ORDER BY TicketCount DESC,i.CustomerId ASC,i.CustomerIdType ASC
)
SELECT p.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM counts p
LEFT JOIN dbo.Account a ON a.AccountId=p.CustomerId AND p.CustomerIdType=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=p.CustomerId AND p.CustomerIdType=@ContactType
ORDER BY p.TicketCount DESC,p.CustomerId ASC,p.CustomerIdType ASC;
-- 4. تعداد تیکت ثبت‌شده در آبان، نیمه‌باز و UTC
SELECT COUNT_BIG(i.IncidentId) AS TicketCount FROM dbo.Incident i
WHERE i.CreatedOn>=@AbanStartUtc AND i.CreatedOn<@AbanEndUtc;
-- 5. بیشترین فاکتور و مشتری همان ردیف، پس از احراز یک ارز قابل مقایسه
IF (SELECT COUNT_BIG(DISTINCT TransactionCurrencyId) FROM dbo.InvoiceBase
 WHERE TotalAmount IS NOT NULL AND TransactionCurrencyId IS NOT NULL) = 1
BEGIN
 ;WITH highest AS (
  SELECT TOP (1) i.CustomerId,i.CustomerIdType,i.TransactionCurrencyId,i.TotalAmount
  FROM dbo.InvoiceBase i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
  AND i.TotalAmount IS NOT NULL AND i.TransactionCurrencyId IS NOT NULL ORDER BY i.TotalAmount DESC,i.InvoiceId
 )
 SELECT h.*,COALESCE(a.Name,c.FullName) AS CustomerName,t.CurrencyName
 FROM highest h LEFT JOIN dbo.Account a ON a.AccountId=h.CustomerId AND h.CustomerIdType=@AccountType
 LEFT JOIN dbo.Contact c ON c.ContactId=h.CustomerId AND h.CustomerIdType=@ContactType
 LEFT JOIN dbo.TransactionCurrencyBase t ON t.TransactionCurrencyId=h.TransactionCurrencyId;
END;

-- SQL محصول، به‌ترتیب سؤال و سپس اجرا.
-- 1. company-count
-- اجرای 1، تلاش 1، 2026-11-10T20:27:41.381+00:00، 0f6ffa14-4d0f-4c89-9253-b94c15348e41
SELECT COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;
-- اجرای 2، تلاش 1، 2026-11-10T20:28:02.046+00:00، b5b1a8f2-61af-40fc-b950-a21c14b8892d
SELECT COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;
-- اجرای 3، تلاش 1، 2026-11-10T20:28:06.946+00:00، 57a777a2-1209-4a2d-9bbf-4be4e1382036
SELECT COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;
-- 2. owner-open
-- اجرای 1، تلاش 1، 2026-11-10T20:28:19.789+00:00، dd3e77bb-207f-40fd-a51f-4c1ad5d2e308
SELECT TOP 200 [OwnerId], COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [StateCode] = @OpenState GROUP BY [OwnerId] ORDER BY COUNT_BIG([IncidentId]) DESC, [OwnerId] ASC;
-- اجرای 2، تلاش 1، 2026-11-10T20:28:24.293+00:00، 03114ed6-ece9-451b-b683-ed0425552981
SELECT TOP 200 [OwnerId], COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [StateCode] = @OpenState GROUP BY [OwnerId] ORDER BY COUNT_BIG([IncidentId]) DESC, [OwnerId] ASC;
-- 3. customer-open
-- اجرای 1، تلاش 1، 2026-11-10T20:28:28.620+00:00، c589ac7e-dc5c-485c-9348-68d09ec8b91d
SELECT TOP 200 [CustomerId], [CustomerIdType], COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (@AccountType, @ContactType) AND [StateCode] = @OpenState GROUP BY [CustomerId], [CustomerIdType] ORDER BY COUNT_BIG(*) DESC, [CustomerId] ASC, [CustomerIdType] ASC;
-- اجرای 2، تلاش 1، 2026-11-10T20:29:01.799+00:00، d956e47d-c36f-4b09-af46-7e2f5a29b311
SELECT TOP 200 [CustomerId], [CustomerIdType], COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (@AccountType, @ContactType) AND [StateCode] = @OpenState GROUP BY [CustomerId], [CustomerIdType] ORDER BY COUNT_BIG(*) DESC, [CustomerId] ASC, [CustomerIdType] ASC;
-- 4. jalali
-- اجرای 1، تلاش 1، 2026-11-10T20:29:06.175+00:00، e1bbe48d-5450-4557-99f0-fafe4c784295
SELECT COUNT_BIG([IncidentId]) AS [cnt] FROM [dbo].[Incident] WHERE [CreatedOn] >= @AbanStartUtc AND [CreatedOn] < @AbanEndUtc;
-- اجرای 2، تلاش 1، 2026-11-10T20:29:10.257+00:00، 8b989300-e126-4a11-9987-4f14a9b69dea
SELECT COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [CreatedOn] >= @AbanStartUtc AND [CreatedOn] < @AbanEndUtc;
-- 5. invoice-max-company
-- اجرای 1، تلاش 1، 2026-11-10T20:29:15.372+00:00، e53206b6-b5e0-45a0-967e-029e992fe6b8
SELECT TOP 1 [T1].[CustomerId] AS [CustomerId], [T1].[CustomerIdType] AS [CustomerIdType], [T1].[TotalAmount] AS [TotalAmount], [T1].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [T1] ORDER BY [T1].[TotalAmount] DESC;
-- اجرای 2، تلاش 1، 2026-11-10T20:29:24.436+00:00، 49cbe56c-a5df-47ab-b882-03f8885585a9
SELECT TOP 1 [T1].[CustomerId] AS [CustomerId], [T1].[CustomerIdType] AS [CustomerIdType], [T1].[TotalAmount] AS [TotalAmount], [T1].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [T1] ORDER BY [T1].[TotalAmount] DESC;
