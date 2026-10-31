-- Authorized metadata-only pagination for LunaGroup_MSCRM.
-- Uses the same object names and U/V filter as metadata_discovery.sql.
-- Parameter: zero-based row offset (0, 1000, 2000, 3000, 4000 only).
-- The caller must verify DB_NAME() on the same connection before execution,
-- enforce connection/query timeouts of 10/30 seconds, and never retry.
-- Each page returns at most 1000 rows; the caller stops after five pages.
-- total_visible_columns counts this account's visible selected metadata.
-- metadata_truncated=1 means the selected metadata exceeds the 5000-row cap.
-- Equal totals across pages do not prove a shared metadata snapshot.
-- Missing rows do not prove absence; visibility can be restricted by account.
-- No CRM records are read. This does not verify record permissions, relations,
-- OptionSet/discriminator values, timezone semantics, or financial accuracy.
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
SELECT schema_name, object_name, object_kind, name_family,
       column_id, column_name, data_type, max_length, precision, scale, is_nullable,
       COUNT_BIG(*) OVER () AS total_visible_columns,
       CASE WHEN COUNT_BIG(*) OVER () > 5000 THEN 1 ELSE 0 END AS metadata_truncated
FROM visible_columns
ORDER BY schema_name, object_name, column_id
OFFSET ? ROWS FETCH NEXT 1000 ROWS ONLY;
