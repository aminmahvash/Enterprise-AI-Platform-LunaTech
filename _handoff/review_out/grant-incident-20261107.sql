-- Generated for Owner execution on 2026-11-07
-- Dynamics 365 publish at 10:17:51 recreated dbo.Incident view and stripped column permissions.
-- Owner must execute this script in SSMS as sysadmin / db_owner.
-- Antigravity / sql-agent NEVER executes this directly (GRANT is strictly forbidden for agent).

USE [LunaGroup_MSCRM];
GO

GRANT SELECT ON [dbo].[Incident](
    [IncidentId],
    [TicketNumber],
    [Title],
    [CreatedOn],
    [ModifiedOn],
    [CustomerId],
    [CustomerIdName],
    [CustomerIdType],
    [OwnerId],
    [OwnerIdName],
    [StateCode],
    [StatusCode],
    [PriorityCode],
    [SubjectIdName],
    [Description]
) TO [lunatech_local_reader];
GO

GRANT VIEW DEFINITION ON [dbo].[Incident] TO [lunatech_local_reader];
GO
