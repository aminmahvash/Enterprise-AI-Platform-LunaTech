-- REVIEW ONLY. Execution needs separate environment/account/query approval.
-- Reads system metadata only, never CRM rows. Names are candidates, not proof
-- that objects exist. Catalog physical names are retained; no Base/Filtered
-- substitution is performed. Visibility depends on the authorized SQL account.
-- Missing rows do not prove absence. Output proves neither record/field access,
-- CRM relationships, nor OptionSet semantics. No discovery result edits catalog.
-- Cap: 1000 column rows. total_visible_columns counts this visible selection;
-- metadata_truncated=1 means the returned metadata is incomplete. With zero
-- returned rows neither complete visibility nor successful discovery is proved.
WITH visible_columns AS (
    SELECT s.name AS schema_name, o.name AS object_name,
           o.type_desc AS object_kind, c.column_id, c.name AS column_name,
           t.name AS data_type, c.max_length, c.precision, c.scale, c.is_nullable,
           CASE WHEN o.name LIKE N'Filtered%' THEN N'Filtered candidate'
                WHEN o.name LIKE N'%Base' THEN N'Base candidate'
                ELSE N'catalog physical name' END AS name_family
    FROM sys.objects AS o
    JOIN sys.schemas AS s ON s.schema_id = o.schema_id
    JOIN sys.columns AS c ON c.object_id = o.object_id
    JOIN sys.types AS t ON t.user_type_id = c.user_type_id
    WHERE o.type IN ('U', 'V') AND o.name IN (
        N'Incident', N'Account', N'Contact', N'SystemUser', N'StringMapBase',
        N'AnnotationBase', N'ActivityPointerBase', N'OpportunityBase', N'LeadBase',
        N'IncidentBase', N'AccountBase', N'ContactBase', N'SystemUserBase',
        N'FilteredIncident', N'FilteredAccount', N'FilteredContact',
        N'FilteredSystemUser', N'FilteredAnnotation', N'FilteredActivityPointer',
        N'FilteredOpportunity', N'FilteredLead')
)
SELECT TOP (1000) schema_name, object_name, object_kind, name_family,
       column_id, column_name, data_type, max_length, precision, scale, is_nullable,
       COUNT_BIG(*) OVER () AS total_visible_columns,
       CASE WHEN COUNT_BIG(*) OVER () > 1000 THEN 1 ELSE 0 END AS metadata_truncated
FROM visible_columns
ORDER BY schema_name, object_name, column_id;
