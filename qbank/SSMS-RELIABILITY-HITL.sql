-- RELIABILITY-HITL. مرجع خواندنی برای SSMS روی پایگاه CRM.
-- ۲۶ و ۲۷ آبان ۱۴۰۵. ابتدای آبان ۱۴۰۵ در تهران برابر 2026-10-23 است.
-- نام دقیق گزینهٔ دوم را پس از انتخاب در پنل در @OtherCompany بنویسید.
DECLARE @MonthStartLocal date = '20261023';
DECLARE @NowUtc datetime2 = SYSUTCDATETIME();
DECLARE @TodayTehran date = CONVERT(date, @NowUtc AT TIME ZONE 'UTC' AT TIME ZONE 'Iran Standard Time');
DECLARE @WeekStartTehran date = DATEADD(day, -DATEDIFF(day, '19000106', @TodayTehran) % 7, @TodayTehran);
DECLARE @MonthStartUtc datetime2 = CONVERT(datetime2, CONVERT(datetime2, @MonthStartLocal) AT TIME ZONE 'Iran Standard Time' AT TIME ZONE 'UTC');
DECLARE @TodayStartUtc datetime2 = CONVERT(datetime2, CONVERT(datetime2, @TodayTehran) AT TIME ZONE 'Iran Standard Time' AT TIME ZONE 'UTC');
DECLARE @WeekStartUtc datetime2 = CONVERT(datetime2, CONVERT(datetime2, @WeekStartTehran) AT TIME ZONE 'Iran Standard Time' AT TIME ZONE 'UTC');
DECLARE @PriorCompany nvarchar(200) = N'ملک مقوا';
DECLARE @FirstCompany nvarchar(200) = N'نیرو فراب پاسارگاد';
DECLARE @OtherCompany nvarchar(200) = NULL;
DECLARE @OpportunityWonStatus int = 3;
DECLARE @LegalCustomerType int = 1;

EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
    -- ۱ و ۲ و ۱۴. نمای استاندارد و حق واقعی سطح شیء و ستون برای پنل
    WITH view_names AS (
        SELECT v.Name FROM (VALUES
            (N'ActivityPointer'), (N'PhoneCall'), (N'Email'), (N'Appointment'), (N'Task'),
            (N'Lead'), (N'Quote'), (N'SalesOrder'), (N'Invoice'), (N'Product'), (N'Contract'),
            (N'Campaign'), (N'BusinessUnit'), (N'Team'), (N'StringMap')
        ) AS v(Name)
    )
    SELECT v.Name,
           HAS_PERMS_BY_NAME(N'dbo.' + QUOTENAME(v.Name),'OBJECT','SELECT') AS ObjectSelect,
           (SELECT COUNT_BIG(c.column_id) FROM sys.columns c
            WHERE c.object_id = OBJECT_ID(N'dbo.' + QUOTENAME(v.Name), 'V')
              AND HAS_PERMS_BY_NAME(N'dbo.' + QUOTENAME(v.Name),'OBJECT','SELECT',c.name,'COLUMN') = 1) AS ReadableColumns
    FROM view_names v ORDER BY v.Name;

    -- ۳، ۴، ۱۲ و ۱۵. شمارش باز، فهرست باز و فقط جزئیات دو ردیف درخواستی
    SELECT COUNT_BIG(IncidentId) AS OpenTickets FROM dbo.Incident WHERE StateCode = 0;
    SELECT TicketNumber, Title, CreatedOn FROM dbo.Incident WHERE StateCode = 0
    ORDER BY CreatedOn DESC, IncidentId DESC;
    WITH ranked AS (
        SELECT IncidentId, ROW_NUMBER() OVER (ORDER BY CreatedOn DESC, IncidentId DESC) AS Ordinal
        FROM dbo.Incident WHERE StateCode = 0
    )
    SELECT r.Ordinal, i.TicketNumber, i.Title, i.Description
    FROM ranked r JOIN dbo.Incident i ON i.IncidentId = r.IncidentId
    WHERE r.Ordinal IN (3, 4) ORDER BY r.Ordinal;

    -- ۵، ۶ و ۷. گزینه‌های نام و شمارش هر شرکت با دامنهٔ مستقل
    SELECT a.Name
    FROM dbo.Account a
    CROSS APPLY (VALUES(REPLACE(REPLACE(REPLACE(REPLACE(a.Name,N'ي',N'ی'),N'ك',N'ک'),NCHAR(8204),N''),N' ',N''))) n(CanonicalName)
    WHERE n.CanonicalName LIKE N'%ملک%' OR n.CanonicalName LIKE N'%نیروفراب%'
    ORDER BY a.Name, a.AccountId;

    SELECT a.Name, COUNT_BIG(i.IncidentId) AS OpenTickets
    FROM dbo.Account a
    LEFT JOIN dbo.Incident i ON i.CustomerId = a.AccountId
      AND i.CustomerIdType = @LegalCustomerType AND i.StateCode = 0
    WHERE a.Name IN (@PriorCompany, @FirstCompany, @OtherCompany)
    GROUP BY a.AccountId, a.Name;

    -- ۷ و ۱۵. رتبه‌بندی بدون فیلتر شرکت و تلفن مرجع
    SELECT TOP (5) CustomerId, CustomerIdType, COUNT_BIG(IncidentId) AS TicketCount
    FROM dbo.Incident WHERE CustomerId IS NOT NULL
    GROUP BY CustomerId, CustomerIdType ORDER BY TicketCount DESC, CustomerId, CustomerIdType;
    SELECT Telephone1 FROM dbo.Account WHERE Name = @FirstCompany;

    -- ۸. نام مبهم. شمارش پس از انتخاب گزینهٔ واقعی
    SELECT a.Name, COUNT_BIG(i.IncidentId) AS Tickets
    FROM dbo.Account a LEFT JOIN dbo.Incident i ON i.CustomerId = a.AccountId AND i.CustomerIdType = @LegalCustomerType
    WHERE a.Name IN (@PriorCompany, @FirstCompany, @OtherCompany)
    GROUP BY a.AccountId, a.Name;

    -- ۹. گزینه‌های کل دوره فقط برای بررسی پیشنهاد فروش، چون مبنای زمان فروش در کاتالوگ تأیید نشده است
    SELECT COUNT_BIG(OpportunityId) AS WonOpportunities FROM dbo.OpportunityBase WHERE StatusCode = @OpportunityWonStatus;
    SELECT TransactionCurrencyId, SUM(TotalAmount) AS Invoiced
    FROM dbo.InvoiceBase WHERE TransactionCurrencyId IS NOT NULL GROUP BY TransactionCurrencyId;

    -- ۱۰ و ۱۱. بازه‌های اخیر و شمارش منابع مستقل
    SELECT TicketNumber, CreatedOn FROM dbo.Incident WHERE CreatedOn >= @TodayStartUtc AND CreatedOn < @NowUtc
    ORDER BY CreatedOn DESC, IncidentId DESC;
    SELECT TicketNumber, CreatedOn FROM dbo.Incident WHERE CreatedOn >= @WeekStartUtc AND CreatedOn < @NowUtc
    ORDER BY CreatedOn DESC, IncidentId DESC;
    SELECT COUNT_BIG(IncidentId) AS AllTickets FROM dbo.Incident;
    SELECT COUNT_BIG(OpportunityId) AS AllOpportunities FROM dbo.OpportunityBase;

    -- ۱۳ و ۱۵. نمونه‌های واقعی پنل و بقیهٔ R
    SELECT COUNT_BIG(SystemUserId) AS ActiveUsers FROM dbo.SystemUser WHERE IsDisabled = 0;
    SELECT FullName, Title FROM dbo.SystemUser WHERE IsDisabled = 0 ORDER BY CreatedOn DESC, SystemUserId DESC;
    SELECT TOP (1) WITH TIES u.InternalEMailAddress, COUNT_BIG(i.IncidentId) AS OpenTickets
    FROM dbo.Incident i JOIN dbo.SystemUser u ON i.OwnerId = u.SystemUserId WHERE i.StateCode = 0
    GROUP BY u.SystemUserId, u.InternalEMailAddress ORDER BY COUNT_BIG(i.IncidentId) DESC;
    SELECT c.FullName FROM dbo.Contact c JOIN dbo.Account a ON c.ParentCustomerId = a.AccountId
    WHERE a.Name = @PriorCompany ORDER BY c.CreatedOn DESC, c.ContactId DESC;
    SELECT COUNT_BIG(ContactId) AS MonthContacts FROM dbo.Contact
    WHERE CreatedOn >= @MonthStartUtc AND CreatedOn < @NowUtc;
    SELECT COUNT_BIG(OpportunityId) AS OpenOpportunities FROM dbo.OpportunityBase WHERE StatusCode IN (1,2);
    SELECT Name, StatusCode, CreatedOn FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)
    ORDER BY CreatedOn DESC, OpportunityId DESC;
    SELECT COUNT_BIG(AccountId) AS Accounts FROM dbo.Account;
    SELECT TOP (50) Name FROM dbo.Account ORDER BY CreatedOn DESC, AccountId DESC;
END TRY
BEGIN CATCH
    REVERT;
    THROW;
END CATCH;
REVERT;

