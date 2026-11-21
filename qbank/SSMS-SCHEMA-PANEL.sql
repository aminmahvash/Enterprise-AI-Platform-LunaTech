-- SCHEMA-PANEL / SSMS. خواندنی است. نتیجهٔ رکوردها در گزارش کپی نشود.
-- یک مدیر مجاز در پایگاه CRM اجرا کند. از SELECT مربوط به سومی/چهارمی استفاده کنید.
-- ابتدای ماه شمسی برای ۲۶ آبان ۱۴۰۵ برابر 2026-10-23 در تهران است. در ماه بعد مقدار را به‌روز کنید.
DECLARE @FirstOfSolarMonth date = '20261023';
DECLARE @NowUtc datetime2 = SYSUTCDATETIME();
DECLARE @MonthStartUtc datetime2 = CONVERT(datetime2,
    CONVERT(datetime2, @FirstOfSolarMonth) AT TIME ZONE 'Iran Standard Time' AT TIME ZONE 'UTC');
DECLARE @Company nvarchar(150) = N'ملک مقوا';
-- پس از انتخاب گزینهٔ نیرو فراب در پنل، نام دقیق همان گزینه را اینجا وارد کنید.
DECLARE @NewCompany nvarchar(150) = NULL;
DECLARE @AccountCustomerType int = 1;

EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
    -- ت۱ و ت۲. شمارش و فهرست کاربران فعال
    SELECT COUNT_BIG(SystemUserId) AS ActiveUsers FROM dbo.SystemUser WHERE IsDisabled = 0;
    SELECT FullName, Title FROM dbo.SystemUser WHERE IsDisabled = 0
    ORDER BY CreatedOn DESC, SystemUserId DESC;

    -- ت۳. تمام کاربران هم‌رتبه در صورت تساوی
    SELECT TOP (1) WITH TIES u.InternalEMailAddress, COUNT_BIG(*) AS OpenTickets
    FROM dbo.Incident AS i
    JOIN dbo.SystemUser AS u ON u.SystemUserId = i.OwnerId
    WHERE i.StateCode = 0
    GROUP BY u.SystemUserId, u.InternalEMailAddress
    ORDER BY COUNT_BIG(*) DESC;

    -- ت۴ و ت۵. مخاطبان شرکت و تعداد مخاطبان از ابتدای ماه شمسی
    SELECT c.FullName, c.Telephone1, c.EMailAddress1, c.CreatedOn
    FROM dbo.Contact AS c
    JOIN dbo.Account AS a ON a.AccountId = c.ParentCustomerId
    WHERE a.Name = @Company
    ORDER BY c.CreatedOn DESC, c.ContactId DESC;
    SELECT COUNT_BIG(ContactId) AS NewContacts
    FROM dbo.Contact
    WHERE CreatedOn >= @MonthStartUtc AND CreatedOn < @NowUtc;

    -- ت۷. وضعیت نمای فعالیت و نگاشت گزینه‌ها. هیچ فراخوانی انتخاب رکورد در این دو نما انجام نمی‌شود.
    SELECT HAS_PERMS_BY_NAME('dbo.ActivityPointer', 'OBJECT', 'SELECT') AS ActivityViewSelect,
           HAS_PERMS_BY_NAME('dbo.StringMap', 'OBJECT', 'SELECT') AS StringMapViewSelect;
    SELECT o.name AS ObjectName, c.name AS ColumnName,
           HAS_PERMS_BY_NAME(QUOTENAME(s.name) + '.' + QUOTENAME(o.name), 'OBJECT', 'SELECT', c.name, 'COLUMN') AS CanRead
    FROM sys.objects AS o JOIN sys.schemas AS s ON s.schema_id = o.schema_id
    JOIN sys.columns AS c ON c.object_id = o.object_id
    WHERE s.name = 'dbo' AND o.name IN ('ActivityPointer', 'StringMap');

    -- ث. گزینه‌های نیرو فراب برای تطبیق ی/ک و فاصله و نیم‌فاصله
    SELECT Name
    FROM dbo.Account
    WHERE REPLACE(REPLACE(REPLACE(REPLACE(Name, N'ي', N'ی'), N'ك', N'ک'), NCHAR(8204), N''), N' ', N'')
          LIKE N'%نیروفراب%'
    ORDER BY Name, AccountId;

    -- ث. شمارش نام صریح و ارجاع بعد از انتخاب، سپس شمارش بدون فیلتر
    SELECT a.Name, COUNT_BIG(i.IncidentId) AS OpenTickets
    FROM dbo.Account AS a LEFT JOIN dbo.Incident AS i
      ON i.CustomerId = a.AccountId AND i.CustomerIdType = @AccountCustomerType AND i.StateCode = 0
    WHERE a.Name IN (@Company, @NewCompany)
    GROUP BY a.AccountId, a.Name;
    SELECT COUNT_BIG(*) AS OpenTickets FROM dbo.Incident WHERE StateCode = 0;

    -- ج و پایه. فهرست باز، رتبه و جزئیات ردیف سوم/چهارم
    SELECT IncidentId, TicketNumber, Title, StateCode, CreatedOn
    FROM dbo.Incident WHERE StateCode = 0 ORDER BY CreatedOn DESC, IncidentId DESC;
    WITH r AS (
        SELECT IncidentId, TicketNumber, ROW_NUMBER() OVER (ORDER BY CreatedOn DESC, IncidentId DESC) AS Ordinal
        FROM dbo.Incident WHERE StateCode = 0
    )
    SELECT r.Ordinal, i.TicketNumber, i.Title, i.Description
    FROM r JOIN dbo.Incident AS i ON i.IncidentId = r.IncidentId
    WHERE r.Ordinal IN (3, 4) AND r.TicketNumber <> 'CAS-03935' ORDER BY r.Ordinal;

    -- مسیر بازبینی‌شدهٔ v0 برای فرصت در 18004
    SELECT COUNT_BIG(*) AS OpenOpportunities FROM dbo.OpportunityBase WHERE StatusCode IN (1, 2);
    SELECT OpportunityId, Name, StatusCode, CreatedOn FROM dbo.OpportunityBase WHERE StatusCode IN (1, 2)
    ORDER BY CreatedOn DESC, OpportunityId DESC;
    SELECT COUNT_BIG(AccountId) AS Customers FROM dbo.Account;
    SELECT TOP (50) AccountId, Name FROM dbo.Account ORDER BY CreatedOn DESC, AccountId DESC;
    SELECT TOP (5) CustomerId, CustomerIdType, COUNT_BIG(*) AS Total
    FROM dbo.Incident WHERE CustomerId IS NOT NULL GROUP BY CustomerId, CustomerIdType
    ORDER BY Total DESC, CustomerId, CustomerIdType;
    SELECT Telephone1 FROM dbo.Account WHERE Name = N'نیرو فراب پاسارگاد';
END TRY
BEGIN CATCH
    REVERT;
    THROW;
END CATCH;
REVERT;

