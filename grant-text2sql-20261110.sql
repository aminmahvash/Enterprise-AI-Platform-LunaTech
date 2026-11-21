/*
Owner review draft for LunaGroup_MSCRM. No statements execute as delivered.
Before selecting statements, verify the exact objects, the effective permissions,
and the pending owner scope. Apply only the missing approved column grants in the
same maintenance window as scope review and activation.

OpportunityBase.StateCode, Contact.ParentCustomerId and the three currency columns
must not be re-granted or revoked if already effective. The owner report lists
StateCode as already granted. Record each newly applied grant for rollback.
Account.Description is deliberately absent. It needs a separately approved masked
projection. A column GRANT on the raw field cannot enforce masking.
*/

-- Proposed GRANT statements. Select only newly required columns.
-- GRANT SELECT ON OBJECT::[dbo].[OpportunityBase] ([StateCode]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[OpportunityBase] ([TransactionCurrencyId]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([TransactionCurrencyId]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([ISOCurrencyCode]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([CurrencyName]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Contact] ([ParentCustomerId]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Contact] ([ParentCustomerIdType]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([Telephone2]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([Telephone3]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([Fax]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([IndustryCode]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([WebSiteURL]) TO [lunatech_local_reader];
-- GRANT SELECT ON OBJECT::[dbo].[Account] ([CustomerTypeCode]) TO [lunatech_local_reader];

-- Rollback only the exact grants newly applied from the above block.
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([CustomerTypeCode]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([WebSiteURL]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([IndustryCode]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([Fax]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([Telephone3]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Account] ([Telephone2]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Contact] ([ParentCustomerIdType]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[Contact] ([ParentCustomerId]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([CurrencyName]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([ISOCurrencyCode]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[TransactionCurrencyBase] ([TransactionCurrencyId]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[OpportunityBase] ([TransactionCurrencyId]) FROM [lunatech_local_reader];
-- REVOKE SELECT ON OBJECT::[dbo].[OpportunityBase] ([StateCode]) FROM [lunatech_local_reader];
