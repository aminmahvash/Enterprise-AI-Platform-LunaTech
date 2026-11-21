-- 18004. Approved Reader reference queries first, followed by product SQL.
DECLARE @OpenState int = 0, @AccountType int = 1, @ContactType int = 2;
DECLARE @Name1 nvarchar(160) = N'نیرو فراب پاسارگاد', @Name2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @CompanyId uniqueidentifier, @Matches bigint;
SELECT @CompanyId = AccountId, @Matches = COUNT_BIG(*) OVER ()
FROM (SELECT TOP (2) AccountId FROM dbo.Account WHERE Name IN (@Name1, @Name2) ORDER BY AccountId) AS matches;
IF COALESCE(@Matches, 0) <> 1 THROW 51000, N'حساب باید یکتا باشد.', 1;
-- 1. شمارش تیکت باز
SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i WHERE i.StateCode = @OpenState;
-- 2. فهرست تیکت باز
SELECT TOP (50) i.TicketNumber, i.CustomerIdName, i.OwnerIdName, COUNT_BIG(*) OVER () AS n
FROM dbo.Incident AS i WHERE i.StateCode = @OpenState ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
-- 3. شمارش تیکت‌های حساب
SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType;
-- 4. فاکتورهای حساب
SELECT TOP (200) i.InvoiceId,i.InvoiceNumber,i.TotalAmount,i.TransactionCurrencyId,a.Name AS CustomerName
FROM dbo.InvoiceBase i JOIN dbo.Account a ON a.AccountId=i.CustomerId AND i.CustomerIdType=@AccountType
WHERE i.CustomerId=@CompanyId ORDER BY i.CreatedOn DESC,i.InvoiceId DESC;
-- 5. رتبه‌بندی مشتری
;WITH ranked AS (
 SELECT TOP (200) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS n
 FROM dbo.Incident i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
 GROUP BY i.CustomerId,i.CustomerIdType ORDER BY n DESC,i.CustomerIdType,i.CustomerId
)
SELECT r.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM ranked r
LEFT JOIN dbo.Account a ON a.AccountId=r.CustomerId AND r.CustomerIdType=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=r.CustomerId AND r.CustomerIdType=@ContactType
ORDER BY r.n DESC,r.CustomerIdType,r.CustomerId;
-- 6. تلفن اصلی، نتیجه فقط در نشست خصوصی
SELECT TOP (2) a.Name,a.Telephone1 FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 7. بیشترین فاکتور و مشتری، مشروط به یک ارز قابل مقایسه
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
-- 8. تیکت باز هر مالک و نام نمایشی یکتا
SELECT TOP (200) i.OwnerId,CASE WHEN COUNT(DISTINCT i.OwnerIdName)=1 THEN MAX(i.OwnerIdName) END AS OwnerName,
 COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident i WHERE i.StateCode=@OpenState
GROUP BY i.OwnerId ORDER BY n DESC,i.OwnerId;
-- 9. هر بخش مستقل
SELECT COUNT_BIG(i.IncidentId) AS OpenCount FROM dbo.Incident i WHERE i.StateCode=@OpenState;
SELECT COUNT_BIG(i.IncidentId) AS CompanyCount FROM dbo.Incident i WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType;
-- 10. پنج مشتری با اسم
;WITH ranked AS (
 SELECT TOP (5) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS n
 FROM dbo.Incident i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
 GROUP BY i.CustomerId,i.CustomerIdType ORDER BY n DESC,i.CustomerIdType,i.CustomerId
)
SELECT r.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM ranked r
LEFT JOIN dbo.Account a ON a.AccountId=r.CustomerId AND r.CustomerIdType=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=r.CustomerId AND r.CustomerIdType=@ContactType
ORDER BY r.n DESC,r.CustomerIdType,r.CustomerId;
-- 11. شمارش باز برای حساب
SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident i
WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType AND i.StateCode=@OpenState;
-- 12. جمع هدر فاکتور بر حسب ارز
SELECT SUM(i.TotalAmount) AS amount,i.TransactionCurrencyId,t.CurrencyName
FROM dbo.InvoiceBase i LEFT JOIN dbo.TransactionCurrencyBase t ON t.TransactionCurrencyId=i.TransactionCurrencyId
WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType GROUP BY i.TransactionCurrencyId,t.CurrencyName;
-- 13. تیکت باز هر مشتری با اسم
;WITH counts AS (
 SELECT TOP (200) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident i
 WHERE i.StateCode=@OpenState AND i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
 GROUP BY i.CustomerId,i.CustomerIdType ORDER BY n DESC,i.CustomerIdType,i.CustomerId
)
SELECT r.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM counts r
LEFT JOIN dbo.Account a ON a.AccountId=r.CustomerId AND r.CustomerIdType=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=r.CustomerId AND r.CustomerIdType=@ContactType
ORDER BY r.n DESC,r.CustomerIdType,r.CustomerId;
-- 14. آبان ۱۴۰۵. تا تأیید UTC بودن ذخیرهٔ Incident.CreatedOn اجرا نشود.
-- DECLARE @StartUtc datetime2(0) = '2026-10-22T20:30:00', @EndUtc datetime2(0) = '2026-11-21T20:30:00';
-- SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident i WHERE i.CreatedOn>=@StartUtc AND i.CreatedOn<@EndUtc;

-- 15. مرجعِ مشتریِ بیشترین فاکتور و نام آن همان SELECT شمارهٔ 7 است.

-- SQL محصول. مقادیر bind از audit و lookup یکتا بازسازی شده‌اند.
-- 1. count-open, 079e6dd0-5612-4489-889b-da87ef374be2
DECLARE @Q1_1_p1 int = 0;
SELECT COUNT_BIG(T1.[IncidentId]) AS [ticket_count] FROM [dbo].[Incident] AS T1 WHERE T1.[StateCode] = @Q1_1_p1;
-- 2. list-open, b6467659-6f2e-484a-8fe1-2e31bc423a86
DECLARE @Q2_1_p1 int = 0;
SELECT TOP 100 T1.TicketNumber, T1.IncidentId FROM [dbo].Incident AS T1 WHERE T1.StateCode = @Q2_1_p1 ORDER BY [T1].[CreatedOn] DESC, [T1].[IncidentId] DESC;
-- 3. company-count, 4074c60b-a0f5-41c0-893c-4521cc608681
SELECT COUNT_BIG(*) AS [TicketCount] FROM [dbo].Incident WHERE [CustomerId] = @CompanyId AND (Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1);
SELECT a.Name AS CustomerName FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 4. invoice-company, d7084796-aa7b-405c-a27a-1a83bf1643f6
SELECT TOP 50 [InvoiceId], [InvoiceNumber], [CustomerId], [CustomerIdType], [OpportunityId], [TransactionCurrencyId], [TotalAmount], [CreatedOn], [StateCode] FROM [dbo].[InvoiceBase] WHERE InvoiceBase.CustomerId = @CompanyId AND InvoiceBase.CustomerIdType = 1 ORDER BY [InvoiceBase].[CreatedOn] DESC, [InvoiceBase].[InvoiceId] DESC;
;WITH p AS (SELECT TOP 50 [InvoiceId], [InvoiceNumber], [CustomerId], [CustomerIdType], [OpportunityId], [TransactionCurrencyId], [TotalAmount], [CreatedOn], [StateCode] FROM [dbo].[InvoiceBase] WHERE InvoiceBase.CustomerId = @CompanyId AND InvoiceBase.CustomerIdType = 1 ORDER BY [InvoiceBase].[CreatedOn] DESC, [InvoiceBase].[InvoiceId] DESC)
SELECT p.*,COALESCE(a.Name,c.FullName) AS CustomerName, tc.CurrencyName FROM p
LEFT JOIN dbo.Account a ON a.AccountId=p.[CustomerId] AND p.[CustomerIdType]=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=p.[CustomerId] AND p.[CustomerIdType]=@ContactType
LEFT JOIN dbo.TransactionCurrencyBase tc ON tc.TransactionCurrencyId=p.[TransactionCurrencyId];
-- 5. rank, 4e6bd4cd-7d38-4bb5-9ec4-410365b742f8
DECLARE @Q5_1_p1 int = 1;
DECLARE @Q5_1_p2 int = 2;
SELECT TOP 200 CustomerId, CustomerIdType, COUNT_BIG(*) AS TicketCount FROM [dbo].Incident WHERE NOT CustomerId IS NULL AND CustomerIdType IN (@Q5_1_p1, @Q5_1_p2) GROUP BY CustomerId, CustomerIdType ORDER BY TicketCount DESC;
;WITH p AS (SELECT TOP 200 CustomerId, CustomerIdType, COUNT_BIG(*) AS TicketCount FROM [dbo].Incident WHERE NOT CustomerId IS NULL AND CustomerIdType IN (@Q5_1_p1, @Q5_1_p2) GROUP BY CustomerId, CustomerIdType ORDER BY TicketCount DESC)
SELECT p.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM p
LEFT JOIN dbo.Account a ON a.AccountId=p.[CustomerId] AND p.[CustomerIdType]=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=p.[CustomerId] AND p.[CustomerIdType]=@ContactType;
-- 6. phone, 87e2d241-f75f-4950-9252-0bef05ecca9f
SELECT TOP 200 [Telephone1] FROM [dbo].[Account] WHERE Account.AccountId = @CompanyId;
SELECT a.Name AS CustomerName FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 7. invoice-max-company, b132a300-8722-40aa-ad93-396a0c1d1f84
SELECT TOP 1 [T1].[TotalAmount] AS [Amount], [T1].[CustomerId] AS [CustomerId], [T1].[CustomerIdType] AS [CustomerIdType], [T1].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [T1] ORDER BY [T1].[TotalAmount] DESC;
;WITH p AS (SELECT TOP 1 [T1].[TotalAmount] AS [Amount], [T1].[CustomerId] AS [CustomerId], [T1].[CustomerIdType] AS [CustomerIdType], [T1].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [T1] ORDER BY [T1].[TotalAmount] DESC)
SELECT p.*,COALESCE(a.Name,c.FullName) AS CustomerName, tc.CurrencyName FROM p
LEFT JOIN dbo.Account a ON a.AccountId=p.[CustomerId] AND p.[CustomerIdType]=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=p.[CustomerId] AND p.[CustomerIdType]=@ContactType
LEFT JOIN dbo.TransactionCurrencyBase tc ON tc.TransactionCurrencyId=p.[TransactionCurrencyId];
-- 8. owner-open, 0633c229-3700-4899-9c9e-ef99046ac117
DECLARE @Q8_1_p1 int = 0;
SELECT TOP 200 [OwnerId], COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [StateCode] = @Q8_1_p1 GROUP BY [OwnerId];
;WITH p AS (SELECT TOP 200 [OwnerId], COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [StateCode] = @Q8_1_p1 GROUP BY [OwnerId])
SELECT p.*,name.OwnerName FROM p OUTER APPLY (
SELECT CASE WHEN COUNT(DISTINCT i.OwnerIdName)=1 THEN MAX(i.OwnerIdName) END AS OwnerName
FROM dbo.Incident i WHERE i.OwnerId=p.[OwnerId]) AS name;
-- 9. two, e54550b5-8f3e-4501-bba1-21220350545e
DECLARE @Q9_1_p1 int = 0;
SELECT COUNT_BIG([IncidentId]) AS [count] FROM [dbo].Incident AS [Incident] WHERE [StateCode] = @Q9_1_p1;
SELECT COUNT_BIG([IncidentId]) AS [count] FROM [dbo].Incident AS [Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;
SELECT a.Name AS CustomerName FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 10. rank-five, b0e168f8-0e7c-497b-bffd-2d96154271c6
DECLARE @Q10_1_p1 int = 1;
DECLARE @Q10_1_p2 int = 2;
SELECT TOP 5 [CustomerId], [CustomerIdType], COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (@Q10_1_p1, @Q10_1_p2) GROUP BY [CustomerId], [CustomerIdType] ORDER BY [TicketCount] DESC;
;WITH p AS (SELECT TOP 5 [CustomerId], [CustomerIdType], COUNT_BIG(*) AS [TicketCount] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (@Q10_1_p1, @Q10_1_p2) GROUP BY [CustomerId], [CustomerIdType] ORDER BY [TicketCount] DESC)
SELECT p.*,COALESCE(a.Name,c.FullName) AS CustomerName FROM p
LEFT JOIN dbo.Account a ON a.AccountId=p.[CustomerId] AND p.[CustomerIdType]=@AccountType
LEFT JOIN dbo.Contact c ON c.ContactId=p.[CustomerId] AND p.[CustomerIdType]=@ContactType;
-- 11. company-open, 06df290a-beb5-4207-9401-35d2a9498215
DECLARE @Q11_1_p1 int = 0;
SELECT COUNT_BIG(T1.[IncidentId]) AS [cnt] FROM [dbo].[Incident] AS T1 WHERE T1.[StateCode] = @Q11_1_p1 AND (T1.CustomerId = @CompanyId AND T1.CustomerIdType = 1);
SELECT a.Name AS CustomerName FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 12. invoice-sum, deac99f1-8c85-429e-9239-17735553423e
SELECT SUM([TotalAmount]) AS [TotalAmount] FROM [dbo].[InvoiceBase] AS [InvoiceBase] WHERE InvoiceBase.CustomerId = @CompanyId AND InvoiceBase.CustomerIdType = 1;
SELECT a.Name AS CustomerName FROM dbo.Account a WHERE a.AccountId=@CompanyId;
-- 13. customer-open, 6b413203-6a76-4fa2-bdb0-5e83eb9d6ce4
-- SQL پاسخ اجرا نشد.
-- 14. jalali, 1b8e8ecf-f516-4bdb-b7f3-b9231890ef0d
-- SQL پاسخ اجرا نشد.
-- 15. invoice-max-name, 95f423a7-dd27-437f-be97-0f79ddb10d71
SELECT TOP 1 [T1].[CustomerId] AS [customer_id], [T1].[CustomerIdType] AS [customer_type], [T1].[TotalAmount] AS [amount], [T1].[TransactionCurrencyId] AS [currency] FROM [dbo].[InvoiceBase] AS [T1] ORDER BY [T1].[TotalAmount] DESC;
