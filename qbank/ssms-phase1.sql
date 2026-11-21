USE [LunaGroup_MSCRM];
GO
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
    DECLARE @objects TABLE (id int IDENTITY, s sysname, n sysname);
    INSERT INTO @objects (s,n) VALUES
        ('sys','tables'),('sys','views'),('sys','columns'),('dbo','StringMap'),('dbo','StringMapBase'),
        ('MetadataSchema','Entity'),('MetadataSchema','Attribute'),('MetadataSchema','Relationship'),
        ('MetadataSchema','LocalizedLabel'),('dbo','ActivityPointer'),('dbo','SystemUser'),
        ('dbo','Opportunity'),('dbo','Incident'),('dbo','Account'),('dbo','Contact'),('dbo','Invoice'),
        ('dbo','Lead'),('dbo','Quote');
    DECLARE @results TABLE (object_name nvarchar(261), has_select int, probe nvarchar(30), error_number int);
    DECLARE @i int=1, @s sysname, @n sysname, @object nvarchar(261), @sql nvarchar(max), @perm int, @row int;
    WHILE @i <= (SELECT COUNT(*) FROM @objects)
    BEGIN
        SELECT @s=s, @n=n FROM @objects WHERE id=@i;
        SET @object = QUOTENAME(@s)+'.'+QUOTENAME(@n);
        SET @perm = HAS_PERMS_BY_NAME(@object,'OBJECT','SELECT');
        SET @row = NULL;
        BEGIN TRY
            SET @sql = N'SELECT TOP (1) @row = 1 FROM '+@object;
            EXEC sys.sp_executesql @sql, N'@row int OUTPUT', @row OUTPUT;
            INSERT INTO @results VALUES (@object,@perm,IIF(@row=1,'row','empty'),NULL);
        END TRY
        BEGIN CATCH
            INSERT INTO @results VALUES (@object,@perm,'error',ERROR_NUMBER());
        END CATCH;
        SET @i += 1;
    END;
    SELECT object_name,has_select,probe,error_number FROM @results;
    IF EXISTS (SELECT 1 FROM @results WHERE object_name='[dbo].[StringMap]' AND probe<>'error')
        EXEC sys.sp_executesql N'SELECT DISTINCT ''StringMap'' AS source, LangId FROM dbo.StringMap WHERE LangId IN (1065,1033)';
    IF EXISTS (SELECT 1 FROM @results WHERE object_name='[dbo].[StringMapBase]' AND probe<>'error')
        EXEC sys.sp_executesql N'SELECT DISTINCT ''StringMapBase'' AS source, LangId FROM dbo.StringMapBase WHERE LangId IN (1065,1033)';
END TRY
BEGIN CATCH
    REVERT;
    THROW;
END CATCH;
REVERT;
GO


USE [LunaGroup_MSCRM];
GO
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
    -- Independent references. Print no record descriptions or phone values.
    DECLARE @open int=0, @account int=1, @ordinal int=3;
    DECLARE @excluded nvarchar(40)=N'CAS-03935%';
    DECLARE @company nvarchar(100)=N'%نیرو فراب%';

    SELECT COUNT_BIG(IncidentId) AS open_tickets FROM dbo.Incident WHERE StateCode=@open;
    SELECT COUNT_BIG(IncidentId) AS list_rows FROM
        (SELECT TOP (200) IncidentId FROM dbo.Incident WHERE StateCode=@open ORDER BY CreatedOn DESC, IncidentId DESC) AS page;
    WITH Ordered AS (
        SELECT TicketNumber, ROW_NUMBER() OVER (ORDER BY CreatedOn DESC, IncidentId DESC) AS rn
        FROM dbo.Incident WHERE StateCode=@open
    )
    SELECT COUNT_BIG(*) AS third_row_eligible FROM Ordered WHERE rn=@ordinal AND TicketNumber NOT LIKE @excluded;

    SELECT TOP (5) COUNT_BIG(IncidentId) AS ticket_count
    FROM dbo.Incident WHERE CustomerIdType=@account AND CustomerId IS NOT NULL
    GROUP BY CustomerId ORDER BY ticket_count DESC, CustomerId;

    SELECT StatusCode, COUNT_BIG(*) AS distribution FROM dbo.Opportunity GROUP BY StatusCode ORDER BY StatusCode;
    SELECT COUNT_BIG(*) AS open_opportunities FROM dbo.Opportunity WHERE StatusCode IN (1,2);
    SELECT COUNT_BIG(AccountId) AS matched_companies, COUNT_BIG(Telephone1) AS companies_with_primary_phone
    FROM dbo.Account WHERE Name LIKE @company;

    SELECT s.name AS schema_name, o.name AS object_name,
           HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(o.name),'OBJECT','SELECT') AS has_select
    FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
    WHERE s.name='dbo' AND o.name IN ('Incident','Account') AND o.type IN ('U','V');
    SELECT c.name AS column_name, t.name AS data_type, c.max_length, c.precision, c.scale
    FROM sys.columns c JOIN sys.types t ON t.user_type_id=c.user_type_id
    WHERE c.object_id=OBJECT_ID('dbo.Incident') ORDER BY c.column_id;
END TRY
BEGIN CATCH
    REVERT;
    THROW;
END CATCH;
REVERT;
GO

