-- 18004 independent references. Run in the authorized database with the approved Reader.
DECLARE @OpenState int = 0, @AccountType int = 1, @ContactType int = 2;
DECLARE @Name1 nvarchar(160) = N'نیرو فراب پاسارگاد', @Name2 nvarchar(160) = N'نیروفراب پاسارگاد';
DECLARE @CompanyId uniqueidentifier, @Matches bigint;
SELECT @CompanyId = AccountId, @Matches = COUNT_BIG(*) OVER ()
FROM (SELECT TOP (2) AccountId FROM dbo.Account WHERE Name IN (@Name1, @Name2) ORDER BY AccountId) AS candidates;

-- 1. Open ticket count
SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i WHERE i.StateCode = @OpenState;
-- 2. Open ticket list
SELECT TOP (50) i.TicketNumber, COUNT_BIG(*) OVER () AS n FROM dbo.Incident AS i
WHERE i.StateCode = @OpenState ORDER BY i.CreatedOn DESC, i.IncidentId DESC;
-- 3, 4 and 6 require a unique account
IF COALESCE(@Matches, 0) = 1
BEGIN
    SELECT COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i
    WHERE i.CustomerId = @CompanyId AND i.CustomerIdType = @AccountType;
    SELECT TOP (200) i.InvoiceId, i.InvoiceNumber, i.TotalAmount, i.TransactionCurrencyId
    FROM dbo.InvoiceBase AS i WHERE i.CustomerId = @CompanyId AND i.CustomerIdType = @AccountType
    ORDER BY i.CreatedOn DESC, i.InvoiceId DESC;
    SELECT TOP (2) a.Telephone1 FROM dbo.Account AS a WHERE a.AccountId = @CompanyId;
END;
-- 5. Customer ranking by typed identity
SELECT TOP (200) i.CustomerId, i.CustomerIdType, COUNT_BIG(i.IncidentId) AS n
FROM dbo.Incident AS i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType, @ContactType)
GROUP BY i.CustomerId, i.CustomerIdType ORDER BY n DESC, i.CustomerIdType, i.CustomerId;
-- 7. Confirm the amount has a single comparable currency before executing its maximum
SELECT TOP (2) TransactionCurrencyId FROM dbo.InvoiceBase
WHERE TotalAmount IS NOT NULL AND TransactionCurrencyId IS NOT NULL GROUP BY TransactionCurrencyId;
IF (SELECT COUNT_BIG(DISTINCT TransactionCurrencyId) FROM dbo.InvoiceBase
    WHERE TotalAmount IS NOT NULL AND TransactionCurrencyId IS NOT NULL) = 1
    SELECT TOP (1) i.CustomerId, i.CustomerIdType, i.TransactionCurrencyId, i.TotalAmount
    FROM dbo.InvoiceBase AS i WHERE i.CustomerId IS NOT NULL AND i.CustomerIdType IN (@AccountType, @ContactType)
        AND i.TotalAmount IS NOT NULL AND i.TransactionCurrencyId IS NOT NULL
    ORDER BY i.TotalAmount DESC, i.InvoiceId;
-- 8. The independent owner Reader has OwnerId. The Text-to-SQL engine does not.
SELECT TOP (200) i.OwnerId, COUNT_BIG(i.IncidentId) AS n FROM dbo.Incident AS i
WHERE i.StateCode = @OpenState GROUP BY i.OwnerId ORDER BY n DESC, i.OwnerId;

-- Product SQL recorded by 18004, with the actual approved bind values.
-- 1. count-open, a4fa822b-8ce5-4aee-a9c5-eddb1bd24a66
DECLARE @Engine1_p1 bigint = 0;
SELECT COUNT_BIG(*) AS [OpenIncidentCount] FROM [dbo].Incident WHERE [StateCode] = @Engine1_p1;
-- 2. list-open, 3fc9ebf8-9757-467e-96e7-50bbc06c5901
DECLARE @Engine2_p1 bigint = 0;
SELECT TOP 100 [IncidentId], [TicketNumber], [CustomerId], [CustomerIdType], [StateCode], [CreatedOn] FROM [dbo].[Incident] WHERE [StateCode] = @Engine2_p1;
-- 3. company-count, 2d30c1f1-3138-4254-8ba8-7941c99a4295
SELECT COUNT_BIG([IncidentId]) AS [IncidentCount] FROM [dbo].[Incident] WHERE Incident.CustomerId = @CompanyId AND Incident.CustomerIdType = 1;
-- 4. invoice-company, 62498816-9c50-4a66-bf2d-4c967a4d3e2a
SELECT TOP 200 [InvoiceId], [InvoiceNumber], [CustomerId], [CustomerIdType], [OpportunityId], [TransactionCurrencyId], [TotalAmount], [CreatedOn], [StateCode] FROM [dbo].[InvoiceBase] WHERE InvoiceBase.CustomerId = @CompanyId AND InvoiceBase.CustomerIdType = 1;
-- 6. phone, da8f2868-4d72-4860-8cb8-eff75f159f0e
SELECT TOP 200 [Telephone1] FROM [dbo].[Account] WHERE Account.AccountId = @CompanyId;
-- 7. invoice-max-company, f91792fa-8886-4096-80e4-45eaa3839510
SELECT TOP 1 [InvoiceBase].[CustomerId] AS [CustomerId], [InvoiceBase].[CustomerIdType] AS [CustomerIdType], [InvoiceBase].[TotalAmount] AS [TotalAmount], [InvoiceBase].[TransactionCurrencyId] AS [TransactionCurrencyId] FROM [dbo].[InvoiceBase] AS [InvoiceBase] ORDER BY [InvoiceBase].[TotalAmount] DESC;
