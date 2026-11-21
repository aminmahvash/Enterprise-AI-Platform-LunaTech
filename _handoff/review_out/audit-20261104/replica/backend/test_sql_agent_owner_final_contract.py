"""Final owner contract: real API authorization and local date-scope dispatch.

The trusted identity override below simulates an upstream adapter in isolation;
it does not prove that a deployed adapter or owner login exists.
"""
import json
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4
import test_sql_agent_owner_company as company
from app.core.auth import Principal, get_current_principal, get_authorized_principal


class OwnerDateScope(unittest.TestCase):
    setUp = company.OwnerCompany.setUp
    ask = company.OwnerCompany.ask
    execute = company.OwnerCompany.execute

    def test_other_relative_ranges_stop_outside_scope_in_both_transports(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        for question in ('تیکتهای این ماه', 'فرصتهای این ماه', 'تیکتهای هفته پیش',
                         'تیکتهای سه روز اخیر', 'تیکتهای فردا', 'تیکتهای امروز و دیروز'):
            answers = []
            for stream in (False, True):
                with self.subTest(question=question, stream=stream):
                    self.calls.clear()
                    result, answer, terminal = self.ask(stream, question)
                    answers.append(answer)
                    self.assertEqual(result['meta']['status'], 'unsupported', result)
                    self.assertEqual(result['meta']['reason'], 'owner_date_scope_unsupported')
                    self.assertEqual(self.calls, [])
                    self.provider.assert_not_called(); self.agent.answer.assert_not_called()
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual([m['role'] for m in history], ['user', 'assistant'])
                    self.assertEqual(history[-1]['content'], answer)
                    self.assertEqual(history[-1]['meta']['status'], 'unsupported')
                    if terminal: self.assertEqual(terminal['status'], 'unsupported')
            self.assertEqual(answers[0], answers[1])

    def test_today_yesterday_stay_blocked_on_source_basis_not_business_timezone(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        for question in ('تیکتهای امروز', 'تیکتهای دیروز'):
            for stream in (False, True):
                self.calls.clear()
                result, answer, terminal = self.ask(stream, question)
                self.assertEqual(result['meta']['status'], 'clarify', result)
                self.assertEqual(result['meta']['reason'], 'date_configuration_unverified')
                self.assertEqual(self.calls, [])
                self.provider.assert_not_called(); self.agent.answer.assert_not_called()

    def test_panel_other_presets_stop_before_source_resolution_or_sql(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        for stream in (False, True):
            self.calls.clear()
            response = self.client.post('/api/chat/stream' if stream else '/api/chat', json={
                'question':'تیکتهای باز', 'provider_mode':'local', 'model':'ModelA:1', 'date_filter':'30d'})
            self.assertEqual(response.status_code, 200, response.text)
            events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith('data: ')] if stream else []
            result = next(e for e in events if e['type']=='meta') if stream else response.json()
            self.assertEqual(result['meta']['status'], 'unsupported')
            self.assertEqual(result['meta']['reason'], 'owner_date_scope_unsupported')
            if events:self.assertEqual(events[-1]['status'], 'unsupported')
            self.assertEqual(self.calls, [])
            self.provider.assert_not_called(); self.agent.answer.assert_not_called()

    def test_date_word_in_explicit_company_literal_remains_a_name(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        from test_incident_customer_count_contract import ACCOUNT
        self.db_fixture.execute('UPDATE dbo.Account SET Name=? WHERE AccountId=?', ('دیروز', ACCOUNT))
        for stream in (False, True):
            self.calls.clear()
            result, answer, terminal = self.ask(stream, 'تعداد تیکتهای باز شرکت «دیروز»')
            self.assertEqual(result['meta']['status'], 'done', result)
            self.assertEqual(len(self.calls), 2)
            self.assertEqual(self.calls[0][1], ['دیروز'])
            self.provider.assert_not_called(); self.agent.answer.assert_not_called()

    def test_general_synthetic_greeting_uses_one_final_history_pair(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        for question in ('سلام', 'حالت چطوره؟', 'چه کارهایی می توانی انجام بدهی؟'):
            for stream in (False, True):
                with self.subTest(question=question, stream=stream):
                    self.calls.clear()
                    result, answer, terminal = self.ask(stream, question)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(result['meta']['route'], 'GENERAL')
                    self.assertEqual(self.calls, [])
                    self.provider.assert_not_called(); self.agent.answer.assert_not_called()
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual([m['role'] for m in history], ['user','assistant'])
                    self.assertEqual(history[-1]['content'], answer)
                    self.assertEqual(history[-1].get('meta',{}).get('status'), 'done')
                    if terminal:self.assertEqual(terminal['status'], 'done')

    def test_general_store_failure_is_explicit_and_atomic(self):
        self.principal.auth_source = 'explicit_owner_single_operator'
        original = self.service._sessions.append
        def broken(session_id, role, content, **kwargs):
            original(session_id, role, content, **kwargs)
            if role == 'assistant': raise RuntimeError('SYNTHETIC_STORAGE_FAILURE')
        for stream in (False, True):
            with patch.object(self.service._sessions, 'append', side_effect=broken):
                result, answer, terminal = self.ask(stream, 'سلام')
            self.assertEqual(result['meta']['status'], 'pipeline_failed', result)
            self.assertEqual(result['meta']['code'], 'HISTORY_WRITE_FAILED')
            self.assertEqual(self.service._sessions.get(result['session_id']), [])
            self.assertNotIn('SYNTHETIC_STORAGE_FAILURE', answer)
            self.assertEqual(self.calls, [])
            self.provider.assert_not_called(); self.agent.answer.assert_not_called()
            if terminal:self.assertEqual(terminal['status'], 'pipeline_failed')


class AuthorizationBoundary(unittest.TestCase):
    ask = company.OwnerCompany.ask
    execute = company.OwnerCompany.execute

    def setUp(self):
        company.OwnerCompany.setUp(self)
        self.app.dependency_overrides.pop(get_authorized_principal)
        self.settings.pilot_dev_stub_auth = False
        @dataclass(frozen=True)
        class Trusted(Principal):
            sql_grant: object = None
            week_start: int = 5
        self.owner = Trusted('owner-fixture', 'org-fixture', 'explicit_owner_single_operator', self.principal.sql_grant)
        self.settings.pilot_allowlist_json = json.dumps({self.owner.pair_key():
            (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()})
        self.read_history = Mock(wraps=self.service._sessions.get)
        self.service._sessions.get = self.read_history

    def denied(self, code, headers=None, session_id=None):
        for path in ('/api/chat', '/api/chat/stream'):
            self.calls.clear(); self.read_history.reset_mock()
            response = self.client.post(path, headers=headers or {}, json={
                'question':'تیکتهای باز', 'provider_mode':'local', 'model':'ModelA:1',
                'date_filter':'all', **({'session_id':session_id} if session_id else {})})
            self.assertEqual(response.status_code, code, response.text)
            self.assertEqual(self.calls, [])
            self.provider.assert_not_called(); self.agent.answer.assert_not_called()
            self.read_history.assert_not_called()

    def test_missing_fake_token_and_client_identity_cannot_authenticate(self):
        for headers in ({}, {'Authorization':'Bearer synthetic-invalid'},
                        {'X-User-Id':'owner-fixture', 'X-Organization-Id':'org-fixture'}):
            with self.subTest(headers=list(headers)): self.denied(401, headers)

    def test_trusted_nonowner_is_forbidden_before_session_history(self):
        self.app.dependency_overrides[get_current_principal] = lambda: Principal('other-fixture','org-fixture')
        sid = str(uuid4())
        self.service._sessions.bind_session(sid, self.owner.organization_id, self.owner.user_id)
        self.denied(403, session_id=sid)

    def test_missing_allowlist_fails_closed_even_for_trusted_identity(self):
        self.app.dependency_overrides[get_current_principal] = lambda: self.owner
        self.settings.pilot_allowlist_json = ''
        self.denied(403)

    def test_trusted_owner_passes_gate_and_foreign_session_still_denied(self):
        self.app.dependency_overrides[get_current_principal] = lambda: self.owner
        sid = str(uuid4())
        self.service._sessions.bind_session(sid, 'org-fixture', 'other-fixture')
        self.denied(404, session_id=sid)
        for stream in (False, True):
            self.calls.clear()
            result, answer, terminal = self.ask(stream, 'تیکت TKT-0001 را ببند')
            self.assertEqual(result['meta']['status'], 'unsupported', result)
            self.assertEqual(result['meta']['reason'], 'write_intent')
            self.assertEqual(self.calls, [])
            history = self.service._sessions.get(result['session_id'])
            self.assertEqual([m['role'] for m in history], ['user','assistant'])
            self.assertEqual(history[-1]['content'], answer)


if __name__ == '__main__': unittest.main()
