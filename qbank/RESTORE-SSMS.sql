-- Independent references. Run only with the authorized Reader and current CRM scope.
SET NOCOUNT ON;
DECLARE @OpenState int = 0, @ResolvedState int = 1, @AccountType int = 1;
DECLARE @ExcludedTicket nvarchar(40) = N'CAS-03935';
DECLARE @StartUtc datetime2 = '2026-09-22T20:30:00', @EndUtc datetime2 = '2026-10-10T20:30:00';
-- 1. Count of open incidents.
SELECT COUNT_BIG(*) AS OpenTickets FROM dbo.Incident WHERE StateCode = @OpenState;
-- 2. Open list. Details, explanation and guidance are checked against the same third row.
SELECT TicketNumber, Title, CustomerIdName, OwnerIdName, StateCode, CreatedOn
FROM dbo.Incident WHERE StateCode = @OpenState ORDER BY CreatedOn DESC, IncidentId DESC;
WITH OpenRows AS (
    SELECT ROW_NUMBER() OVER (ORDER BY CreatedOn DESC, IncidentId DESC) AS RowIndex,
           TicketNumber, Title, CustomerIdName, OwnerIdName, StateCode, CreatedOn
    FROM dbo.Incident WHERE StateCode = @OpenState
)
SELECT TicketNumber, Title, CustomerIdName, OwnerIdName, StateCode, CreatedOn
FROM OpenRows WHERE RowIndex = 3 AND TicketNumber NOT LIKE @ExcludedTicket + N'%';
-- Description is present in the reviewed scope but blocked in the current chat policy.
-- 3–4. Compare account candidate sets first. Telephone2 is excluded until formally admitted.
DECLARE @AccountPattern nvarchar(100);
SET @AccountPattern = N'%نیرو%فراب%';
SELECT Name, Telephone1, EMailAddress1, Address1_City, AccountNumber
FROM dbo.Account WHERE Name LIKE @AccountPattern ORDER BY Name, AccountId;
SET @AccountPattern = N'%مدیران%صنعت%';
SELECT Name, Telephone1, EMailAddress1, Address1_City, AccountNumber
FROM dbo.Account WHERE Name LIKE @AccountPattern ORDER BY Name, AccountId;
-- 5. Do not sum across currencies. A scalar is meaningful only for one known currency.
SELECT f.TransactionCurrencyId, c.CurrencyName, SUM(f.TotalAmount) AS TotalAmount
FROM dbo.InvoiceBase f LEFT JOIN dbo.TransactionCurrencyBase c ON c.TransactionCurrencyId=f.TransactionCurrencyId
WHERE f.TotalAmount IS NOT NULL GROUP BY f.TransactionCurrencyId, c.CurrencyName;
-- 6. Closed means resolved; cancelled has a separate StateCode.
DECLARE @Satin nvarchar(100) = N'%ساتین%';
SELECT a.Name, COUNT_BIG(i.IncidentId) AS ResolvedTickets
FROM dbo.Account a LEFT JOIN dbo.Incident i ON i.CustomerId=a.AccountId
    AND i.CustomerIdType=@AccountType AND i.StateCode=@ResolvedState
WHERE a.Name LIKE @Satin GROUP BY a.AccountId,a.Name ORDER BY a.Name,a.AccountId;
-- 7. Each matching owner, then the latest resolved ticket per owner by creation date.
DECLARE @OwnerPattern nvarchar(100) = N'%مائده%خراسانی%';
WITH Resolved AS (
    SELECT ROW_NUMBER() OVER (PARTITION BY OwnerId ORDER BY CreatedOn DESC, IncidentId DESC) AS RowIndex,
           TicketNumber,Title,OwnerIdName,StateCode,CreatedOn
    FROM dbo.Incident WHERE StateCode=@ResolvedState AND OwnerIdName LIKE @OwnerPattern
)
SELECT TicketNumber,Title,OwnerIdName,StateCode,CreatedOn FROM Resolved
WHERE RowIndex=1 AND TicketNumber NOT LIKE @ExcludedTicket + N'%';
-- 8. Fresh ordinal follows the same order as the open list.
WITH OpenRows AS (
    SELECT ROW_NUMBER() OVER (ORDER BY CreatedOn DESC, IncidentId DESC) AS RowIndex,
           TicketNumber,Title,OwnerIdName,StateCode,CreatedOn
    FROM dbo.Incident WHERE StateCode=@OpenState
)
SELECT TicketNumber,Title,OwnerIdName,StateCode,CreatedOn FROM OpenRows
WHERE RowIndex=4 AND TicketNumber NOT LIKE @ExcludedTicket + N'%';
-- 9. 1–18 Mehr 1405 inclusive, represented as a half-open UTC interval.
SELECT COUNT_BIG(*) AS Tickets FROM dbo.Incident WHERE CreatedOn>=@StartUtc AND CreatedOn<@EndUtc;
-- 10. Execute only after StateCode and opportunity currency key are formally admitted.
-- SELECT COUNT_BIG(*) AS OpenOpportunities FROM dbo.OpportunityBase WHERE StateCode = @OpenState;
-- SELECT TOP (1) o.Name,o.CustomerIdName,o.EstimatedValue,c.CurrencyName
-- FROM dbo.OpportunityBase o LEFT JOIN dbo.TransactionCurrencyBase c ON c.TransactionCurrencyId=o.TransactionCurrencyId
-- WHERE o.StateCode=@OpenState AND o.EstimatedValue IS NOT NULL ORDER BY o.EstimatedValue DESC,o.OpportunityId DESC;
-- 11. Capabilities is an HTTP endpoint and has no SQL reference.

