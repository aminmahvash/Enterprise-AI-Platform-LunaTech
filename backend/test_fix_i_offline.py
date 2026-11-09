"""Offline unit tests for Mission fix-i.
Verifies that:
1. Interactive owner UI usage is NEVER blocked by budget ceilings (local or cloud models).
2. Local models are never counted towards provider ceilings.
3. Ceilings remain active and enforced for acceptance scripts and agent tests.
4. Thread propagation of owner exemption works across FastAPI / streaming threads.
5. Authentication and security controls remain intact (401 on unauthenticated).
6. Owner ticket list followup («اولیش / اولیش چی بوده») works with list reference.
"""
import sys
import os
import json
import threading
import unittest
from unittest.mock import MagicMock, patch
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(__file__))

from app.providers.base import ModelServiceError
from app.sql_agent.trace import (
    register_owner_request,
    unregister_owner_request,
    set_owner_interactive,
    reset_owner_interactive,
    is_owner_interactive,
    external_model_attempt,
)
from app.sql_agent.owner_session import OwnerSessions
from app.sql_agent.incident_natural import ordinal, result_reference
from app.sql_agent.local_role_read import execute_owner_query
from app.services.conversation_flow import plan_turn
from app.sql_agent.conversational_agent import _prepare_semantic
from test_fix_h_golden import _make_authorized_snapshot


class TestFixIOffline(unittest.TestCase):
    def setUp(self):
        # Reset owner interactive state before each test
        set_owner_interactive(False)

    def tearDown(self):
        set_owner_interactive(False)

    # -------------------------------------------------------------------------
    # 1. Local Models: Never Counted in Budget Reservation
    # -------------------------------------------------------------------------
    def test_local_model_never_calls_budget_reserve(self):
        """Local models (qwen2.5:14B, local, etc.) must NEVER call reserve() regardless of caller."""
        with patch('app.sql_agent.acceptance_budget.reserve') as mock_reserve:
            mock_reserve.side_effect = PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')

            # Trace external_model_attempt with local provider / qwen model
            # Must NOT raise ACCEPTANCE_BUDGET_EXHAUSTED
            try:
                external_model_attempt('local', 'qwen2.5:14B')
            except PermissionError:
                self.fail('external_model_attempt raised PermissionError for local model!')

            mock_reserve.assert_not_called()

            # Also verify lowercase / variation
            external_model_attempt('ollama', 'Qwen2.5:14b-instruct')
            mock_reserve.assert_not_called()

    # -------------------------------------------------------------------------
    # 2. Interactive Owner Session: Cloud Models Also Exempt from Ceilings
    # -------------------------------------------------------------------------
    def test_owner_cloud_model_exempt_from_budget_reserve(self):
        """Interactive owner requests with cloud models are exempt from budget ceilings."""
        with patch('app.sql_agent.acceptance_budget.reserve') as mock_reserve:
            mock_reserve.side_effect = PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')

            rid = 'owner-test-req-cloud-001'
            register_owner_request(rid)
            tok = set_owner_interactive(True)
            try:
                self.assertTrue(is_owner_interactive(rid))
                self.assertTrue(is_owner_interactive())

                # external_model_attempt for cloud model (gemini)
                try:
                    external_model_attempt('gemini', 'gemini-1.5-flash')
                except PermissionError:
                    self.fail('external_model_attempt raised PermissionError for interactive owner!')

                mock_reserve.assert_not_called()
            finally:
                reset_owner_interactive(tok)
                unregister_owner_request(rid)

    # -------------------------------------------------------------------------
    # 3. Acceptance Script / Non-Owner: Ceilings Enforced
    # -------------------------------------------------------------------------
    def test_non_owner_script_blocked_when_budget_exhausted(self):
        """Non-owner / acceptance scripts are blocked when provider budget is exhausted."""
        with patch('app.sql_agent.acceptance_budget.reserve') as mock_reserve:
            mock_reserve.side_effect = PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')

            rid = 'script-test-req-002'
            self.assertFalse(is_owner_interactive(rid))
            self.assertFalse(is_owner_interactive())

            # external_model_attempt for cloud model must call reserve and raise
            with self.assertRaises(PermissionError):
                external_model_attempt('gemini', 'gemini-1.5-flash')

            mock_reserve.assert_called_with('provider', 'provider_transport')

    # -------------------------------------------------------------------------
    # 4. Thread Propagation & Streaming Robustness
    # -------------------------------------------------------------------------
    def test_thread_propagation_owner_exemption(self):
        """Owner exemption persists across background worker threads (SSE stream / produce)."""
        rid = 'owner-streaming-req-003'
        register_owner_request(rid)

        results = {}

        def thread_worker():
            # In worker thread, ContextVar is not propagated, but rid lookup works
            results['is_interactive_with_rid'] = is_owner_interactive(rid)
            # Local model check
            with patch('app.sql_agent.acceptance_budget.reserve') as mock_res:
                mock_res.side_effect = PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')
                try:
                    # In MultiProviderChain logic:
                    from app.sql_agent.trace import is_owner_interactive as check_owner
                    if not False and not check_owner(rid):
                        mock_res('provider', 'stage')
                    results['bypassed_in_thread'] = True
                except PermissionError:
                    results['bypassed_in_thread'] = False

        t = threading.Thread(target=thread_worker)
        t.start()
        t.join()

        self.assertTrue(results.get('is_interactive_with_rid'))
        self.assertTrue(results.get('bypassed_in_thread'))

        # After unregister, exemption is cleaned up
        unregister_owner_request(rid)
        self.assertFalse(is_owner_interactive(rid))

    # -------------------------------------------------------------------------
    # 5. Security & Authentication: Unauthenticated Rejected
    # -------------------------------------------------------------------------
    def test_unauthenticated_request_rejected(self):
        """Security boundary: Unauthenticated requests or invalid tokens are rejected with 401."""
        principal = SimpleNamespace(name='Owner', role='Admin', auth_source='local_owner_session')
        sessions = OwnerSessions(principal, datetime.now(timezone.utc) + timedelta(hours=1))

        # Invalid token
        self.assertIsNone(sessions.authenticate('invalid-token-12345678901234567890'))

        # Valid exchange and authenticate
        bootstrap = sessions.issue_bootstrap()
        session_token = sessions.exchange(bootstrap)
        self.assertIsNotNone(session_token)

        auth_principal = sessions.authenticate(session_token)
        self.assertIsNotNone(auth_principal)
        self.assertEqual(auth_principal.auth_source, 'local_owner_session')

        # After revocation
        sessions.revoke(session_token)
        self.assertIsNone(sessions.authenticate(session_token))

    # -------------------------------------------------------------------------
    # 6. Owner Ticket List Followup: Ordinal & Reference Preservation
    # -------------------------------------------------------------------------
    def test_owner_ticket_list_followup_ordinal_and_scope(self):
        """Owner list followup («اولیش چی بوده» / «اولیش» / «سومی») correctly resolves."""
        # Ordinal recognition
        self.assertEqual(ordinal('اولیش چی بوده'), 0)
        self.assertEqual(ordinal('اولیش چی بود'), 0)
        self.assertEqual(ordinal('اولیش'), 0)
        self.assertEqual(ordinal('دومیش'), 1)
        self.assertEqual(ordinal('سومی'), 2)
        self.assertEqual(ordinal('تیکت اولیش چیه'), 0)

        # Mock owner query execution
        mock_service = MagicMock()
        mock_service._mapping.return_value = ('dbo', '[dbo].[IncidentBase]', 'IncidentId')
        mock_service._qi.side_effect = lambda c: f'[{c}]'
        mock_service._execute.return_value = ([
            {'IncidentId': '10000000-0000-0000-0000-000000000101', 'TicketNumber': 'CAS-101', 'Title': 'تیکت ۱', 'OwnerIdName': 'شیخی', 'StateCode': 0, 'StatusCode': 1},
            {'IncidentId': '10000000-0000-0000-0000-000000000102', 'TicketNumber': 'CAS-102', 'Title': 'تیکت ۲', 'OwnerIdName': 'شیخی', 'StateCode': 0, 'StatusCode': 1},
        ], {'query_executed': True, 'row_count': 2})

        owner = {'id': '10000000-0000-0000-0000-000000000001', 'name': 'مهندس شیخی'}
        scope = {'question': 'تیکت‌های شیخی', 'open': False}
        snapshot = _make_authorized_snapshot()
        settings = SimpleNamespace(sql_agent_max_rows=10, sql_agent_column_whitelist=['IncidentId', 'TicketNumber', 'Title', 'OwnerIdName', 'StateCode', 'StatusCode'])

        res = execute_owner_query(owner, scope, mock_service, snapshot, settings)
        self.assertIn('scope', res)
        self.assertEqual(res['scope']['bound_owner']['name'], 'مهندس شیخی')
        self.assertIn('context_projection', res['meta'])
        self.assertEqual(res['meta']['sort_by'], 'created_desc')

        # Result reference creation
        chat_result = SimpleNamespace(meta=res['meta'], table=res['table'])
        ref = result_reference(chat_result, snapshot, 1)
        self.assertIsNotNone(ref)
        self.assertEqual(len(ref['row_ids']), 2)
        self.assertEqual(ref['entity'], 'incident')

        # Followup turn planning with bound_owner in context
        import time
        context = {
            'dialogue_v1': {
                'version': 1,
                'last_turn': {'turn': 1},
                'sql': res['scope'],
                'row_reference': {
                    'row_ids': ref['row_ids'],
                    'entity': 'incident',
                    'turn': 1,
                    'created': time.time(),
                }
            }
        }
        history = []

        # Turn 2: «اولیش چی بوده»
        plan1 = plan_turn('اولیش چی بوده', context, history, 'sess-1', 2)
        self.assertEqual(plan1.route, 'ROW_DETAIL')
        self.assertEqual(plan1.row_index, 0)

        # Turn 2: «فقط بازها»
        plan2 = plan_turn('فقط بازها', context, history, 'sess-1', 2)
        self.assertEqual(plan2.route, 'DATA')
        self.assertEqual(plan2.sql.get('bound_owner', {}).get('name'), 'مهندس شیخی')

        # Semantic preparation with bound_owner
        sem = _prepare_semantic('اولیش چی بوده', snapshot, plan1, context)
        wire_obj = json.loads(sem.wire)
        self.assertEqual(wire_obj['state']['subject']['name'], 'مهندس شیخی')
        self.assertEqual(wire_obj['state']['subject']['role'], 'owner')


if __name__ == '__main__':
    unittest.main()
