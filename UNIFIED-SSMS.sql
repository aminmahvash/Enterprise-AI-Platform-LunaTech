-- Reproduce on the approved database with the existing Reader. No writes.
DECLARE @OpenState int = 0, @AccountType int = 1, @ContactType int = 2;
DECLARE @CompanyName1 nvarchar(160) = N'نیرو فراب پاسارگاد', @CompanyName2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @CompanyId uniqueidentifier, @Matches bigint;
SELECT @Matches = COUNT_BIG(*) FROM dbo.Account WHERE [Name] IN (@CompanyName1, @CompanyName2);
IF @Matches <> 1 THROW 50000, N'Approved reference account is not unique.', 1;
SELECT @CompanyId = [AccountId] FROM dbo.Account WHERE [Name] IN (@CompanyName1, @CompanyName2);

-- Reader references, scenarios 1 through 5.
-- 1. Invoice sum for the independently resolved company.
SELECT SUM(i.TotalAmount) AS amount, i.TransactionCurrencyId, COUNT_BIG(i.InvoiceId) AS n
FROM dbo.InvoiceBase AS i WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType
GROUP BY i.TransactionCurrencyId ORDER BY i.TransactionCurrencyId;

-- 2. Same amount definition after resolving the corrected spelling.
SELECT SUM(i.TotalAmount) AS amount, i.TransactionCurrencyId, COUNT_BIG(i.InvoiceId) AS n
FROM dbo.InvoiceBase AS i WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType
GROUP BY i.TransactionCurrencyId ORDER BY i.TransactionCurrencyId;

-- 3a. Name clarification has no SQL. 3b. Keep the original invoice operation.
SELECT SUM(i.TotalAmount) AS amount, i.TransactionCurrencyId, COUNT_BIG(i.InvoiceId) AS n
FROM dbo.InvoiceBase AS i WHERE i.CustomerId=@CompanyId AND i.CustomerIdType=@AccountType
GROUP BY i.TransactionCurrencyId ORDER BY i.TransactionCurrencyId;

-- 4. Open tickets by owner, with StateCode bound.
SELECT TOP (50) i.OwnerId, COUNT_BIG(i.IncidentId) AS n
FROM dbo.Incident AS i WHERE i.StateCode=@OpenState GROUP BY i.OwnerId ORDER BY n DESC,i.OwnerId;
-- Reader display names for the owners of open tickets.
SELECT DISTINCT [OwnerId], [OwnerIdName] FROM dbo.Incident
WHERE [OwnerIdName] IS NOT NULL AND [OwnerId] IN (SELECT [OwnerId] FROM dbo.Incident WHERE [StateCode]=@OpenState);

-- 5. Five customers ranked by ticket count.
SELECT TOP (5) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS n
FROM dbo.Incident AS i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
GROUP BY i.CustomerId,i.CustomerIdType ORDER BY n DESC,i.CustomerId,i.CustomerIdType;
-- Resolve the approved Account.Name / Contact.FullName for those five IDs.
WITH ranked AS (
    SELECT TOP (5) i.CustomerId,i.CustomerIdType,COUNT_BIG(i.IncidentId) AS n
    FROM dbo.Incident AS i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType,@ContactType)
    GROUP BY i.CustomerId,i.CustomerIdType ORDER BY n DESC,i.CustomerId,i.CustomerIdType
)
SELECT r.CustomerId,r.CustomerIdType,r.n,COALESCE(a.[Name],c.[FullName]) AS CustomerName
FROM ranked AS r LEFT JOIN dbo.Account AS a ON r.CustomerId=a.AccountId AND r.CustomerIdType=@AccountType
LEFT JOIN dbo.Contact AS c ON r.CustomerId=c.ContactId AND r.CustomerIdType=@ContactType
ORDER BY r.n DESC,r.CustomerId,r.CustomerIdType;

-- Product result statements from the live run, with the reviewed binds above.
-- Prepared result templates matched the native audit. TOP and aliases are restored from the prepared code.
-- 1a · ac6426e2f562 · 2026-11-10T21:32:26.884+00:00
SELECT TOP 20 [TransactionCurrencyId], SUM([TotalAmount]) AS [total_amount],
       COUNT_BIG([InvoiceId]) AS [document_count]
FROM [dbo].[InvoiceBase]
WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @AccountType
GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId];

-- 1b · dfb3a94eddcb · 2026-11-10T21:32:31.608+00:00
SELECT TOP 20 [TransactionCurrencyId], SUM([TotalAmount]) AS [total_amount],
       COUNT_BIG([InvoiceId]) AS [document_count]
FROM [dbo].[InvoiceBase]
WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @AccountType
GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId];

-- 2a · 6524607ffe9a · 2026-11-10T21:33:02.131+00:00
SELECT TOP 20 [TransactionCurrencyId], SUM([TotalAmount]) AS [total_amount],
       COUNT_BIG([InvoiceId]) AS [document_count]
FROM [dbo].[InvoiceBase]
WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @AccountType
GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId];

-- 2b · 801ceb1b0d92 · 2026-11-10T21:33:06.662+00:00
SELECT TOP 20 [TransactionCurrencyId], SUM([TotalAmount]) AS [total_amount],
       COUNT_BIG([InvoiceId]) AS [document_count]
FROM [dbo].[InvoiceBase]
WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @AccountType
GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId];

-- 3b · 415fd273c8f8 · 2026-11-10T21:37:23.114+00:00
SELECT TOP 20 [TransactionCurrencyId], SUM([TotalAmount]) AS [total_amount],
       COUNT_BIG([InvoiceId]) AS [document_count]
FROM [dbo].[InvoiceBase]
WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @AccountType
GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId];

-- 3a produced clarification. The initial 3b hit Gemini 503.
-- The old retry (745f53066163) queried account detail and returned no invoice aggregate.
-- That unrelated account detail projection is excluded here because it can return a phone number.

-- 4 · 6ba5a1e92cfc
SELECT TOP 200 [OwnerId], COUNT_BIG([IncidentId]) AS [TicketCount] FROM [dbo].[Incident] WHERE [StateCode] = @OpenState GROUP BY [OwnerId] ORDER BY COUNT_BIG([IncidentId]) DESC, [OwnerId] ASC;

-- 5 · 9c6be6d56824
SELECT TOP 5 [CustomerId], [CustomerIdType], COUNT_BIG(*) AS TicketCount FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (@AccountType, @ContactType) GROUP BY [CustomerId], [CustomerIdType] ORDER BY COUNT_BIG(*) DESC, [CustomerId] ASC, [CustomerIdType] ASC;
