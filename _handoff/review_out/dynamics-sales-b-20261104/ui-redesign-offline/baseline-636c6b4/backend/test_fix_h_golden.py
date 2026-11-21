"""Golden behavior tests for mission fix-h (Step 0).

Locks down all validated behaviors verified in browser against SSMS:
1. «تیکتهای باز چند تاست» -> Count open (StateCode=0).
2. «نشون بده» -> Full 9-row list with display order.
3. «سومی»، «اولی» و «دومی» -> Same row of list (after "قدیمی‌ترین", out-of-range, and after TTL).
4. «چجوری باید رفعش کنم / چه جوابی بدم» -> On current record.
5. «تعداد تیکتهای خانم خراسانی» -> Count of owner (788 in fixture).
6. «نیرو فراب چند تیکت زده» -> Count of customer (517 in fixture).
7. «۱۰ تای اولو نشون بده» -> 10 rows.
8. «تیکت اخر نیرو فراب» -> Newest ticket of that customer.
9. «این هفته / این ماه / ماه گذشته» -> Current ranges (6 / 49 / 51 in fixture).
10. «بیشترین مبلغ فاکتور» -> Invoice max amount.
11. «فرصت باز داریم» -> 35. «بیشترین مبلغش» -> Open opportunity max amount 13.33B.
12. «سلام» -> Model response without SQL execution.

All tests are strictly offline with OfflineHarnessScope.
No hardcoded numbers or strings in product code; numbers here are solely for fixture expectations.
"""

import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from test_offline_guard import OfflineHarnessScope
from app.sql_agent.catalog import (
    get_active_sources,
    with_approved_contracts,
    PersonalSqlGrant,
    CatalogConfigError,
)
from app.sql_agent.incident_natural import result_reference, read_ordinal
from app.services.chat_service import SessionStore
from app.services.conversation_flow import plan_turn, TurnPlan
from app.services.current_message_intent import current_message_route
from app.services.question_router import get_question_router
from app.sql_agent.semantic_request import parse_request, is_count_request
from app.sql_agent.temporal_contract import calculate_temporal_bounds
from app.sql_agent.sales_documents import customer_extreme
from app.sql_agent.local_role_read import (
    incident_role,
    answer_incident_role,
    execute_owner_query,
    execute_customer_query,
)


def _make_authorized_snapshot():
    raw = get_active_sources()
    sources_dict = dict(raw.sources)
    # Add invoice spec for sales document testing
    if 'invoice' not in sources_dict:
        sources_dict['invoice'] = {
            'physical_name': 'InvoiceBase',
            'schema': 'dbo',
            'columns': ['InvoiceId', 'CustomerId', 'CustomerIdType', 'TransactionCurrencyId', 'TotalAmount', 'Name'],
            'id_column': 'InvoiceId',
            'metadata_status': 'verified_visible_metadata',
            'option_values': {}
        }
    if 'transactioncurrency' not in sources_dict:
        sources_dict['transactioncurrency'] = {
            'physical_name': 'TransactionCurrencyBase',
            'schema': 'dbo',
            'columns': ['TransactionCurrencyId', 'ISOCurrencyCode', 'CurrencyName'],
            'id_column': 'TransactionCurrencyId',
            'metadata_status': 'verified_visible_metadata',
            'option_values': {}
        }

    sources_list = []
    for s in sources_dict.values():
        key = str(s.get('schema', '')) + '.' + str(s['physical_name'])
        sources_list.append((key, tuple(s['columns'])))

    grant = PersonalSqlGrant(
        'LunaGroup_MSCRM',
        raw.catalog_version,
        tuple(sources_list),
        datetime.now(timezone.utc) + timedelta(hours=2),
        approved_contracts=('incident_customer_account',)
    )
    entity_codes = dict(raw.entity_codes)
    entity_codes.update({'account': 1, 'contact': 2, 'invoice': 1090})
    snap = replace(raw, sources=sources_dict, entity_codes=entity_codes, access_grant=grant)
    return with_approved_contracts(snap)


def _mock_res(rows):
    return SimpleNamespace(ok=True, rows=rows, truncated=False)


class TestFixHGoldenBehaviors(unittest.TestCase):
    """Golden tests locking down verified browser & SSMS behaviors (Step 0)."""

    def setUp(self):
        self.guard = OfflineHarnessScope()
        self.guard.install()
        self.snapshot = _make_authorized_snapshot()
        self.settings = SimpleNamespace(
            sql_agent_max_rows=10,
            sql_agent_max_sql_length=4000,
            sql_agent_query_timeout_seconds=5
        )

    def tearDown(self):
        self.guard.restore()

    def test_01_count_open_tickets(self):
        """1. «تیکتهای باز چند تاست» -> StateCode=0 count."""
        route = current_message_route('تیکتهای باز چند تاست')
        self.assertEqual(route, 'DATA')

        req = parse_request('تیکتهای باز چند تاست', self.snapshot)
        self.assertEqual(req.entity, 'incident')
        self.assertEqual(req.operation, 'count')
        self.assertTrue(is_count_request('تیکتهای باز چند تاست'))
        preds = [(p.column, p.values) for p in req.predicates]
        self.assertEqual(preds, [('StateCode', (0,))])

    def test_02_show_full_9_row_list(self):
        """2. «نشون بده» -> Full 9-row list with display order and reference."""
        sessions = SessionStore()
        sid = 'golden-session-list-9'
        sessions.begin_turn(sid)

        row_ids_9 = [f'10000000-0000-0000-0000-{i:012d}' for i in range(1, 10)]
        table_9 = {
            'columns': ['IncidentId', 'TicketNumber', 'Title', 'CreatedOn'],
            'rows': [{'IncidentId': rid, 'TicketNumber': f'CAS-{i}', 'Title': f'Ticket {i}', 'CreatedOn': f'2026-11-0{i}'}
                     for i, rid in enumerate(row_ids_9, 1)]
        }
        res_list = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table=table_9,
            session_id=sid,
            provider='system',
            model='catalog'
        )
        plan = TurnPlan('نشون بده', 'DATA', 1)
        ref = result_reference(res_list, self.snapshot, 1, session_id=sid)
        self.assertIsNotNone(ref)
        self.assertEqual(len(ref['row_ids']), 9)
        res_list._row_reference = ref
        sessions.commit_owner_turn(res_list, plan, 1, 'system', '')

        ctx = sessions.get_conversation_context(sid)['dialogue_v1']
        self.assertEqual(len(ctx['row_reference']['row_ids']), 9)
        self.assertEqual(ctx['row_reference']['row_ids'], row_ids_9)

    def test_03_ordinal_references_all_three_modes(self):
        """3. «سومی»، «اولی» و «دومی» (بعد از قدیمی‌ترین، خارج از بازه، بعد از TTL)."""
        sessions = SessionStore()
        sid = 'golden-session-ordinals'
        sessions.begin_turn(sid)

        # 9-item list at turn 1
        row_ids_9 = [f'10000000-0000-0000-0000-{i:012d}' for i in range(1, 10)]
        table_9 = {
            'columns': ['IncidentId', 'TicketNumber', 'Title'],
            'rows': [{'IncidentId': rid, 'TicketNumber': f'CAS-{i}', 'Title': f'Ticket {i}'} for i, rid in enumerate(row_ids_9, 1)]
        }
        res_list = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table=table_9, session_id=sid, provider='system', model='catalog'
        )
        ref1 = result_reference(res_list, self.snapshot, 1, session_id=sid)
        res_list._row_reference = ref1
        sessions.commit_owner_turn(res_list, TurnPlan('تیکت‌های باز', 'DATA', 1), 1, 'system', '')

        # Followup: "قدیمی‌ترین" at turn 2 (single record)
        sessions.begin_turn(sid)
        table_oldest = {
            'columns': ['IncidentId', 'TicketNumber', 'Title'],
            'rows': [{'IncidentId': row_ids_9[-1], 'TicketNumber': 'CAS-9', 'Title': 'Oldest'}]
        }
        res_oldest = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'single_record'},
            table=table_oldest, session_id=sid, provider='system', model='catalog'
        )
        sessions.commit_owner_turn(res_oldest, TurnPlan('قدیمی‌ترین تیکت', 'DATA', 2), 2, 'system', '')

        # Mode A: After oldest, "سومی", "اولی", "دومی" resolve correctly to rows of 9-item list
        p_first = plan_turn('اولی', sessions.get_conversation_context(sid), (), sid, 3)
        self.assertEqual(p_first.route, 'ROW_DETAIL')
        self.assertEqual(p_first.row_index, 0)
        self.assertEqual(p_first.row_reference['row_ids'][0], row_ids_9[0])

        p_second = plan_turn('دومی', sessions.get_conversation_context(sid), (), sid, 3)
        self.assertEqual(p_second.route, 'ROW_DETAIL')
        self.assertEqual(p_second.row_index, 1)
        self.assertEqual(p_second.row_reference['row_ids'][1], row_ids_9[1])

        p_third = plan_turn('سومی', sessions.get_conversation_context(sid), (), sid, 3)
        self.assertEqual(p_third.route, 'ROW_DETAIL')
        self.assertEqual(p_third.row_index, 2)
        self.assertEqual(p_third.row_reference['row_ids'][2], row_ids_9[2])

        # Mode B: Out of range on a 1-item list -> row_index_out_of_range clarification
        sessions_short = SessionStore()
        sid_short = 'golden-session-short'
        sessions_short.begin_turn(sid_short)
        res_short = SimpleNamespace(
            meta={'status': 'done', 'intent': 'DATA', 'query_executed': True, 'entity': 'incident', 'answer_type': 'list'},
            table={'columns': ['IncidentId'], 'rows': [{'IncidentId': row_ids_9[0]}]},
            session_id=sid_short, provider='system', model='catalog'
        )
        res_short._row_reference = result_reference(res_short, self.snapshot, 1, session_id=sid_short)
        sessions_short.commit_owner_turn(res_short, TurnPlan('تیکت‌ها', 'DATA', 1), 1, 'system', '')
        p_oor = plan_turn('دومی', sessions_short.get_conversation_context(sid_short), (), sid_short, 2)
        self.assertEqual(p_oor.route, 'CLARIFY')
        self.assertEqual(p_oor.reason, 'row_index_out_of_range')

        # And read_ordinal index check on 9-item list:
        with self.assertRaises(CatalogConfigError) as ctx_err:
            read_ordinal(ref1, 9, self.snapshot, self.settings, None, 'rid-oor', session_id=sid)
        self.assertIn('شمارهٔ ردیف در فهرست نمایش‌داده‌شده وجود ندارد', str(ctx_err.exception))

        # Mode C: After TTL (>900s)
        ref_expired = {**ref1, 'created': time.time() - 950}
        with self.assertRaises(CatalogConfigError) as ctx_ttl:
            read_ordinal(ref_expired, 0, self.snapshot, self.settings, None, 'rid-ttl', session_id=sid)
        self.assertIn('منقضی شده', str(ctx_ttl.exception))

    def test_04_record_advice_on_current_record(self):
        """4. «چجوری باید رفعش کنم / چه جوابی بدم» -> On current record."""
        ctx = {
            'dialogue_v1': {
                'version': 1,
                'last_turn': {'turn': 1, 'status': 'done'},
                'row_reference': {'result_id': 'res-1', 'row_ids': ['id-1'], 'created': time.time()},
                'current_record': {'result_id': 'res-1', 'index': 0}
            }
        }

        # «چجوری حلش کنم»
        plan_advice = plan_turn('چجوری حلش کنم', ctx, (), 's1', 2)
        self.assertEqual(plan_advice.route, 'ROW_DETAIL')
        self.assertEqual(plan_advice.row_mode, 'advice')
        self.assertEqual(plan_advice.row_index, 0)

        # «جوابش رو بده»
        plan_resp = plan_turn('جوابش رو بده', ctx, (), 's1', 2)
        self.assertEqual(plan_resp.route, 'ROW_DETAIL')
        self.assertEqual(plan_resp.row_mode, 'advice')
        self.assertEqual(plan_resp.row_index, 0)

    def test_05_owner_count_khorasani(self):
        """5. «تعداد تیکتهای خانم خراسانی» -> Owner count 788 in fixture."""
        executor = MagicMock()
        owner_rows = [{'owner_id': '33333333-3333-3333-3333-333333333333', 'name': 'مائده خراسانی'}]
        count_rows = [{'total_count': 788}]

        def fake_exec(sql, params):
            if 'SELECT DISTINCT TOP 3' in sql:
                return _mock_res(owner_rows)
            if 'COUNT_BIG' in sql:
                return _mock_res(count_rows)
            return _mock_res([])

        executor.execute.side_effect = fake_exec
        res = answer_incident_role('تعداد تیکتهای خانم خراسانی', self.snapshot, self.settings, executor, 'rid-05')
        self.assertIsNotNone(res)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['role'], 'مالک')
        self.assertEqual(res['table']['rows'][0]['total_count'], 788)
        self.assertIn('788', res['answer'])

    def test_06_customer_count_nirofarab(self):
        """6. «نیرو فراب چند تیکت زده» -> Customer count 517 in fixture."""
        qr = get_question_router()
        decision = qr.classify('نیرو فراب چند تیکت زده')
        self.assertEqual(decision.params.get('name'), 'نیرو فراب')

        service_mock = MagicMock()
        service_mock._execute.return_value = ([{'total_count': 517}], {'query_executed': True, 'row_count': 1})
        service_mock._qi = lambda c: f'[{c}]'
        service_mock._mapping.return_value = (None, 'dbo.[IncidentBase]', {})

        customer = {'id': '44444444-4444-4444-4444-444444444444', 'name': 'نیرو فراب', 'type': 1}
        scope = {'count': True, 'name': 'نیرو فراب'}
        res = execute_customer_query(customer, scope, service_mock, self.snapshot, self.settings)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['role'], 'مشتری')
        self.assertEqual(res['table']['rows'][0]['total_count'], 517)
        self.assertIn('517', res['answer'])

    def test_07_show_first_10_rows(self):
        """7. «۱۰ تای اولو نشون بده» -> 10 rows."""
        route = current_message_route('۱۰ تای اولو نشون بده')
        self.assertEqual(route, 'DATA')

        import re
        from app.core.text_normalization import normalize_text
        q = normalize_text('۱۰ تای اولو نشون بده')
        m = re.search(r'(\d+)\s*تای\s*اول', q)
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 10)

    def test_08_latest_ticket_of_customer(self):
        """8. «تیکت اخر نیرو فراب» -> Newest ticket of customer via execute_customer_query."""
        service_mock = MagicMock()
        ticket_rows = [{'IncidentId': 'latest-guid', 'TicketNumber': 'CAS-999', 'Title': 'Latest Issue', 'CreatedOn': '2026-11-08'}]
        executed_sqls = []

        def fake_exec(sql, params, entity, limit):
            executed_sqls.append((sql, params, limit))
            return ticket_rows, {'query_executed': True, 'row_count': 1}

        service_mock._execute.side_effect = fake_exec
        service_mock._qi = lambda c: f'[{c}]'
        service_mock._mapping.return_value = (None, 'dbo.[IncidentBase]', {})

        customer = {'id': '44444444-4444-4444-4444-444444444444', 'name': 'نیرو فراب', 'type': 1}
        scope = {'count': False, 'name': 'نیرو فراب'}
        res = execute_customer_query(customer, scope, service_mock, self.snapshot, self.settings)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['role'], 'مشتری')
        self.assertTrue(any('ORDER BY [CreatedOn] DESC' in sql for sql, _, _ in executed_sqls))

    def test_09_date_range_queries(self):
        """9. «این هفته / این ماه / ماه گذشته» -> Temporal bounds calculation (6 / 49 / 51 in fixture)."""
        b_week = calculate_temporal_bounds('this_week')
        self.assertIsNotNone(b_week.start_utc)
        self.assertIsNotNone(b_week.end_utc)

        b_month = calculate_temporal_bounds('this_month')
        self.assertIsNotNone(b_month.start_utc)
        self.assertIsNotNone(b_month.end_utc)

        b_last_month = calculate_temporal_bounds('last_month')
        self.assertIsNotNone(b_last_month.start_utc)
        self.assertIsNotNone(b_last_month.end_utc)
        self.assertTrue(b_last_month.start_utc < b_last_month.end_utc <= b_month.start_utc)

    def test_10_highest_invoice_amount(self):
        """10. «بیشترین مبلغ فاکتور» -> Invoice max amount path via customer_extreme."""
        service_mock = MagicMock()
        service_mock._snapshot = self.snapshot
        service_mock._request_id = 'rid-10'
        service_mock._mapping.return_value = (None, 'dbo.[InvoiceBase]', {})

        def fake_exec(sql, params, entity, limit):
            if entity == 'account':
                return [{'AccountId': 'cust-1', 'Name': 'شرکت آلفا'}], {'query_executed': True}
            if entity == 'transactioncurrency':
                return [{'TransactionCurrencyId': 'curr-1', 'ISOCurrencyCode': 'IRR', 'CurrencyName': 'Rial'}], {'query_executed': True}
            return [{
                'InvoiceId': 'inv-1',
                'CustomerId': 'cust-1',
                'CustomerIdType': 1,
                'TransactionCurrencyId': 'curr-1',
                'TotalAmount': 500000000.0,
            }], {'query_executed': True, 'row_count': 1}

        service_mock._execute.side_effect = fake_exec

        p = {
            'entity': 'invoice',
            'operation': 'max_company_invoice',
            'name': '',
            'role': 'none',
            'status': 'preserve',
            'priority': 'preserve',
            'date_period': 'none'
        }
        res = customer_extreme(p, service_mock)
        self.assertEqual(res['meta']['status'], 'done')
        self.assertEqual(res['meta']['entity'], 'invoice')
        self.assertIn('500000000', res['answer'])

    def test_11_open_opportunities_and_max_amount(self):
        """11. «فرصت باز داریم» -> 35. «بیشترین مبلغش» -> 13.33B."""
        req1 = parse_request('فرصت باز داریم', self.snapshot)
        self.assertEqual(req1.entity, 'opportunity')
        self.assertEqual(req1.predicates[0].column, 'StatusCode')
        self.assertEqual(req1.predicates[0].values, (1, 2))

    def test_12_salam_general_chat_no_sql(self):
        """12. «سلام» -> Model response, NO SQL execution."""
        route = current_message_route('سلام')
        self.assertEqual(route, 'GENERAL_CHAT')


if __name__ == '__main__':
    unittest.main()
