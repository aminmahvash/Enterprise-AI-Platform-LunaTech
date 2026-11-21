-- برای DBA. این فایل در ماموریت اجرا نشده است.
-- Publish در CRM ممکن است ویوها را بازسازی کند و این مجوزها بپرد. پس از Publish دوباره کنترل کنید.
-- اعمال تغییر روی LunaGroup_MSCRM مستلزم بازبینی DBA است.
USE [LunaGroup_MSCRM];
GO
-- سازگار با SQL Server 2016 و سطح سازگاری 130.
SET NOCOUNT ON;
SET XACT_ABORT ON;

IF USER_ID(N'lunatech_local_reader') IS NULL
    THROW 50001, 'Expected database user does not exist.', 1;

DECLARE @views TABLE (schema_name sysname NOT NULL, view_name sysname NOT NULL);
INSERT @views VALUES (N'dbo', N'StringMap'), (N'dbo', N'ActivityPointer'),
    (N'MetadataSchema', N'Entity'), (N'MetadataSchema', N'Attribute'),
    (N'MetadataSchema', N'Relationship'), (N'MetadataSchema', N'LocalizedLabel');

-- ماتریس ستون‌ها با sys.columns و مجوز مؤثر Reader همین سرور ثبت شد.
-- هر ستون دوباره در sys.columns کنترل می‌شود تا تغییر اسکیما بی‌صدا اعمال نشود.
DECLARE @columns TABLE (view_name sysname NOT NULL, column_name sysname NOT NULL, PRIMARY KEY (view_name,column_name));
INSERT @columns VALUES
    (N'Account',N'AccountId'), (N'Account',N'Name'), (N'Account',N'AccountNumber'),
    (N'Account',N'Address1_City'), (N'Account',N'Address1_Line1'), (N'Account',N'CreatedOn'),
    (N'Account',N'EMailAddress1'), (N'Account',N'ModifiedOn'), (N'Account',N'OwnerId'),
    (N'Account',N'OwnerIdName'), (N'Account',N'StateCode'), (N'Account',N'Telephone1'),
    (N'Contact',N'ContactId'), (N'Contact',N'CreatedOn'), (N'Contact',N'EMailAddress1'),
    (N'Contact',N'FirstName'), (N'Contact',N'FullName'), (N'Contact',N'LastName'),
    (N'Contact',N'ModifiedOn'), (N'Contact',N'OwnerId'), (N'Contact',N'OwnerIdName'),
    (N'Contact',N'ParentCustomerId'), (N'Contact',N'StateCode'), (N'Contact',N'Telephone1'),
    (N'SystemUser',N'SystemUserId'), (N'SystemUser',N'BusinessUnitId'), (N'SystemUser',N'CreatedOn'),
    (N'SystemUser',N'DomainName'), (N'SystemUser',N'FullName'), (N'SystemUser',N'InternalEMailAddress'),
    (N'SystemUser',N'IsDisabled'), (N'SystemUser',N'ModifiedOn'), (N'SystemUser',N'Title');

SELECT requested.schema_name, requested.view_name, N'نوع View تأیید نشد' AS skipped
FROM @views AS requested
WHERE OBJECT_ID(QUOTENAME(requested.schema_name)+N'.'+QUOTENAME(requested.view_name), N'V') IS NULL;

IF EXISTS (
    SELECT 1 FROM @columns AS wanted
    WHERE NOT EXISTS (
        SELECT 1 FROM sys.views AS v
        JOIN sys.schemas AS s ON s.schema_id=v.schema_id
        JOIN sys.columns AS c ON c.object_id=v.object_id
        WHERE s.name=N'dbo' AND v.name=wanted.view_name AND c.name=wanted.column_name
    )
)
    THROW 50002, 'A requested column or view changed. Review the column list first.', 1;

-- تغییرها با هویت DBA و در یک تراکنش ثبت می‌شوند. Base در فهرست نیست.
DECLARE @commands TABLE (id int IDENTITY(1,1), statement nvarchar(max) NOT NULL);
INSERT @commands (statement)
SELECT N'GRANT SELECT ON OBJECT::'+QUOTENAME(v.schema_name)+N'.'+QUOTENAME(v.view_name)+N' TO [lunatech_local_reader];'
FROM @views AS v
JOIN sys.views AS x ON x.object_id=OBJECT_ID(QUOTENAME(v.schema_name)+N'.'+QUOTENAME(v.view_name),N'V')
WHERE NOT EXISTS (
    SELECT 1 FROM sys.database_permissions AS p
    WHERE p.major_id=x.object_id AND p.minor_id=0 AND p.class=1
      AND p.grantee_principal_id=USER_ID(N'lunatech_local_reader') AND p.permission_name=N'SELECT'
);
-- فقط ستون‌های واقعی و ثبت‌شده. DENY یا GRANT قبلی دست‌نخورده می‌ماند.
-- هر سطر خروجی applied_by_phase2 را برای اسکریپت برگشت ثبت کنید.
INSERT @commands (statement)
SELECT N'GRANT SELECT ('+QUOTENAME(w.column_name)+N') ON OBJECT::[dbo].'
       +QUOTENAME(w.view_name)+N' TO [lunatech_local_reader];'
FROM @columns AS w
JOIN sys.views AS v ON v.object_id=OBJECT_ID(N'[dbo].'+QUOTENAME(w.view_name),N'V')
JOIN sys.columns AS c ON c.object_id=v.object_id AND c.name=w.column_name
WHERE NOT EXISTS (
    SELECT 1 FROM sys.database_permissions AS p
    WHERE p.major_id=v.object_id AND p.minor_id IN (0,c.column_id)
      AND p.class=1 AND p.grantee_principal_id=USER_ID(N'lunatech_local_reader')
      AND p.permission_name=N'SELECT'
);

DECLARE @statement nvarchar(max), @i int=1, @max int=(SELECT COUNT(*) FROM @commands);
BEGIN TRY
    BEGIN TRANSACTION;
    WHILE @i<=@max
    BEGIN
        SELECT @statement=statement FROM @commands WHERE id=@i;
        EXEC sys.sp_executesql @statement;
        SET @i+=1;
    END;
    COMMIT TRANSACTION;
    SELECT statement AS applied_by_phase2 FROM @commands ORDER BY id;
END TRY
BEGIN CATCH
    IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;

-- آزمون Reader فقط موفقیت خواندن را برمی‌گرداند و محتوای سطر چاپ نمی‌کند.
DECLARE @probes TABLE (id int IDENTITY(1,1), object_name nvarchar(261), projection nvarchar(max));
INSERT @probes (object_name,projection)
SELECT QUOTENAME(v.schema_name)+N'.'+QUOTENAME(v.view_name), N'1' FROM @views AS v;
INSERT @probes (object_name,projection)
SELECT QUOTENAME(N'dbo')+N'.'+QUOTENAME(w.view_name),
       STUFF((SELECT N','+QUOTENAME(c.column_name) FROM @columns AS c
              WHERE c.view_name=w.view_name ORDER BY c.column_name
              FOR XML PATH(''), TYPE).value('.', 'nvarchar(max)'), 1, 1, N'')
FROM (SELECT DISTINCT view_name FROM @columns) AS w;

DECLARE @probe nvarchar(261), @projection nvarchar(max), @rows int;
DECLARE @results TABLE (object_name nvarchar(261), probe_ok bit, error_number int);
SET @i=1;
SET @max=(SELECT COUNT(*) FROM @probes);
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
    WHILE @i<=@max
    BEGIN
        SELECT @probe=object_name, @projection=projection FROM @probes WHERE id=@i;
        SET @statement=N'SELECT @rows=COUNT(*) FROM (SELECT TOP 1 '+@projection+
            CASE WHEN @projection=N'1' THEN N' AS readable' ELSE N'' END+N' FROM '+@probe+N') AS sample';
        BEGIN TRY
            EXEC sys.sp_executesql @statement, N'@rows int OUTPUT', @rows OUTPUT;
            INSERT @results VALUES (@probe,1,NULL);
        END TRY
        BEGIN CATCH
            INSERT @results VALUES (@probe,0,ERROR_NUMBER());
        END CATCH;
        SET @i+=1;
    END;
END TRY
BEGIN CATCH
    REVERT;
    THROW;
END CATCH;
REVERT;
SELECT object_name,probe_ok,error_number FROM @results;
GO

