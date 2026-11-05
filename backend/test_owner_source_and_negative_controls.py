"""Step 3 negative controls and source verification test suite.

Verifies:
1. Out-of-scope entities/tables are rejected immediately without execution.
2. Unlisted views (including Filtered% views and sys views) are rejected even if reader has access.
3. Combining view and base or unauthorized joins to bypass policy is strictly blocked.
4. Reading dependent records (line items, activities) without valid parent access is blocked.
5. Text columns (like CustomerIdName) are display-only; authoritative lookups require genuine IDs.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]

from app.sql_agent import catalog
from app.sql_agent.validator import SqlValidationError, validate_and_bound
from app.sql_agent import sales_documents
from app.sql_agent.catalog import SqlAccessDenied, CatalogConfigError


class OwnerSourceAndNegativeControls(unittest.TestCase):
    def setUp(self):
        with patch.object(catalog, '_CONFIG_PATH', ROOT / 'nonexistent-test-selection.json'):
            self.pilot_snapshot = catalog.get_active_sources()
        self.snapshot = catalog.ActiveSourcesSnapshot(
            self.pilot_snapshot.sources,
            tuple(dict(r, pilot_enabled=True) for r in catalog.relationships())
        )

    def validate(self, sql):
        return validate_and_bound(sql, snapshot=self.snapshot)

    def test_out_of_scope_entity_rejected_by_validator(self):
        """1. Entities and tables outside the whitelist must be rejected immediately."""
        disallowed_tables = [
            'Competitor',
            'CompetitorBase',
            'Organization',
            'OrganizationBase',
            'SystemSetting',
            'Contract',
            'ContractBase',
            'Entitlement',
            'EntitlementBase',
            'User',
            'RoleBase',
            'PluginAssemblyBase',
        ]
        for tbl in disallowed_tables:
            with self.subTest(table=tbl):
                with self.assertRaises(SqlValidationError):
                    self.validate(f"SELECT * FROM {tbl}")
                with self.assertRaises(SqlValidationError):
                    self.validate(f"SELECT TOP 1 * FROM dbo.{tbl}")

    def test_unlisted_views_rejected_by_validator(self):
        """2. Views not in whitelist (including Filtered% and sys objects) are denied."""
        unlisted_views = [
            'FilteredIncident',
            'FilteredAccount',
            'FilteredContact',
            'FilteredOpportunity',
            'Quote',  # Only QuoteBase exists, view dbo.Quote does not exist and is unlisted
            'Invoice', # Only InvoiceBase exists, view dbo.Invoice is unlisted
            'SalesOrder',
            'sys.tables',
            'sys.objects',
            'sys.columns',
            'INFORMATION_SCHEMA.TABLES',
            'INFORMATION_SCHEMA.COLUMNS',
        ]
        for view_name in unlisted_views:
            with self.subTest(view=view_name):
                with self.assertRaises(SqlValidationError):
                    self.validate(f"SELECT TOP 1 * FROM {view_name}")

    def test_prevent_combining_view_and_base_policy_bypass(self):
        """3. Joining view with unauthorized base or unapproved relationship is forbidden."""
        unauthorized_joins = [
            "SELECT i.TicketNumber FROM Incident i JOIN IncidentBase ib ON i.IncidentId=ib.IncidentId",
            "SELECT i.TicketNumber FROM Incident i JOIN AccountBase ab ON i.CustomerId=ab.AccountId",
            "SELECT i.TicketNumber FROM Incident i CROSS JOIN OpportunityBase o",
            "SELECT q.TotalAmount FROM QuoteBase q JOIN Incident i ON q.CustomerId=i.CustomerId",
        ]
        for sql in unauthorized_joins:
            with self.subTest(sql=sql):
                with self.assertRaises(SqlValidationError):
                    self.validate(sql)

    def test_dependent_record_requires_valid_parent_access(self):
        """4. Reading dependent child records without parent polymorphic relationship fails."""
        invalid_dependent_queries = [
            "SELECT a.NoteText FROM AnnotationBase a",
            "SELECT a.NoteText FROM Incident i JOIN AnnotationBase a ON a.ObjectId=i.IncidentId",  # Missing ObjectTypeCode
            "SELECT p.Subject FROM ActivityPointerBase p",  # Standalone without parent link
            "SELECT p.Subject FROM Incident i JOIN ActivityPointerBase p ON p.RegardingObjectId=i.IncidentId",  # Missing type code
        ]
        for sql in invalid_dependent_queries:
            with self.subTest(sql=sql):
                with self.assertRaises(SqlValidationError):
                    self.validate(sql)

    def test_display_name_columns_are_display_only_not_authoritative(self):
        """5. Display-only names cannot be substituted for genuine primary/foreign IDs."""
        opp_source = self.snapshot.sources.get('opportunity')
        if opp_source:
            meanings = opp_source.get('semantic', {}).get('column_meanings', {})
            customer_name_meaning = meanings.get('CustomerIdName', '')
            self.assertIn('نمایشی', customer_name_meaning)
            self.assertIn('یکتا نیست', customer_name_meaning)

        # Non-UUID string or fake text is rejected by canonical GUID normalization
        fake_id = "fake-non-uuid-string"
        ref = dict(entity='opportunity', row_ids=[fake_id], created=1000000000.0, semantic_version='1.0', result_id='test')
        with patch('app.sql_agent.sales_documents.require_pilot_data_access'):
            with self.assertRaises(CatalogConfigError):
                sales_documents.reference_id(ref, 0, self.snapshot)


if __name__ == '__main__':
    unittest.main()
