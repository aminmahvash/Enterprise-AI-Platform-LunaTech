"""Offline test suite for mission fix-g.

Strictly offline:
- Uses OfflineHarnessScope to block socket, pyodbc, httpx.
- Replaces SQL execution and LLM providers with mocks.
- Covers all fixtures from Step 3 of mission fix-g.
"""

import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Ensure backend is on sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from test_offline_guard import OfflineHarnessScope
from app.sql_agent.catalog import (
    get_active_sources,
    with_approved_contracts,
    PersonalSqlGrant,
    CatalogConfigError,
    SqlAccessDenied,
)
from app.sql_agent.incident_natural import result_reference, read_ordinal
from app.services.chat_service import SessionStore
from app.services.conversation_flow import plan_turn, TurnPlan
from app.sql_agent.local_role_read import (
    incident_role,
    answer_incident_role,
    find_owner_candidates,
    find_customer_candidates,
    execute_owner_query,
    execute_customer_query,
)


def _make_authorized_snapshot():
    raw = get_active_sources()
    sources_list = []
    for s in raw.sources.values():
        key = str(s.get('schema', '')) + '.' + str(s['physical_name'])
        sources_list.append((key, tuple(s['columns'])))

    grant = PersonalSqlGrant(
        'LunaGroup_MSCRM',
        raw.catalog_version,
        tuple(sources_list),
        datetime.now(timezone.utc) + timedelta(hours=2),
        approved_contracts=('incident_customer_account',)
    )
    snap = replace(raw, access_grant=grant)
    return with_approved_contracts(snap)


def _mock_res(rows):
    return SimpleNamespace(ok=True, rows=rows, truncated=False)


class TestFixGOrdinalReferences(unittest.TestCase):
    """Ordinal reference tests (Step 1 & Step 3)."""

    def setUp(self):
        self.guard = OfflineHarnessScope()
        self.guard.install()
        self.snapshot = _make_authorized_snapshot()
        self.settings = SimpleNamespace(sql_agent_max_rows=10, sql_agent_max_sql_length=4000)

    def tearDown(self):
        self.guard.restore()

    def test_fixture_9_items_then_oldest_preserves_list_references(self):
        """Fixture: فهرست ۹تایی ← قدیمی‌ترین ← اولی = ردیف ۱ ← دومی = ردیف ۲"""
        sessions = SessionStore()
        sid = 'test-session-ordinal-1'
        sessions.begin_turn(sid)

        # Turn 1: 9-item list
        row_ids_9 = [f'10000000-0000-0000-0000-{i:012d}' for i in range(1, 10)]
        table_9 = {
            'columns': ['IncidentId', 'TicketNumber', 'Title'],
            'rows': [{'IncidentId': rid, 'TicketNumber': f'CAS-{i}', 'Title': f'Ticket {i}'} for i, rid in enumerate(row_ids_9, 1)]
        }
        res_list = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table=table_9,
            session_id=sid,
            provider='system',
            model='catalog'
        )
        plan1 = TurnPlan('تیکت‌های باز', 'DATA', 1)
        ref1 = result_reference(res_list, self.snapshot, 1, session_id=sid)
        res_list._row_reference = ref1
        sessions.commit_owner_turn(res_list, plan1, 1, 'system', '')

        ctx1 = sessions.get_conversation_context(sid)['dialogue_v1']
        self.assertIsNotNone(ctx1.get('row_reference'))
        self.assertEqual(len(ctx1['row_reference']['row_ids']), 9)

        # Turn 2: "قدیمی‌ترین" (single record query)
        sessions.begin_turn(sid)
        table_oldest = {
            'columns': ['IncidentId', 'TicketNumber', 'Title'],
            'rows': [{'IncidentId': row_ids_9[-1], 'TicketNumber': 'CAS-9', 'Title': 'Oldest Ticket'}]
        }
        res_oldest = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'single_record'},
            table=table_oldest,
            session_id=sid,
            provider='system',
            model='catalog'
        )
        plan2 = TurnPlan('قدیمی‌ترین تیکت باز', 'DATA', 2)
        ref2 = result_reference(res_oldest, self.snapshot, 2, session_id=sid)
        self.assertIsNone(ref2)  # single_record produces no replacement list reference
        res_oldest._row_reference = None
        sessions.commit_owner_turn(res_oldest, plan2, 2, 'system', '')

        # CRITICAL VERIFICATION: row_reference MUST STILL BE THE 9-ITEM LIST!
        ctx2 = sessions.get_conversation_context(sid)['dialogue_v1']
        self.assertEqual(len(ctx2['row_reference']['row_ids']), 9)
        self.assertEqual(ctx2['row_reference']['row_ids'], row_ids_9)

        # Turn 3: "اولی" -> Must resolve to row 1 of 9-item list (CAS-1)
        plan3 = plan_turn('اولی', sessions.get_conversation_context(sid), (), sid, 3)
        self.assertEqual(plan3.route, 'ROW_DETAIL')
        self.assertEqual(plan3.row_index, 0)
        self.assertEqual(plan3.row_reference['row_ids'][0], row_ids_9[0])

        # Turn 4: "دومی" -> Must resolve to row 2 of 9-item list (CAS-2)
        plan4 = plan_turn('دومی', sessions.get_conversation_context(sid), (), sid, 4)
        self.assertEqual(plan4.route, 'ROW_DETAIL')
        self.assertEqual(plan4.row_index, 1)
        self.assertEqual(plan4.row_reference['row_ids'][1], row_ids_9[1])

    def test_fixture_new_1_item_list_correctly_replaces_previous_list(self):
        """Fixture: فهرست جدید تک‌ردیفی، جایگزین صحیح فهرست قبلی می‌شود"""
        sessions = SessionStore()
        sid = 'test-session-ordinal-2'
        sessions.begin_turn(sid)

        # Turn 1: 9-item list
        row_ids_9 = [f'10000000-0000-0000-0000-{i:012d}' for i in range(1, 10)]
        table_9 = {
            'columns': ['IncidentId', 'TicketNumber'],
            'rows': [{'IncidentId': rid, 'TicketNumber': f'CAS-{i}'} for i, rid in enumerate(row_ids_9, 1)]
        }
        res1 = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table=table_9, session_id=sid, provider='system', model='catalog'
        )
        ref1 = result_reference(res1, self.snapshot, 1, session_id=sid)
        res1._row_reference = ref1
        sessions.commit_owner_turn(res1, TurnPlan('تیکت‌ها', 'DATA', 1), 1, 'system', '')

        # Turn 2: Independent new list that returns 1 row (answer_type='list')
        sessions.begin_turn(sid)
        new_row_id = '20000000-0000-0000-0000-000000000099'
        table_1 = {
            'columns': ['IncidentId', 'TicketNumber'],
            'rows': [{'IncidentId': new_row_id, 'TicketNumber': 'CAS-99'}]
        }
        res2 = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table=table_1, session_id=sid, provider='system', model='catalog'
        )
        ref2 = result_reference(res2, self.snapshot, 2, session_id=sid)
        self.assertIsNotNone(ref2)
        res2._row_reference = ref2
        sessions.commit_owner_turn(res2, TurnPlan('فهرست تیکت خاص', 'DATA', 2), 2, 'system', '')

        # Context MUST have been replaced with the 1-row list!
        ctx2 = sessions.get_conversation_context(sid)['dialogue_v1']
        self.assertEqual(len(ctx2['row_reference']['row_ids']), 1)
        self.assertEqual(ctx2['row_reference']['row_ids'], [new_row_id])

        # Turn 3: "اولی" -> resolves to index 0 (CAS-99)
        plan3 = plan_turn('اولی', sessions.get_conversation_context(sid), (), sid, 3)
        self.assertEqual(plan3.route, 'ROW_DETAIL')
        self.assertEqual(plan3.row_index, 0)
        self.assertEqual(plan3.row_reference['row_ids'][0], new_row_id)

        # Turn 4: "دومی" -> MUST FAIL with out of range clarification!
        plan4 = plan_turn('دومی', sessions.get_conversation_context(sid), (), sid, 4)
        self.assertEqual(plan4.route, 'CLARIFY')
        self.assertEqual(plan4.reason, 'row_index_out_of_range')
        self.assertIn('شمارهٔ ردیف در فهرست نمایش‌داده‌شده وجود ندارد', plan4.answer)

    def test_fixture_detail_does_not_extend_ttl(self):
        """Fixture: جزئیات، TTL را تمدید نمی‌کند"""
        sessions = SessionStore()
        sid = 'test-session-ordinal-ttl'
        sessions.begin_turn(sid)

        # Turn 1: list created at t0
        t0 = 1000000.0
        row_id = '30000000-0000-0000-0000-000000000001'
        with patch('time.time', return_value=t0):
            res1 = SimpleNamespace(
                meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
                table={'columns': ['IncidentId'], 'rows': [{'IncidentId': row_id}]}, session_id=sid, provider='system', model='catalog'
            )
            ref1 = result_reference(res1, self.snapshot, 1, session_id=sid)
            res1._row_reference = ref1
            sessions.commit_owner_turn(res1, TurnPlan('تیکت‌ها', 'DATA', 1), 1, 'system', '')

        # Turn 2: View detail at t0 + 500s
        with patch('time.time', return_value=t0 + 500.0):
            sessions.begin_turn(sid)
            res_detail = SimpleNamespace(
                meta={'status': 'done', 'entity': 'incident', 'answer_type': 'detail', 'result_id': ref1['result_id']},
                table={'columns': ['IncidentId'], 'rows': [{'IncidentId': row_id}]}, session_id=sid, provider='system', model='catalog'
            )
            sessions.commit_owner_turn(res_detail, TurnPlan('اولی', 'ROW_DETAIL', 2, row_index=0), 2, 'system', '')

            # Reference creation timestamp MUST NOT be refreshed!
            ctx = sessions.get_conversation_context(sid)['dialogue_v1']
            self.assertEqual(ctx['row_reference']['created'], t0)

        # Turn 3: At t0 + 901s (> 900s TTL): Attempting ordinal MUST be expired!
        with patch('time.time', return_value=t0 + 901.0):
            plan3 = plan_turn('اولی', sessions.get_conversation_context(sid), (), sid, 3)
            self.assertEqual(plan3.route, 'CLARIFY')
            self.assertEqual(plan3.reason, 'row_reference_expired')
            self.assertIn('منقضی شده', plan3.answer)

    def test_fixture_exact_ttl_boundary(self):
        """Fixture: مرز دقیق TTL طبق قرارداد موجود (900s)"""
        t0 = 1000000.0
        row_id = '40000000-0000-0000-0000-000000000001'
        with patch('time.time', return_value=t0):
            res = SimpleNamespace(
                meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
                table={'columns': ['IncidentId'], 'rows': [{'IncidentId': row_id}]}, provider='system', model='catalog'
            )
            ref = result_reference(res, self.snapshot, 1, session_id='s1')

        # At t0 + 900.0s (exact boundary): Not expired
        with patch('time.time', return_value=t0 + 900.0):
            mock_executor = MagicMock()
            mock_executor.execute.return_value = _mock_res([{'IncidentId': row_id, 'TicketNumber': 'CAS-1', 'Description': 'D', 'CreatedOn': '2026-11-01', 'OwnerIdName': 'O', 'CustomerIdName': 'C'}])
            data = read_ordinal(ref, 0, self.snapshot, self.settings, mock_executor, 'rid-1', session_id='s1')
            self.assertEqual(data['meta']['status'], 'done')

        # At t0 + 900.1s: Expired
        with patch('time.time', return_value=t0 + 900.1):
            with self.assertRaises(CatalogConfigError) as ctx:
                read_ordinal(ref, 0, self.snapshot, self.settings, None, 'rid-2', session_id='s1')
            self.assertIn('منقضی شده', str(ctx.exception))

    def test_fixture_ordinal_out_of_range(self):
        """Fixture: شمارهٔ بیرون از بازه"""
        row_ids = [f'50000000-0000-0000-0000-{i:012d}' for i in range(1, 4)]
        res = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table={'columns': ['IncidentId'], 'rows': [{'IncidentId': r} for r in row_ids]}, provider='system', model='catalog'
        )
        ref = result_reference(res, self.snapshot, 1, session_id='s1')

        # Index 5 on 3-item list -> raises clarification with valid count
        with self.assertRaises(CatalogConfigError) as ctx:
            read_ordinal(ref, 5, self.snapshot, self.settings, None, 'rid-3', session_id='s1')
        self.assertIn('شمارهٔ ردیف در فهرست نمایش‌داده‌شده وجود ندارد', str(ctx.exception))
        self.assertIn('۱ تا 3', str(ctx.exception))

    def test_fixture_no_leakage_across_sessions(self):
        """Fixture: نشت نکردن مرجع بین دو session"""
        row_id = '60000000-0000-0000-0000-000000000001'
        res = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table={'columns': ['IncidentId'], 'rows': [{'IncidentId': row_id}]}, provider='system', model='catalog'
        )
        ref_session_a = result_reference(res, self.snapshot, 1, session_id='session-a')

        # Calling read_ordinal with session_id='session-b' MUST fail with SqlAccessDenied!
        with self.assertRaises(SqlAccessDenied):
            read_ordinal(ref_session_a, 0, self.snapshot, self.settings, None, 'rid-4', session_id='session-b')

    def test_fixture_invalid_access_rejected(self):
        """Fixture: رد دسترسی نامعتبر"""
        # None reference
        with self.assertRaises(CatalogConfigError):
            read_ordinal(None, 0, self.snapshot, self.settings, None, 'rid-5', session_id='s1')

        # Invalid entity
        fake_ref = {'entity': 'unapproved_table', 'row_ids': ['foo'], 'created': time.time(), 'semantic_version': self.snapshot.semantic_version}
        with self.assertRaises(CatalogConfigError):
            read_ordinal(fake_ref, 0, self.snapshot, self.settings, None, 'rid-6', session_id='s1')


class TestFixGRoleResolution(unittest.TestCase):
    """Owner vs Customer role resolution tests (Step 2 & Step 3)."""

    def setUp(self):
        self.guard = OfflineHarnessScope()
        self.guard.install()
        self.snapshot = _make_authorized_snapshot()
        self.settings = SimpleNamespace(sql_agent_max_rows=10, sql_agent_max_sql_length=4000)

    def tearDown(self):
        self.guard.restore()

    def test_fixture_name_only_owner(self):
        """Fixture: نام فقط مالک"""
        mock_executor = MagicMock()
        owner_id = '70000000-0000-0000-0000-000000000001'

        def fake_exec(sql, params=None):
            # If checking account: returns 0 rows (not a customer)
            if 'Account' in sql:
                return _mock_res([])
            # If checking owner in incident: returns 1 owner
            if '[OwnerIdName] IN' in sql or '[OwnerIdName] LIKE' in sql:
                return _mock_res([{'owner_id': owner_id, 'name': 'مائده خراسانی'}])
            # Incident query for owner
            if '[OwnerId] = ?' in sql:
                return _mock_res([{'IncidentId': '10000000-0000-0000-0000-000000000101', 'TicketNumber': 'CAS-101', 'Title': 'T1', 'OwnerIdName': 'مائده خراسانی', 'StateCode': 0, 'StatusCode': 1}])
            return _mock_res([])

        mock_executor.execute.side_effect = fake_exec

        res = answer_incident_role('تیکت‌های خانم خراسانی', self.snapshot, self.settings, mock_executor, 'rid-role-1')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['role'], 'مالک')
        self.assertEqual(res['meta']['resolved_name'], 'مائده خراسانی')
        self.assertIn('مالک مائده خراسانی', res['answer'])

    def test_fixture_name_only_customer(self):
        """Fixture: نام فقط مشتری"""
        mock_executor = MagicMock()
        cust_id = '80000000-0000-0000-0000-000000000001'

        def fake_exec(sql, params=None):
            # Owner lookup in Incident returns 0
            if 'Incident' in sql and ('[OwnerIdName] IN' in sql or '[OwnerIdName] LIKE' in sql):
                return _mock_res([])
            # Customer lookup in Account returns 1 account
            if 'Account' in sql:
                return _mock_res([{'customer_id': cust_id, 'name': 'شرکت رزین آویژه'}])
            # Incident query for Customer
            if '[CustomerId] = ?' in sql:
                return _mock_res([{'IncidentId': '10000000-0000-0000-0000-000000000102', 'TicketNumber': 'CAS-102', 'Title': 'T2', 'CustomerIdName': 'شرکت رزین آویژه', 'StateCode': 0, 'StatusCode': 1}])
            return _mock_res([])

        mock_executor.execute.side_effect = fake_exec

        res = answer_incident_role('تیکت‌های رزین آویژه', self.snapshot, self.settings, mock_executor, 'rid-role-2')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['role'], 'مشتری')
        self.assertEqual(res['meta']['resolved_name'], 'شرکت رزین آویژه')
        self.assertIn('مشتری', res['answer'])

    def test_fixture_name_in_both_roles(self):
        """Fixture: نام در هر دو نقش -> Clarification requested, does not auto-select"""
        mock_executor = MagicMock()
        owner_id = '70000000-0000-0000-0000-000000000001'
        cust_id = '80000000-0000-0000-0000-000000000001'

        def fake_exec(sql, params=None):
            # Matches BOTH
            if '[OwnerIdName] IN' in sql or '[OwnerIdName] LIKE' in sql:
                return _mock_res([{'owner_id': owner_id, 'name': 'علی مختاری'}])
            if 'Account' in sql:
                return _mock_res([{'customer_id': cust_id, 'name': 'علی مختاری'}])
            return _mock_res([])

        mock_executor.execute.side_effect = fake_exec

        res = answer_incident_role('تیکت‌های علی مختاری', self.snapshot, self.settings, mock_executor, 'rid-role-3')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'clarify')
        self.assertEqual(res['meta']['reason'], 'role_ambiguous')
        self.assertEqual(len(res['meta']['candidates']), 2)
        roles = {c['role'] for c in res['meta']['candidates']}
        self.assertEqual(roles, {'مالک', 'مشتری'})
        self.assertIn('مالک', res['answer'])
        self.assertIn('مشتری', res['answer'])

    def test_fixture_multiple_matches_in_one_role(self):
        """Fixture: چند تطابق در یک نقش -> Clarification requested"""
        mock_executor = MagicMock()

        def fake_exec(sql, params=None):
            # 0 customer
            if 'Account' in sql:
                return _mock_res([])
            # 2 owners
            if '[OwnerIdName] IN' in sql or '[OwnerIdName] LIKE' in sql:
                return _mock_res([
                    {'owner_id': '70000000-0000-0000-0000-000000000001', 'name': 'علی رضایی'},
                    {'owner_id': '70000000-0000-0000-0000-000000000002', 'name': 'علی رضایی فرد'}
                ])
            return _mock_res([])

        mock_executor.execute.side_effect = fake_exec

        res = answer_incident_role('تیکت‌های علی رضایی', self.snapshot, self.settings, mock_executor, 'rid-role-4')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'clarify')
        self.assertEqual(res['meta']['reason'], 'role_ambiguous')
        self.assertEqual(len(res['meta']['candidates']), 2)

    def test_fixture_name_not_found(self):
        """Fixture: نام ناموجود -> Explicit message"""
        mock_executor = MagicMock()
        mock_executor.execute.return_value = _mock_res([])

        res = answer_incident_role('تیکت‌های نام_فرضی_ناموجود', self.snapshot, self.settings, mock_executor, 'rid-role-5')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'clarify')
        self.assertEqual(res['meta']['reason'], 'entity_not_found')
        self.assertIn('مشتری یا مالکی با این نام یافت نشد', res['answer'])

    def test_fixture_explicit_owner_role_no_customer_lookup(self):
        """Fixture: نقش صریح مالک، بدون هیچ جست‌وجوی مشتری"""
        mock_executor = MagicMock()
        owner_id = '70000000-0000-0000-0000-000000000001'

        executed_sqls = []

        def fake_exec(sql, params=None):
            executed_sqls.append(sql)
            if 'Incident' in sql and ('[OwnerIdName] IN' in sql or '[OwnerIdName] LIKE' in sql):
                return _mock_res([{'owner_id': owner_id, 'name': 'مائده خراسانی'}])
            if '[OwnerId] = ?' in sql:
                return _mock_res([{'IncidentId': '10000000-0000-0000-0000-000000000001', 'TicketNumber': 'CAS-1', 'Title': 'T', 'OwnerIdName': 'مائده خراسانی', 'StateCode': 0, 'StatusCode': 1}])
            return _mock_res([])

        mock_executor.execute.side_effect = fake_exec

        # Question has EXPLICIT role "مالک"
        res = answer_incident_role('تیکت‌های مالک مائده خراسانی', self.snapshot, self.settings, mock_executor, 'rid-role-6')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'done')

        # CRITICAL VERIFICATION: Account table must NEVER be queried!
        for sql in executed_sqls:
            self.assertNotIn('Account', sql)

    def test_fixture_contact_gap_reported(self):
        """Fixture: Contact، فقط اگر مسیرش احراز شد -> Not approved in catalog relationships"""
        edges = [r for r in self.snapshot.relationships if r['from'] == 'incident' and r['to'] == 'contact']
        self.assertEqual(len(edges), 0, 'Contact relationship for incident must not be enabled')

    def test_fixture_affirmative_with_active_pending(self):
        """Fixture: «بله» با روشن‌سازی فعال"""
        sessions = SessionStore()
        sid = 'test-session-yes-active'
        sessions.begin_turn(sid)

        # Context has active pending for candidate confirmation
        ctx = sessions.get_conversation_context(sid) or {}
        ctx['semantic_pending'] = {
            'question': 'تیکت‌های خانم خراسانی',
            'slot': 'role_confirmation',
            'candidates': [{'id': '70000000-0000-0000-0000-000000000001', 'name': 'مائده خراسانی', 'role': 'مالک'}],
            'created_turn': 1,
            'catalog_version': self.snapshot.catalog_version
        }
        sessions.commit_context(sid, ctx, 1)

        # Turn 2: User says «بله» while pending is live (age = 1 <= PENDING_TTL_TURNS)
        plan = plan_turn('بله', sessions.get_conversation_context(sid), (), sid, 2)
        self.assertEqual(plan.route, 'DATA')

    def test_fixture_affirmative_with_expired_pending(self):
        """Fixture: «بله» با روشن‌سازی منقضی"""
        sessions = SessionStore()
        sid = 'test-session-yes-expired'
        sessions.begin_turn(sid)

        # Pending created at turn 1
        ctx = sessions.get_conversation_context(sid) or {}
        ctx['semantic_pending'] = {
            'question': 'تیکت‌های خانم خراسانی',
            'slot': 'role_disambiguation',
            'candidates': [{'id': '1', 'name': 'مائده خراسانی', 'role': 'مالک'}],
            'created_turn': 1,
            'catalog_version': self.snapshot.catalog_version
        }
        sessions.commit_context(sid, ctx, 1)

        # At turn 10: Pending has expired (age = 9 > TURN_TTL=2)
        plan = plan_turn('بله', sessions.get_conversation_context(sid), (), sid, 10)
        self.assertEqual(plan.route, 'CLARIFY')
        self.assertEqual(plan.reason, 'pending_expired')
        self.assertIn('منقضی شده است', plan.answer)

    def test_fixture_affirmative_without_pending_fails(self):
        """«بله» بدون روشن‌سازی فعال اجرا نمی‌شود"""
        sessions = SessionStore()
        sid = 'test-session-yes-none'
        sessions.begin_turn(sid)

        plan = plan_turn('بله', sessions.get_conversation_context(sid), (), sid, 1)
        self.assertEqual(plan.route, 'CLARIFY')
        self.assertEqual(plan.reason, 'confirmation_without_pending')
        self.assertIn('به درخواست یا روشن‌سازی فعالی مربوط نیست', plan.answer)


if __name__ == '__main__':
    unittest.main()
