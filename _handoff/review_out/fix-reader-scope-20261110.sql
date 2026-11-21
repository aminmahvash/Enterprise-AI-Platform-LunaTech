-- Run in SSMS as an administrator authorized to review and change this Reader.
-- Default is read-only preview. Set @Apply = 1 only after reviewing the preview.
-- This restores the documented Incident column policy and removes the four
-- reported direct full-view SELECTs if present. It does not change Base grants
-- or Annotation grants. It does not assert that scope caused the runtime error.
USE [LunaGroup_MSCRM];
SET NOCOUNT ON;
SET XACT_ABORT ON;

DECLARE @Apply bit = 0;
DECLARE @Reader int = DATABASE_PRINCIPAL_ID(N'lunatech_local_reader');

IF DB_NAME() <> N'LunaGroup_MSCRM' OR @Reader IS NULL OR ISNULL(IS_MEMBER(N'db_owner'), 0) <> 1
    THROW 51000, 'Expected LunaGroup_MSCRM, the Reader principal, and a db_owner session.', 1;

DECLARE @Scope TABLE (object_name sysname NOT NULL, column_name sysname NOT NULL,
                      PRIMARY KEY (object_name, column_name));
INSERT @Scope (object_name, column_name) VALUES
    (N'dbo.Incident', N'IncidentId'),
    (N'dbo.Incident', N'TicketNumber'),
    (N'dbo.Incident', N'Title'),
    (N'dbo.Incident', N'Description'),
    (N'dbo.Incident', N'CreatedOn'),
    (N'dbo.Incident', N'ModifiedOn'),
    (N'dbo.Incident', N'OwnerId'),
    (N'dbo.Incident', N'OwnerIdName'),
    (N'dbo.Incident', N'CustomerId'),
    (N'dbo.Incident', N'CustomerIdName'),
    (N'dbo.Incident', N'CustomerIdType'),
    (N'dbo.Incident', N'SubjectIdName'),
    (N'dbo.Incident', N'StateCode'),
    (N'dbo.Incident', N'StatusCode'),
    (N'dbo.Incident', N'PriorityCode'),
    (N'dbo.Account', N'AccountId'),
    (N'dbo.Account', N'Name'),
    (N'dbo.Account', N'AccountNumber'),
    (N'dbo.Account', N'Telephone1'),
    (N'dbo.Account', N'EMailAddress1'),
    (N'dbo.Account', N'Address1_City'),
    (N'dbo.Account', N'Address1_Line1'),
    (N'dbo.Account', N'StateCode'),
    (N'dbo.Account', N'OwnerId'),
    (N'dbo.Account', N'OwnerIdName'),
    (N'dbo.Account', N'CreatedOn'),
    (N'dbo.Account', N'ModifiedOn'),
    (N'dbo.Contact', N'ContactId'),
    (N'dbo.Contact', N'FullName'),
    (N'dbo.Contact', N'FirstName'),
    (N'dbo.Contact', N'LastName'),
    (N'dbo.Contact', N'EMailAddress1'),
    (N'dbo.Contact', N'Telephone1'),
    (N'dbo.Contact', N'ParentCustomerId'),
    (N'dbo.Contact', N'StateCode'),
    (N'dbo.Contact', N'OwnerId'),
    (N'dbo.Contact', N'OwnerIdName'),
    (N'dbo.Contact', N'CreatedOn'),
    (N'dbo.Contact', N'ModifiedOn'),
    (N'dbo.StringMapBase', N'StringMapId'),
    (N'dbo.StringMapBase', N'ObjectTypeCode'),
    (N'dbo.StringMapBase', N'AttributeName'),
    (N'dbo.StringMapBase', N'AttributeValue'),
    (N'dbo.StringMapBase', N'Value'),
    (N'dbo.StringMapBase', N'LangId'),
    (N'dbo.SystemUser', N'SystemUserId'),
    (N'dbo.SystemUser', N'FullName'),
    (N'dbo.SystemUser', N'DomainName'),
    (N'dbo.SystemUser', N'InternalEMailAddress'),
    (N'dbo.SystemUser', N'IsDisabled'),
    (N'dbo.SystemUser', N'BusinessUnitId'),
    (N'dbo.SystemUser', N'Title'),
    (N'dbo.SystemUser', N'CreatedOn'),
    (N'dbo.SystemUser', N'ModifiedOn'),
    (N'dbo.AnnotationBase', N'AnnotationId'),
    (N'dbo.AnnotationBase', N'ObjectId'),
    (N'dbo.AnnotationBase', N'ObjectTypeCode'),
    (N'dbo.AnnotationBase', N'Subject'),
    (N'dbo.AnnotationBase', N'NoteText'),
    (N'dbo.AnnotationBase', N'CreatedOn'),
    (N'dbo.AnnotationBase', N'CreatedBy'),
    (N'dbo.AnnotationBase', N'ModifiedOn'),
    (N'dbo.AnnotationBase', N'IsDocument'),
    (N'dbo.OpportunityBase', N'OpportunityId'),
    (N'dbo.OpportunityBase', N'Name'),
    (N'dbo.OpportunityBase', N'CustomerId'),
    (N'dbo.OpportunityBase', N'CustomerIdName'),
    (N'dbo.OpportunityBase', N'StatusCode'),
    (N'dbo.OpportunityBase', N'EstimatedValue'),
    (N'dbo.OpportunityBase', N'CreatedOn'),
    (N'dbo.OpportunityBase', N'ActualCloseDate'),
    (N'dbo.OpportunityBase', N'OwnerId'),
    (N'dbo.LeadBase', N'LeadId'),
    (N'dbo.LeadBase', N'FirstName'),
    (N'dbo.LeadBase', N'LastName'),
    (N'dbo.LeadBase', N'CompanyName'),
    (N'dbo.LeadBase', N'Subject'),
    (N'dbo.LeadBase', N'StatusCode'),
    (N'dbo.LeadBase', N'StateCode'),
    (N'dbo.LeadBase', N'CreatedOn'),
    (N'dbo.LeadBase', N'QualifyingOpportunityId'),
    (N'dbo.LeadBase', N'CustomerId'),
    (N'dbo.LeadBase', N'CustomerIdName'),
    (N'dbo.QuoteBase', N'QuoteId'),
    (N'dbo.QuoteBase', N'Name'),
    (N'dbo.QuoteBase', N'QuoteNumber'),
    (N'dbo.QuoteBase', N'Description'),
    (N'dbo.QuoteBase', N'CreatedOn'),
    (N'dbo.QuoteBase', N'ModifiedOn'),
    (N'dbo.QuoteBase', N'CustomerId'),
    (N'dbo.QuoteBase', N'CustomerIdType'),
    (N'dbo.QuoteBase', N'OwnerId'),
    (N'dbo.QuoteBase', N'OwnerIdType'),
    (N'dbo.QuoteBase', N'StateCode'),
    (N'dbo.QuoteBase', N'StatusCode'),
    (N'dbo.QuoteBase', N'OpportunityId'),
    (N'dbo.QuoteBase', N'TransactionCurrencyId'),
    (N'dbo.QuoteBase', N'TotalAmount'),
    (N'dbo.QuoteBase', N'TotalTax'),
    (N'dbo.QuoteBase', N'TotalDiscountAmount'),
    (N'dbo.QuoteBase', N'DiscountAmount'),
    (N'dbo.QuoteBase', N'DiscountPercentage'),
    (N'dbo.QuoteBase', N'FreightAmount'),
    (N'dbo.SalesOrderBase', N'SalesOrderId'),
    (N'dbo.SalesOrderBase', N'Name'),
    (N'dbo.SalesOrderBase', N'OrderNumber'),
    (N'dbo.SalesOrderBase', N'Description'),
    (N'dbo.SalesOrderBase', N'CreatedOn'),
    (N'dbo.SalesOrderBase', N'ModifiedOn'),
    (N'dbo.SalesOrderBase', N'CustomerId'),
    (N'dbo.SalesOrderBase', N'CustomerIdType'),
    (N'dbo.SalesOrderBase', N'OwnerId'),
    (N'dbo.SalesOrderBase', N'OwnerIdType'),
    (N'dbo.SalesOrderBase', N'StateCode'),
    (N'dbo.SalesOrderBase', N'StatusCode'),
    (N'dbo.SalesOrderBase', N'OpportunityId'),
    (N'dbo.SalesOrderBase', N'QuoteId'),
    (N'dbo.SalesOrderBase', N'TransactionCurrencyId'),
    (N'dbo.SalesOrderBase', N'TotalAmount'),
    (N'dbo.SalesOrderBase', N'TotalTax'),
    (N'dbo.SalesOrderBase', N'TotalDiscountAmount'),
    (N'dbo.SalesOrderBase', N'DiscountAmount'),
    (N'dbo.SalesOrderBase', N'DiscountPercentage'),
    (N'dbo.SalesOrderBase', N'FreightAmount'),
    (N'dbo.InvoiceBase', N'InvoiceId'),
    (N'dbo.InvoiceBase', N'Name'),
    (N'dbo.InvoiceBase', N'InvoiceNumber'),
    (N'dbo.InvoiceBase', N'Description'),
    (N'dbo.InvoiceBase', N'CreatedOn'),
    (N'dbo.InvoiceBase', N'ModifiedOn'),
    (N'dbo.InvoiceBase', N'CustomerId'),
    (N'dbo.InvoiceBase', N'CustomerIdType'),
    (N'dbo.InvoiceBase', N'OwnerId'),
    (N'dbo.InvoiceBase', N'OwnerIdType'),
    (N'dbo.InvoiceBase', N'StateCode'),
    (N'dbo.InvoiceBase', N'StatusCode'),
    (N'dbo.InvoiceBase', N'OpportunityId'),
    (N'dbo.InvoiceBase', N'SalesOrderId'),
    (N'dbo.InvoiceBase', N'TransactionCurrencyId'),
    (N'dbo.InvoiceBase', N'TotalAmount'),
    (N'dbo.InvoiceBase', N'TotalTax'),
    (N'dbo.InvoiceBase', N'TotalDiscountAmount'),
    (N'dbo.InvoiceBase', N'DiscountAmount'),
    (N'dbo.InvoiceBase', N'DiscountPercentage'),
    (N'dbo.InvoiceBase', N'FreightAmount'),
    (N'dbo.ProductBase', N'ProductId'),
    (N'dbo.ProductBase', N'Name'),
    (N'dbo.ProductBase', N'ProductNumber'),
    (N'dbo.ProductBase', N'Description'),
    (N'dbo.TransactionCurrencyBase', N'TransactionCurrencyId'),
    (N'dbo.TransactionCurrencyBase', N'CurrencyName'),
    (N'dbo.TransactionCurrencyBase', N'ISOCurrencyCode'),
    (N'dbo.TransactionCurrencyBase', N'CurrencySymbol'),
    (N'dbo.TransactionCurrencyBase', N'CurrencyPrecision'),
    (N'dbo.QuoteDetailBase', N'QuoteDetailId'),
    (N'dbo.QuoteDetailBase', N'QuoteId'),
    (N'dbo.QuoteDetailBase', N'ProductId'),
    (N'dbo.QuoteDetailBase', N'ProductDescription'),
    (N'dbo.QuoteDetailBase', N'Quantity'),
    (N'dbo.QuoteDetailBase', N'PricePerUnit'),
    (N'dbo.QuoteDetailBase', N'BaseAmount'),
    (N'dbo.QuoteDetailBase', N'ExtendedAmount'),
    (N'dbo.QuoteDetailBase', N'Tax'),
    (N'dbo.QuoteDetailBase', N'ManualDiscountAmount'),
    (N'dbo.QuoteDetailBase', N'VolumeDiscountAmount'),
    (N'dbo.QuoteDetailBase', N'TransactionCurrencyId'),
    (N'dbo.QuoteDetailBase', N'UoMId'),
    (N'dbo.QuoteDetailBase', N'LineItemNumber'),
    (N'dbo.QuoteDetailBase', N'CreatedOn'),
    (N'dbo.SalesOrderDetailBase', N'SalesOrderDetailId'),
    (N'dbo.SalesOrderDetailBase', N'SalesOrderId'),
    (N'dbo.SalesOrderDetailBase', N'ProductId'),
    (N'dbo.SalesOrderDetailBase', N'ProductDescription'),
    (N'dbo.SalesOrderDetailBase', N'Quantity'),
    (N'dbo.SalesOrderDetailBase', N'PricePerUnit'),
    (N'dbo.SalesOrderDetailBase', N'BaseAmount'),
    (N'dbo.SalesOrderDetailBase', N'ExtendedAmount'),
    (N'dbo.SalesOrderDetailBase', N'Tax'),
    (N'dbo.SalesOrderDetailBase', N'ManualDiscountAmount'),
    (N'dbo.SalesOrderDetailBase', N'VolumeDiscountAmount'),
    (N'dbo.SalesOrderDetailBase', N'TransactionCurrencyId'),
    (N'dbo.SalesOrderDetailBase', N'UoMId'),
    (N'dbo.SalesOrderDetailBase', N'LineItemNumber'),
    (N'dbo.SalesOrderDetailBase', N'CreatedOn'),
    (N'dbo.InvoiceDetailBase', N'InvoiceDetailId'),
    (N'dbo.InvoiceDetailBase', N'InvoiceId'),
    (N'dbo.InvoiceDetailBase', N'ProductId'),
    (N'dbo.InvoiceDetailBase', N'ProductDescription'),
    (N'dbo.InvoiceDetailBase', N'Quantity'),
    (N'dbo.InvoiceDetailBase', N'PricePerUnit'),
    (N'dbo.InvoiceDetailBase', N'BaseAmount'),
    (N'dbo.InvoiceDetailBase', N'ExtendedAmount'),
    (N'dbo.InvoiceDetailBase', N'Tax'),
    (N'dbo.InvoiceDetailBase', N'ManualDiscountAmount'),
    (N'dbo.InvoiceDetailBase', N'VolumeDiscountAmount'),
    (N'dbo.InvoiceDetailBase', N'TransactionCurrencyId'),
    (N'dbo.InvoiceDetailBase', N'UoMId'),
    (N'dbo.InvoiceDetailBase', N'LineItemNumber'),
    (N'dbo.InvoiceDetailBase', N'CreatedOn'),
    (N'dbo.OpportunityProductBase', N'OpportunityProductId'),
    (N'dbo.OpportunityProductBase', N'CreatedOn'),
    (N'dbo.OpportunityProductBase', N'BaseAmount'),
    (N'dbo.OpportunityProductBase', N'TransactionCurrencyId'),
    (N'dbo.OpportunityProductBase', N'ExtendedAmount'),
    (N'dbo.OpportunityProductBase', N'IsProductOverridden'),
    (N'dbo.OpportunityProductBase', N'LineItemNumber'),
    (N'dbo.OpportunityProductBase', N'ManualDiscountAmount'),
    (N'dbo.OpportunityProductBase', N'OpportunityId'),
    (N'dbo.OpportunityProductBase', N'PricePerUnit'),
    (N'dbo.OpportunityProductBase', N'ProductDescription'),
    (N'dbo.OpportunityProductBase', N'ProductId'),
    (N'dbo.OpportunityProductBase', N'Quantity'),
    (N'dbo.OpportunityProductBase', N'Tax'),
    (N'dbo.OpportunityProductBase', N'UoMId'),
    (N'dbo.ActivityPointerBase', N'ActivityId'),
    (N'dbo.ActivityPointerBase', N'RegardingObjectId'),
    (N'dbo.ActivityPointerBase', N'RegardingObjectTypeCode'),
    (N'dbo.ActivityPointerBase', N'Subject'),
    (N'dbo.ActivityPointerBase', N'Description'),
    (N'dbo.ActivityPointerBase', N'ActivityTypeCode'),
    (N'dbo.ActivityPointerBase', N'CreatedOn'),
    (N'dbo.ActivityPointerBase', N'OwnerId'),
    (N'dbo.ActivityPointerBase', N'ModifiedOn');

DECLARE @Views TABLE (object_name sysname NOT NULL PRIMARY KEY);
INSERT @Views VALUES (N'dbo.Incident'), (N'dbo.Opportunity'), (N'dbo.Invoice'), (N'dbo.Lead');

SELECT v.object_name, p.state_desc, p.permission_name,
       CASE WHEN p.state = 'G' THEN N'REVOKE in apply mode'
            WHEN p.state = 'W' THEN N'REVIEW: grant option'
            WHEN p.state = 'D' THEN N'REVIEW: deny'
            ELSE N'No direct full SELECT grant' END AS planned_action
FROM @Views AS v
LEFT JOIN sys.database_permissions AS p
  ON p.class = 1 AND p.major_id = OBJECT_ID(v.object_name, N'V')
 AND p.grantee_principal_id = @Reader AND p.minor_id = 0 AND p.permission_name = N'SELECT'
ORDER BY v.object_name;

IF @Apply = 1
BEGIN TRY
    BEGIN TRANSACTION;

    IF EXISTS (SELECT 1 FROM @Views WHERE OBJECT_ID(object_name, N'V') IS NULL)
        THROW 51001, 'An expected CRM view is missing or not visible.', 1;

    IF EXISTS (
        SELECT 1
        FROM @Scope AS e
        WHERE e.object_name = N'dbo.Incident'
          AND NOT EXISTS (SELECT 1 FROM sys.columns AS c
                          WHERE c.object_id = OBJECT_ID(e.object_name, N'V')
                            AND c.name = e.column_name)
    )
        THROW 51002, 'An expected Incident column is missing.', 1;

    IF EXISTS (
        SELECT 1
        FROM sys.database_permissions AS p
        JOIN @Views AS v ON OBJECT_ID(v.object_name, N'V') = p.major_id
        WHERE p.class = 1 AND p.grantee_principal_id = @Reader
          AND p.permission_name = N'SELECT' AND p.state IN ('D', 'W')
    )
        THROW 51003, 'Review existing SELECT denies or grant options before applying.', 1;

    IF EXISTS (SELECT 1 FROM sys.database_permissions
               WHERE class = 1 AND major_id = OBJECT_ID(N'dbo.Incident', N'V')
                 AND grantee_principal_id = @Reader AND minor_id = 0
                 AND permission_name = N'SELECT' AND state = 'G')
        REVOKE SELECT ON OBJECT::[dbo].[Incident] FROM [lunatech_local_reader];

    IF EXISTS (SELECT 1 FROM sys.database_permissions
               WHERE class = 1 AND major_id = OBJECT_ID(N'dbo.Opportunity', N'V')
                 AND grantee_principal_id = @Reader AND minor_id = 0
                 AND permission_name = N'SELECT' AND state = 'G')
        REVOKE SELECT ON OBJECT::[dbo].[Opportunity] FROM [lunatech_local_reader];

    IF EXISTS (SELECT 1 FROM sys.database_permissions
               WHERE class = 1 AND major_id = OBJECT_ID(N'dbo.Invoice', N'V')
                 AND grantee_principal_id = @Reader AND minor_id = 0
                 AND permission_name = N'SELECT' AND state = 'G')
        REVOKE SELECT ON OBJECT::[dbo].[Invoice] FROM [lunatech_local_reader];

    IF EXISTS (SELECT 1 FROM sys.database_permissions
               WHERE class = 1 AND major_id = OBJECT_ID(N'dbo.Lead', N'V')
                 AND grantee_principal_id = @Reader AND minor_id = 0
                 AND permission_name = N'SELECT' AND state = 'G')
        REVOKE SELECT ON OBJECT::[dbo].[Lead] FROM [lunatech_local_reader];

    IF EXISTS (
        SELECT 1 FROM sys.database_permissions AS p
        WHERE p.class = 1 AND p.major_id = OBJECT_ID(N'dbo.Incident', N'V')
          AND p.minor_id > 0 AND p.grantee_principal_id = @Reader
          AND p.permission_name = N'SELECT' AND p.state IN ('G', 'W')
          AND NOT EXISTS (SELECT 1 FROM @Scope AS e WHERE e.object_name = N'dbo.Incident'
                          AND e.column_name = COL_NAME(p.major_id, p.minor_id))
    )
        THROW 51004, 'Review direct Incident column grants outside the documented scope.', 1;

    GRANT SELECT ON OBJECT::[dbo].[Incident]
        ([IncidentId], [TicketNumber], [Title], [Description], [CreatedOn], [ModifiedOn], [OwnerId], [OwnerIdName], [CustomerId], [CustomerIdName], [CustomerIdType], [SubjectIdName], [StateCode], [StatusCode], [PriorityCode])
        TO [lunatech_local_reader];

    IF EXISTS (
        SELECT 1 FROM sys.database_permissions AS p
        JOIN @Views AS v ON OBJECT_ID(v.object_name, N'V') = p.major_id
        WHERE p.class = 1 AND p.minor_id = 0 AND p.grantee_principal_id = @Reader
          AND p.permission_name = N'SELECT' AND p.state IN ('G', 'W')
    ) OR EXISTS (
        SELECT 1 FROM @Scope AS e
        WHERE e.object_name = N'dbo.Incident'
          AND NOT EXISTS (
              SELECT 1 FROM sys.columns AS c
              JOIN sys.database_permissions AS p
                ON p.class = 1 AND p.major_id = c.object_id AND p.minor_id = c.column_id
              WHERE c.object_id = OBJECT_ID(e.object_name, N'V') AND c.name = e.column_name
                AND p.grantee_principal_id = @Reader AND p.permission_name = N'SELECT'
                AND p.state = 'G'
          )
    )
        THROW 51005, 'Direct grants did not reach the intended view scope; rolled back.', 1;

    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;

-- Final comparison of explicit Reader rows to the pinned application catalog.
-- Absence of a direct row is not proof that an effective permission is absent.
-- Annotation is inspected through metadata only and is never changed.
SELECT e.object_name, e.column_name,
       col.state_desc AS direct_column_state, obj.state_desc AS direct_object_state,
       CASE WHEN c.column_id IS NULL THEN N'OBJECT_OR_COLUMN_NOT_FOUND'
            WHEN col.state = 'D' THEN N'DIRECT_COLUMN_DENY'
            WHEN col.state IN ('G', 'W') THEN N'DIRECT_COLUMN_GRANT'
            WHEN obj.state = 'D' THEN N'DIRECT_OBJECT_DENY'
            WHEN obj.state IN ('G', 'W')
                 AND e.object_name IN (N'dbo.Incident', N'dbo.ActivityPointerBase',
                    N'dbo.QuoteBase', N'dbo.QuoteDetailBase', N'dbo.SalesOrderBase',
                    N'dbo.SalesOrderDetailBase', N'dbo.InvoiceBase', N'dbo.InvoiceDetailBase',
                    N'dbo.ProductBase', N'dbo.TransactionCurrencyBase', N'dbo.OpportunityProductBase')
                THEN N'DIRECT_OBJECT_GRANT_ALLOWED_BY_GUARD'
            WHEN obj.state IN ('G', 'W') THEN N'REVIEW_DIRECT_OBJECT_GRANT'
            ELSE N'NO_DIRECT_GRANT_CHECK_EFFECTIVE' END AS comparison
FROM @Scope AS e
LEFT JOIN sys.columns AS c ON c.object_id = OBJECT_ID(e.object_name) AND c.name = e.column_name
LEFT JOIN sys.database_permissions AS col
  ON col.class = 1 AND col.major_id = c.object_id AND col.minor_id = c.column_id
 AND col.grantee_principal_id = @Reader AND col.permission_name = N'SELECT'
LEFT JOIN sys.database_permissions AS obj
  ON obj.class = 1 AND obj.major_id = OBJECT_ID(e.object_name) AND obj.minor_id = 0
 AND obj.grantee_principal_id = @Reader AND obj.permission_name = N'SELECT'
ORDER BY e.object_name, e.column_name;

-- All explicit SELECT grants outside the catalog, plus scope exceptions.
SELECT QUOTENAME(OBJECT_SCHEMA_NAME(p.major_id)) + N'.' +
       QUOTENAME(OBJECT_NAME(p.major_id)) AS object_name,
       COL_NAME(p.major_id, p.minor_id) AS column_name, p.state_desc,
       CASE WHEN scope_object.is_in_scope = 0 THEN N'OUTSIDE_CATALOG_OBJECT'
            WHEN p.minor_id = 0 THEN N'FULL_INCIDENT_ALLOWED_BY_GUARD'
            WHEN p.major_id = OBJECT_ID(N'dbo.OpportunityBase')
                 AND COL_NAME(p.major_id, p.minor_id) = N'StateCode'
                THEN N'EXTRA_COLUMN_ALLOWED_BY_GUARD'
            ELSE N'OUTSIDE_CATALOG_COLUMNS_REVIEW' END AS comparison
FROM sys.database_permissions AS p
CROSS APPLY (SELECT CASE WHEN EXISTS
    (SELECT 1 FROM @Scope AS e WHERE OBJECT_ID(e.object_name) = p.major_id)
    THEN 1 ELSE 0 END AS is_in_scope) AS scope_object
WHERE p.class = 1 AND p.grantee_principal_id = @Reader
  AND p.permission_name = N'SELECT' AND p.state IN ('G', 'W')
  AND (
    scope_object.is_in_scope = 0
    OR (p.minor_id = 0 AND p.major_id = OBJECT_ID(N'dbo.Incident'))
    OR (p.minor_id > 0 AND NOT EXISTS (
        SELECT 1 FROM @Scope AS e WHERE OBJECT_ID(e.object_name) = p.major_id
          AND e.column_name = COL_NAME(p.major_id, p.minor_id)))
  )
ORDER BY object_name, column_name;
