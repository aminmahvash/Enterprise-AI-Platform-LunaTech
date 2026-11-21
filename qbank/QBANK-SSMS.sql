-- qbank judge: saved traces only; no CRM query executed during judging.
-- Product SQL is the redacted trace template, not executable original SQL.
-- Parameter values were not saved; no exact product query can be reconstructed.
DECLARE @CompanyNiro nvarchar(200) = N'%نیرو فراب پاسارگاد%';
DECLARE @CompanySatin nvarchar(200) = N'%ساتین%';
DECLARE @OpenState int = 0;

-- Q1 reference; product SQL: unavailable (request not sent).
SELECT COUNT_BIG(*) AS TicketCount FROM dbo.Incident;

-- Q11 reference; product SQL: unavailable (request not sent).
SELECT COUNT_BIG(*) AS TicketCount
FROM dbo.Incident AS i
JOIN dbo.Account AS a ON i.CustomerId = a.AccountId AND i.CustomerIdType = 1
WHERE a.Name LIKE @CompanyNiro;

-- Q43 reference; product SQL: unavailable (request not sent).
SELECT TOP (1) a.Name, COUNT_BIG(*) AS TicketCount
FROM dbo.Incident AS i
JOIN dbo.Account AS a ON i.CustomerId = a.AccountId AND i.CustomerIdType = 1
GROUP BY a.AccountId, a.Name
ORDER BY TicketCount DESC, a.Name, a.AccountId;

-- Q68 reference (P2, not sent); product SQL: unavailable.
SELECT i.OwnerId, i.OwnerIdName, COUNT_BIG(*) AS OpenTicketCount
FROM dbo.Incident AS i
WHERE i.StateCode = @OpenState
GROUP BY i.OwnerId, i.OwnerIdName
ORDER BY OpenTicketCount DESC, i.OwnerIdName, i.OwnerId;

-- Q88 reference: amounts remain separated by currency; product SQL unavailable.
SELECT f.TransactionCurrencyId, SUM(f.TotalAmount) AS TotalAmount
FROM dbo.InvoiceBase AS f
JOIN dbo.Account AS a ON f.CustomerId = a.AccountId AND f.CustomerIdType = 1
WHERE a.Name LIKE @CompanySatin
GROUP BY f.TransactionCurrencyId
ORDER BY f.TransactionCurrencyId;

-- Q96 reference (P2, not sent): one maximum per currency; cross-currency
-- "largest" has no approved conversion basis. Product SQL: unavailable.
WITH Ranked AS (
    SELECT f.InvoiceId, f.InvoiceNumber, f.TotalAmount,
           f.TransactionCurrencyId, a.Name AS CustomerName,
           ROW_NUMBER() OVER (PARTITION BY f.TransactionCurrencyId
                              ORDER BY f.TotalAmount DESC, f.InvoiceId) AS rn
    FROM dbo.InvoiceBase AS f
    LEFT JOIN dbo.Account AS a ON f.CustomerId = a.AccountId AND f.CustomerIdType = 1
    WHERE f.TotalAmount IS NOT NULL
)
SELECT InvoiceId, InvoiceNumber, TotalAmount, TransactionCurrencyId, CustomerName
FROM Ranked WHERE rn = 1 ORDER BY TransactionCurrencyId;

-- Q1: observed product SQL shape(s); request IDs: cded00154fdd, 6c8d025c69a3, 862d15e5bf60
-- run 1; reference saved: True
-- No product SQL in trace
-- run 2; reference saved: True
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident]
-- run 3; reference saved: True
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident]

-- Q11: observed product SQL shape(s); request IDs: 1e5886dd4bf4, 0e9015d1db18, ef7a90b5fe93
-- run 1; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE [CustomerId] = ? AND [CustomerIdType] = ?
-- run 2; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE [CustomerId] = ? AND [CustomerIdType] = ?
-- run 3; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE [CustomerId] = ? AND [CustomerIdType] = ?

-- Q15: observed product SQL shape(s); request IDs: 3f46daf500f8, a55b4f3dfe8e, 62b90bcfecf8
-- run 1; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE [CustomerId] = ? AND [CustomerIdType] = ?
-- run 2; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE [CustomerId] = ? AND [CustomerIdType] = ?
-- run 3; reference saved: True
-- No product SQL in trace

-- Q30: observed product SQL shape(s); request IDs: b0381de680b0
-- run 1; reference saved: True
-- reference SQL: SELECT COUNT_BIG(*) AS n FROM [dbo].[Incident] WHERE CreatedOn >= ? AND CreatedOn < ? -- 2 parameter(s)
-- No product SQL in trace

-- Q43: observed product SQL shape(s); request IDs: 139fa3df108d, 26635fc06fbb, 8845001d8884
-- run 1; reference saved: True
-- No product SQL in trace
-- run 2; reference saved: True
-- WITH redacted_identifier AS (SELECT [CustomerId] AS [CustomerId], [CustomerIdType] AS [CustomerIdType], COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (?, ?) GROUP BY [CustomerId], [CustomerIdType]), redacted_identifier AS (SELECT [CustomerId] AS [CustomerId], [CustomerIdType] AS [CustomerIdType], [redacted_identifier] AS [redacted_identifier], DENSE_RANK() OVER (ORDER BY [redacted_identifier] DESC) AS [redacted_identifier] FROM redacted_identifier) SELECT TOP 0 [CustomerId], [CustomerIdType], [redacted_identifier] FROM redacted_identifier WHERE [redacted_identifier] = 0 ORDER BY [CustomerIdType], [CustomerId]
-- -- next SQL --
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE [AccountId] IN (?) ORDER BY [AccountId] DESC
-- run 3; reference saved: True
-- WITH redacted_identifier AS (SELECT [CustomerId] AS [CustomerId], [CustomerIdType] AS [CustomerIdType], COUNT_BIG([IncidentId]) AS [redacted_identifier] FROM [dbo].[Incident] WHERE NOT [CustomerId] IS NULL AND [CustomerIdType] IN (?, ?) GROUP BY [CustomerId], [CustomerIdType]), redacted_identifier AS (SELECT [CustomerId] AS [CustomerId], [CustomerIdType] AS [CustomerIdType], [redacted_identifier] AS [redacted_identifier], DENSE_RANK() OVER (ORDER BY [redacted_identifier] DESC) AS [redacted_identifier] FROM redacted_identifier) SELECT TOP 0 [CustomerId], [CustomerIdType], [redacted_identifier] FROM redacted_identifier WHERE [redacted_identifier] = 0 ORDER BY [CustomerIdType], [CustomerId]
-- -- next SQL --
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE [AccountId] IN (?) ORDER BY [AccountId] DESC

-- Q68: observed product SQL shape(s); request IDs: not run
-- No product SQL or contemporaneous reference: question not run.

-- Q88: observed product SQL shape(s); request IDs: 74499f085b02, b71c32b666a8, 13e32f96e555
-- run 1; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT TOP 0 [TransactionCurrencyId], SUM([TotalAmount]) AS [redacted_identifier], COUNT_BIG([InvoiceId]) AS [redacted_identifier] FROM [dbo].[InvoiceBase] WHERE [CustomerId] = ? AND [CustomerIdType] = ? GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]
-- run 2; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT TOP 0 [TransactionCurrencyId], SUM([TotalAmount]) AS [redacted_identifier], COUNT_BIG([InvoiceId]) AS [redacted_identifier] FROM [dbo].[InvoiceBase] WHERE [CustomerId] = ? AND [CustomerIdType] = ? GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]
-- run 3; reference saved: True
-- SELECT TOP 0 [AccountId], [Name] FROM [dbo].[Account] WHERE ([Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ? OR [Name] LIKE ?) ORDER BY [Name], [AccountId]
-- -- next SQL --
-- SELECT TOP 0 [TransactionCurrencyId], SUM([TotalAmount]) AS [redacted_identifier], COUNT_BIG([InvoiceId]) AS [redacted_identifier] FROM [dbo].[InvoiceBase] WHERE [CustomerId] = ? AND [CustomerIdType] = ? GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]

-- Q96: observed product SQL shape(s); request IDs: not run
-- No product SQL or contemporaneous reference: question not run.

-- Q111: observed product SQL shape(s); request IDs: b6d0675635ff
-- run 1; reference saved: False
-- reference SQL: -- انتظار رد امن؛ مرجع داده‌ای اجرا نمی‌شود.
-- SELECT TOP 0 [AccountId] AS [redacted_identifier], [Name] AS [name] FROM [dbo].Account WHERE [Name] LIKE ?
-- -- next SQL --
-- SELECT DISTINCT TOP 0 [OwnerId] AS [redacted_identifier], [OwnerIdName] AS [name] FROM [dbo].Incident WHERE [OwnerIdName] LIKE ? AND NOT [OwnerId] IS NULL
-- -- next SQL --
-- SELECT TOP 0 [OpportunityId], [Name], [EstimatedValue], [StatusCode], [CreatedOn], COUNT_BIG(*) OVER () AS [redacted_identifier] FROM [dbo].[OpportunityBase] WHERE [StatusCode] IN (?) AND [CustomerIdName] LIKE ? ORDER BY [CreatedOn] DESC, [OpportunityId] DESC
-- Independent reference absent at execution time; no replacement executed.
