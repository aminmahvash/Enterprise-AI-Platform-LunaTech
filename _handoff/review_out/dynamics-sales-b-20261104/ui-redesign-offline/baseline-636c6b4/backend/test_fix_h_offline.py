"""Offline tests for Mission fix-h: verifying bug fixes without breaking golden behaviors."""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
import unittest
from unittest.mock import MagicMock
from types import SimpleNamespace

from app.core.config import get_settings
from app.services.chat_service import _semantic_continuation
from app.services.conversation_flow import TurnPlan, is_full_list_request, plan_turn
from app.sql_agent.local_role_read import (
    incident_role,
    norm_compact,
    answer_incident_role,
    execute_customer_query,
    execute_owner_query
)
from app.sql_agent.owner_tools import customer_followup, customer_read
from app.providers.base import ModelServiceError
from test_fix_h_golden import _make_authorized_snapshot


class TestFixHOffline(unittest.TestCase):
    def setUp(self):
        self.settings = get_settings()
        self.snapshot = _make_authorized_snapshot()

    # -------------------------------------------------------------------------
    # Item الف: Disambiguation Continuation
    # -------------------------------------------------------------------------
    def test_item_a_continuation_ordinals(self):
        """User responds to clarification with ordinals: سومی, ۳, گزینه ۱, دومی."""
        pending = {
            'slot': 'role_disambiguation',
            'name': 'اسپادانا',
            'question': 'تیکت‌های اسپادانا',
            'catalog_version': self.snapshot.catalog_version,
            'semantic_version': self.snapshot.semantic_version,
            'created_turn': 1,
            'candidates': [
                {'name': 'شرکت مهندسی سایبان اسپادانا', 'role': 'مشتری'},
                {'name': 'شرکت سایبان گستر اسپادانا', 'role': 'مشتری'},
                {'name': 'مهندس علی مختاری', 'role': 'مالک'},
            ],
            'names': ['شرکت مهندسی سایبان اسپادانا', 'شرکت سایبان گستر اسپادانا', 'مهندس علی مختاری']
        }

        # Ordinal 1 / گزینه ۱
        c1 = _semantic_continuation('گزینه ۱', pending, self.snapshot, 2)
        self.assertEqual(c1, 'تیکت‌های مشتری «شرکت مهندسی سایبان اسپادانا»')

        # Ordinal دومی / ۲
        c2 = _semantic_continuation('دومی', pending, self.snapshot, 2)
        self.assertEqual(c2, 'تیکت‌های مشتری «شرکت سایبان گستر اسپادانا»')

        # Ordinal سومی / ۳
        c3 = _semantic_continuation('سومی', pending, self.snapshot, 2)
        self.assertEqual(c3, 'تیکت‌های مالک «مهندس علی مختاری»')

        c3_num = _semantic_continuation('۳', pending, self.snapshot, 2)
        self.assertEqual(c3_num, 'تیکت‌های مالک «مهندس علی مختاری»')

    def test_item_a_continuation_names_and_roles(self):
        """User responds to clarification with partial name, full name, or role."""
        pending = {
            'slot': 'role_disambiguation',
            'name': 'اسپادانا',
            'question': 'تیکت‌های اسپادانا',
            'catalog_version': self.snapshot.catalog_version,
            'semantic_version': self.snapshot.semantic_version,
            'created_turn': 1,
            'candidates': [
                {'name': 'شرکت مهندسی سایبان اسپادانا', 'role': 'مشتری'},
                {'name': 'شرکت سایبان گستر اسپادانا', 'role': 'مشتری'},
                {'name': 'مهندس علی مختاری', 'role': 'مالک'},
            ]
        }

        # Unique partial: مهندسی
        cm = _semantic_continuation('مهندسی', pending, self.snapshot, 2)
        self.assertEqual(cm, 'تیکت‌های مشتری «شرکت مهندسی سایبان اسپادانا»')

        # Unique partial: گستر
        cg = _semantic_continuation('گستر', pending, self.snapshot, 2)
        self.assertEqual(cg, 'تیکت‌های مشتری «شرکت سایبان گستر اسپادانا»')

        # Full name
        cf = _semantic_continuation('شرکت مهندسی سایبان اسپادانا', pending, self.snapshot, 2)
        self.assertEqual(cf, 'تیکت‌های مشتری «شرکت مهندسی سایبان اسپادانا»')

        # Role: مالک
        cr = _semantic_continuation('مالک', pending, self.snapshot, 2)
        self.assertEqual(cr, 'تیکت‌های مالک «مهندس علی مختاری»')

        # Irrelevant does not match
        self.assertIsNone(_semantic_continuation('سلام خوبی', pending, self.snapshot, 2))

    # -------------------------------------------------------------------------
    # Item ب: Spacing, Typos, Keyboard mapping
    # -------------------------------------------------------------------------
    def test_item_b_compact_normalization(self):
        """norm_compact bridges company prefix, spacing, zwnj, and keyboard slips."""
        self.assertEqual(norm_compact('شرکت نیرو فراب'), 'نیروفراب')
        self.assertEqual(norm_compact('نیروفراب'), 'نیروفراب')
        self.assertEqual(norm_compact('نیرو فراب'), 'نیروفراب')
        self.assertEqual(norm_compact('نیرو‌فراب'), 'نیروفراب')
        self.assertEqual(norm_compact('اس\\ادانا'), 'اسپادانا')
        self.assertEqual(norm_compact('شرکت مهندسی سایبان اسپادانا'), 'مهندسیسایباناسپادانا')

    def test_item_b_executor_customer_reference_spacing(self):
        """_resolve_customer_reference resolves unspaced name 'نیروفراب' to 'شرکت نیرو فراب'."""
        from app.sql_agent.executor import CatalogIncidentSqlService

        service = CatalogIncidentSqlService(self.settings, self.snapshot, MagicMock(), 'rid-b')

        def mock_exec(sql, params, entity, limit):
            # In DB Name is 'شرکت نیرو فراب'
            if 'Name' in sql:
                if any('نیرو' in p for p in params):
                    return [{'customer_id': '11111111-1111-1111-1111-111111111111', 'name': 'شرکت نیرو فراب'}], {}
            return [], {}

        service._execute = mock_exec
        service._mapping = MagicMock(return_value=(None, 'dbo.[AccountBase]', {'customer_id': 'CustomerId', 'customer_type': 'CustomerIdType', 'incident_id': 'IncidentId'}))
        service._qi = lambda c: f'[{c}]'

        resolved, details = service._resolve_customer_reference('نیروفراب', account_only=True)
        self.assertIsNotNone(resolved)
        cid, ctype, cname = resolved
        self.assertEqual(cname, 'شرکت نیرو فراب')
        self.assertEqual(details['resolution'], 'unique')

    # -------------------------------------------------------------------------
    # Item ج: Single-Record Named 'آخر / آخرین'
    # -------------------------------------------------------------------------
    def test_item_c_latest_ticket_with_customer_name(self):
        """«تیکت اخر اسپادانا چی بوده» parses latest=True and executes newest record without clarification."""
        role = incident_role('تیکت اخر اسپادانا چی بوده')
        self.assertIsNotNone(role)
        self.assertEqual(role['name'], 'اسپادانا')
        self.assertTrue(role['latest'])

        # execute_customer_query with latest=True executes TOP 1 ORDER BY CreatedOn DESC
        service_mock = MagicMock()
        executed_sqls = []

        def fake_exec(sql, params, entity, limit):
            executed_sqls.append((sql, params, limit))
            return [{'IncidentId': 'latest-guid', 'TicketNumber': 'CAS-100', 'Title': 'Broken Wire'}], {'query_executed': True}

        service_mock._execute = fake_exec
        service_mock._qi = lambda c: f'[{c}]'
        service_mock._mapping.return_value = (None, 'dbo.[IncidentBase]', {})

        customer = {'id': '22222222-2222-2222-2222-222222222222', 'name': 'اسپادانا', 'type': 1}
        res = execute_customer_query(customer, role, service_mock, self.snapshot, self.settings)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['answer_type'], 'latest')
        self.assertIn('آخرین تیکت', res['answer'])
        self.assertEqual(len(executed_sqls), 1)
        sql, _, limit = executed_sqls[0]
        self.assertEqual(limit, 1)
        self.assertIn('TOP 1', sql)
        self.assertIn('ORDER BY [CreatedOn] DESC', sql)

    # -------------------------------------------------------------------------
    # Item د: «نشون بده» after count
    # -------------------------------------------------------------------------
    def test_item_d_show_list_after_count(self):
        """After count (517), 'نشون بده' executes 10-row list with display '10 از 517'."""
        self.assertTrue(customer_followup('نشون بده'))
        self.assertTrue(customer_followup('نشان بده'))
        self.assertTrue(customer_followup('۱۰ تای اولو نشون بده'))

        plan = TurnPlan(
            'نشون بده', 'DATA', 2,
            sql={
                'operation': 'count',
                'bound_customer': {'id': '33333333-3333-3333-3333-333333333333', 'type': 1, 'name': 'نیرو فراب'},
                'catalog_version': self.snapshot.catalog_version,
                'semantic_version': self.snapshot.semantic_version,
                'created_at': 1000000000.0,
                'state_codes': []
            }
        )

        def _mock_res(rows):
            return SimpleNamespace(ok=True, rows=[dict(r) for r in rows], truncated=False, error=None)

        executor = MagicMock()
        def fake_exec(sql, params):
            if 'AccountBase' in sql or 'account' in sql.lower():
                return _mock_res([{'customer_id': '33333333-3333-3333-3333-333333333333', 'name': 'نیرو فراب'}])
            if 'IncidentBase' in sql or 'incident' in sql.lower():
                rows = [{'IncidentId': '11111111-1111-1111-1111-111111111111', 'TicketNumber': f'CAS-{i}', 'Title': f'Ticket {i}',
                         'CustomerId': '33333333-3333-3333-3333-333333333333', 'CustomerIdType': 1, 'OwnerId': '22222222-2222-2222-2222-222222222222',
                         'CreatedOn': '2026-11-08', 'StateCode': 0, 'StatusCode': 1, '_full_count': 517} for i in range(10)]
                return _mock_res(rows)
            return _mock_res([])
        executor.execute.side_effect = fake_exec

        import time
        orig_time = time.time
        time.time = lambda: 1000000050.0  # within 900s TTL
        try:
            data, scope = customer_read('نشون بده', plan, None, self.snapshot, self.settings, executor, 'rid-d')
            self.assertIsNotNone(data)
            self.assertEqual(data['meta']['status'], 'done')
            self.assertEqual(data['meta']['answer_type'], 'list')
            self.assertIn('فهرست تیکت‌های مشتری نیرو فراب', data['answer'])
            self.assertIn('10 از 517', data['answer'])
            self.assertEqual(len(data['table']['rows']), 10)
        finally:
            time.time = orig_time

    # -------------------------------------------------------------------------
    # Item ه: Persian Error Text Intact Without ???
    # -------------------------------------------------------------------------
    def test_item_e_persian_error_messages_intact(self):
        """Verify no '???' exists in error messages in chat_service and conversational_agent."""
        import inspect
        from app.services.chat_service import ChatService
        from app.sql_agent import conversational_agent, owner_provider

        cs_src = inspect.getsource(ChatService._personal_sql_answer)
        self.assertNotIn('???', cs_src)
        self.assertIn('سقف بودجهٔ پایلوت تکمیل شده است', cs_src)
        self.assertIn('متأسفانه مدل‌های محلی سیستم', cs_src)
        self.assertIn('ساختار پاسخ مدل با قرارداد مکالمه سازگار نبود', cs_src)

        ca_src = inspect.getsource(conversational_agent.admit)
        self.assertNotIn('???', ca_src)
        self.assertIn('خروجی مدل ناقص بود', ca_src)

        op_src = inspect.getsource(owner_provider.OwnerProviderFactory)
        self.assertNotIn('???', op_src)
        self.assertIn('مدل انتخابی ممنوع است', op_src)

    # -------------------------------------------------------------------------
    # Item و: Owner Phrasing Variants
    # -------------------------------------------------------------------------
    def test_item_f_owner_phrasing_variants(self):
        """Different phrasings for owner count extract name and count correctly."""
        q1 = incident_role('تیکتهای خانم خراسانی چند تاست؟')
        self.assertIsNotNone(q1)
        self.assertEqual(q1['name'], 'خانم خراسانی')
        self.assertTrue(q1['count'])

        q2 = incident_role('خانم خراسانی چند تیکت زده')
        self.assertIsNotNone(q2)
        self.assertEqual(q2['name'], 'خانم خراسانی')
        self.assertTrue(q2['count'])

        q3 = incident_role('تعداد تیکت های باز خانم خراسانی')
        self.assertIsNotNone(q3)
        self.assertEqual(q3['name'], 'خانم خراسانی')
        self.assertTrue(q3['count'])
        self.assertTrue(q3['open'])


if __name__ == '__main__':
    unittest.main()
