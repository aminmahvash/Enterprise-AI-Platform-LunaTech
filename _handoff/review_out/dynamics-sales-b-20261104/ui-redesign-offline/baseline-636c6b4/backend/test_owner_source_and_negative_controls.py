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



    def test_verify_execution_connection_rejects_unapproved_columns(self):
        """B.2: Connection verification strictly allows OpportunityBase.StateCode, rejecting other unapproved columns."""
        from types import SimpleNamespace
        from app.sql.client import verify_execution_connection

        pinned_cols = ['OpportunityId', 'Name', 'CustomerId', 'OwnerId', 'StatusCode', 'CreatedOn', 'EstimatedValue']
        catalog_doc = {
            'tables': {
                'opportunity': {
                    'schema': 'dbo',
                    'physical_name': 'OpportunityBase',
                    'columns': pinned_cols
                }
            },
            'owner_decisions': {'sales_read_v1': True}
        }

        # Scenario 1: Approved columns + StateCode -> PASS
        permissions_approved = [('SELECT', c) for c in pinned_cols] + [('SELECT', 'StateCode')]
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.side_effect = [('LunaGroup_MSCRM', 'lunatech_local_reader', 0), (0,)]
        cursor.fetchall.side_effect = [[('CONNECT SQL',)], [('CONNECT',)], permissions_approved]
        with patch('app.sql_agent.catalog.load_catalog', return_value=catalog_doc):
            verify_execution_connection(conn, SimpleNamespace(sql_agent_timeout=15))

        # Scenario 2: Unapproved column on OpportunityBase (e.g. BudgetAmount) -> PermissionError
        permissions_unapproved = [('SELECT', c) for c in pinned_cols] + [('SELECT', 'BudgetAmount')]
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.side_effect = [('LunaGroup_MSCRM', 'lunatech_local_reader', 0), (0,)]
        cursor.fetchall.side_effect = [[('CONNECT SQL',)], [('CONNECT',)], permissions_unapproved]
        with patch('app.sql_agent.catalog.load_catalog', return_value=catalog_doc):
            with self.assertRaises(PermissionError):
                verify_execution_connection(conn, SimpleNamespace(sql_agent_timeout=15))

    def test_fallback_policy_transient_vs_quota_distinction(self):
        """B.3: Fallback triggers on 503/timeout with max 1 extra attempt; 429/quota fails immediately."""
        from app.providers.base import ModelServiceError, ModelResponse
        from app.sql_agent.owner_provider import OwnerProviderFactory
        from app.core.config import Settings
        from app.services.current_message_intent import GENERAL_SYSTEM_PROMPT

        settings = Settings(_env_file=None)
        profile = {
            'id': 'prof-test',
            'provider': 'gemini',
            'model': 'gemini-3.5-flash-lite',
            'fallback_model': 'gemini-3.5-flash',
            'base_url': 'https://generativelanguage.googleapis.com',
            'api_key': 'test-key',
            'enabled': True
        }

        mock_factory = MagicMock()
        delegate = MagicMock()
        mock_factory.create_from_profile.return_value = delegate
        policy = OwnerProviderFactory(settings, profile, factory=mock_factory, profiles=[profile], catalog_llm=True)

        # 1. 503 GEMINI_UNAVAILABLE triggers fallback to gemini-3.5-flash and succeeds
        fallback_del = MagicMock()
        fallback_del.generate.return_value = ModelResponse('fallback success', provider='gemini', model='gemini-3.5-flash')
        delegate._with_model.return_value = fallback_del
        delegate.generate.side_effect = ModelServiceError('GEMINI_UNAVAILABLE', 'Service unavailable', 503)

        agent = policy.create_general('سلام')
        resp = agent.generate('سلام', system=GENERAL_SYSTEM_PROMPT)
        delegate._with_model.assert_called_with('gemini-3.5-flash')
        self.assertEqual(resp.content, 'fallback success')

        # 2. 429 GEMINI_QUOTA fails immediately without fallback
        delegate._with_model.reset_mock()
        delegate.generate.side_effect = ModelServiceError('GEMINI_QUOTA', 'Quota exceeded', 429)
        agent2 = policy.create_general('سلام')
        with self.assertRaises(ModelServiceError) as ctx:
            agent2.generate('سلام', system=GENERAL_SYSTEM_PROMPT)
        self.assertEqual(ctx.exception.code, 'GEMINI_QUOTA')
        delegate._with_model.assert_not_called()

    def test_bound_activity_email_and_calls_owner_scope_and_distinct_responses(self):
        """B.4: Ticket emails & calls wiring, parent validation in owner scope, distinct responses, sanitization."""
        from app.sql_agent import sales_documents

        service = MagicMock()
        service._request_id = 'test-req-1'
        mock_snapshot = MagicMock()
        mock_snapshot.sources = {
            'incident': {'id_column': 'IncidentId', 'physical_name': 'Incident', 'columns': ['IncidentId', 'TicketNumber', 'Title']},
            'account': {'id_column': 'AccountId', 'physical_name': 'Account', 'columns': ['AccountId', 'Name']},
            'activitypointer': {'id_column': 'ActivityId', 'physical_name': 'ActivityPointerBase', 'columns': ['ActivityId', 'Subject', 'Description', 'CreatedOn', 'ActivityTypeCode']}
        }
        mock_snapshot.entity_codes = {'incident': 112, 'account': 1}
        mock_snapshot.relationships = [
            {'from': 'activitypointer', 'to': 'incident', 'polymorphic': {'to_type_value': 112}},
            {'from': 'activitypointer', 'to': 'account', 'polymorphic': {'to_type_value': 1}}
        ]
        mock_snapshot.owner_decisions = {'bound_activity_read_v1': {'email_type_code': 4202, 'call_type_code': 4210}}
        mock_snapshot.semantic_version = '1.0'
        mock_snapshot.catalog_version = '1.0'
        service._snapshot = mock_snapshot
        service._mapping.side_effect = lambda entity: (entity, f'dbo.[{entity}]', {})

        valid_ref = {
            'entity': 'incident',
            'row_ids': ['11111111-1111-1111-1111-111111111111'],
            'created': 2000000000.0,
            'semantic_version': '1.0',
            'result_id': 'res-1'
        }

        with patch('app.sql_agent.sales_documents.require_pilot_data_access'):
            # 1. Distinct response 1: «دسترسی نداری» when parent ticket not found in owner scope (0 rows)
            with patch('app.sql_agent.sales_documents.read', return_value=([], {'limit_reached': False})):
                p = {'entity': 'incident', 'requested_field': 'emails'}
                res = sales_documents.bound_record_text(p, valid_ref, 0, service)
                self.assertEqual(res['meta']['status'], 'denied')
                self.assertIn('دسترسی نداری', res['answer'])

            # 2. Distinct response 2: «در این تیکت ایمیلی پیدا نشد» when parent exists but 0 emails
            with patch('app.sql_agent.sales_documents.read', return_value=([{'IncidentId': '11111111-1111-1111-1111-111111111111'}], {'limit_reached': False})):
                service._execute.return_value = ([], {'query_executed': True, 'truncated': False})
                p = {'entity': 'incident', 'requested_field': 'emails'}
                res = sales_documents.bound_record_text(p, valid_ref, 0, service)
                self.assertIn('در این تیکت ایمیلی پیدا نشد', res['answer'])

            # 3. Distinct response 3: «پشتیبانی نمی‌شود» when relationship or field is not supported
            with patch('app.sql_agent.sales_documents.read', return_value=([{'IncidentId': '11111111-1111-1111-1111-111111111111'}], {'limit_reached': False})):
                p_unsupp = {'entity': 'incident', 'requested_field': 'unsupported_field'}
                res = sales_documents.bound_record_text(p_unsupp, valid_ref, 0, service)
                self.assertEqual(res['meta']['status'], 'unsupported')
                self.assertIn('پشتیبانی نمی‌شود', res['answer'])

            # 4. Description sanitization (HTML strip and 1500 char truncation) and calls support (4210)
            dirty_html = '<p>Subject text</p><script>alert(1)</script>' + ('A' * 2000)
            with patch('app.sql_agent.sales_documents.read', return_value=([{'IncidentId': '11111111-1111-1111-1111-111111111111'}], {'limit_reached': False})):
                service._execute.return_value = ([
                    {'ActivityId': '22222222-2222-2222-2222-222222222222', 'Subject': 'Call 1', 'Description': dirty_html,
                     'CreatedOn': '2026-11-05', 'ActivityTypeCode': 4210}
                ], {'query_executed': True, 'truncated': False})
                p_calls = {'entity': 'incident', 'requested_field': 'calls'}
                res = sales_documents.bound_record_text(p_calls, valid_ref, 0, service)
                table_row = res['table']['rows'][0]
                self.assertEqual(table_row['IncidentId'], '11111111-1111-1111-1111-111111111111')
                related_row = res['meta']['related_tables'][0]['rows'][0]
                self.assertEqual(related_row['ActivityTypeCode'], 4210)
                self.assertNotIn('<p>', related_row['Description'])
                self.assertNotIn('<script>', related_row['Description'])
                self.assertLessEqual(len(related_row['Description']), 1500)

    def test_maybe_answer_global_sql_denied_in_owner_runtime(self):
        """B.6: In owner runtime (_owner_snapshot_loader present), fallback _maybe_answer_global_sql returns OUTSIDE_LOCAL_OWNER_SCOPE."""
        from app.services.chat_service import ChatService

        service = object.__new__(ChatService)
        service._owner_snapshot_loader = lambda: None

        result = service._maybe_answer_global_sql('هر سؤالی', [], 'req-test-1', request_id='req-test-1')
        self.assertEqual(result.meta['code'], 'OUTSIDE_LOCAL_OWNER_SCOPE')
        self.assertEqual(result.meta['error_category'], 'permission_denied')
        self.assertEqual(result.meta['status'], 'denied')
        self.assertFalse(result.meta['query_executed'])
        self.assertIn('خارج از مسیر خواندنیِ تأییدشدهٔ مالک است', result.answer)


if __name__ == '__main__':
    unittest.main()
