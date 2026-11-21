-- Independent SELECT references for the retained scenarios. Use the approved Reader.
DECLARE @OpenState int=0, @AccountType int=1;
DECLARE @ExcludedTicket nvarchar(30)=N'CAS-03935', @CompanyPattern nvarchar(100)=N'%ملک%';
SELECT COUNT_BIG(*) AS OpenTickets FROM dbo.Incident WHERE StateCode=@OpenState;
SELECT TicketNumber,Title,StateCode,OwnerIdName,CreatedOn FROM dbo.Incident
WHERE StateCode=@OpenState ORDER BY CreatedOn DESC,IncidentId DESC;
WITH Ordered AS (
    SELECT IncidentId, TicketNumber, ROW_NUMBER() OVER (ORDER BY CreatedOn DESC,IncidentId DESC) AS rn
    FROM dbo.Incident WHERE StateCode=@OpenState
)
SELECT i.TicketNumber,i.Title,i.Description,i.StateCode,i.OwnerIdName
FROM Ordered o JOIN dbo.Incident i ON i.IncidentId=o.IncidentId
WHERE o.rn=3 AND o.TicketNumber NOT LIKE @ExcludedTicket+N'%';
SELECT a.Name,COUNT_BIG(i.IncidentId) AS AllTickets FROM dbo.Account a
LEFT JOIN dbo.Incident i ON i.CustomerId=a.AccountId AND i.CustomerIdType=@AccountType
WHERE a.Name LIKE @CompanyPattern GROUP BY a.AccountId,a.Name ORDER BY a.Name,a.AccountId;
