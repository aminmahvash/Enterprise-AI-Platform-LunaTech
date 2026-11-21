"""Cancellation ownership and prepared-read admission, entirely offline.

Real auth/allowlist, stream registration, service wrappers, prepared builders,
catalog grants, AST validator and executor run here. Identities and the driver
are synthetic; providers are forbidden. An admitted read may finish after
cancellation, but no subsequent read may start.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_incident_status_templates as support
from test_incident_count_chat_acceptance import isolation

import json
import unittest
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from app.core import auth
from app.schemas.chat import ChatRequest
from app.sql_agent.trace import _measurement


class CancelOwnership(unittest.TestCase):
    def setUp(self):
        self.a = auth.Principal('cancel_a', 'cancel_org', 'offline_fixture')
        self.b = auth.Principal('cancel_b', 'cancel_org', 'offline_fixture')
        self.c = auth.Principal('cancel_a', 'other_org', 'offline_fixture')
        self.d = auth.Principal('cancel_d', 'other_org', 'offline_fixture')
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
        self.settings = isolation.settings.model_copy(update={
            'pilot_dynamic_local_models': False, 'pilot_allowed_models': 'ModelA:1',
            'pilot_dev_stub_auth': False,
            'pilot_allowlist_json': json.dumps({p.pair_key(): expiry for p in (self.a, self.b, self.c, self.d)}),
        })
        self.store = isolation.SessionStore()
        self.service = SimpleNamespace(session_store=self.store,
            ask=Mock(side_effect=AssertionError('No data/model work expected')),
            stream_ask=Mock(side_effect=AssertionError('No data/model work expected')))
        self.container = SimpleNamespace(chat_service=self.service)
        self.current = self.a
        self.app = isolation.FastAPI()
        self.app.include_router(isolation.api.router, prefix='/api')
        self.app.dependency_overrides[isolation.api.get_container] = lambda: self.container
        self.app.dependency_overrides[isolation.api.get_settings] = lambda: self.settings
        self.app.dependency_overrides[auth.get_settings] = lambda: self.settings
        # Synthetic authentication only: the REAL allowlist still runs.
        self.app.dependency_overrides[auth.get_current_principal] = lambda: self.current
        self.client = isolation.TestClient(self.app)
        self.addCleanup(self.client.close)

    def reserve(self, rid, principal=None):
        # Actual production registration callsite; do not iterate/start a worker.
        response = isolation.api.chat_stream(ChatRequest(question='سلام',
            provider_mode='local', model='ModelA:1', request_id=rid),
            principal=principal or self.a, container=self.container, settings=self.settings)
        self.assertEqual(response.status_code, 200)
        entry = isolation.api._ACTIVE_STREAMS[rid]
        self.addCleanup(isolation.api._settle_run, rid, entry['owner'], entry['slot'])
        return entry

    def cancel(self, rid):
        return self.client.post(f'/api/chat/stream/{rid}/cancel')

    def assert_no_work(self):
        self.service.ask.assert_not_called()
        self.service.stream_ask.assert_not_called()

    def check_foreign(self, principal):
        rid = 'cancel-foreign'
        entry = self.reserve(rid)
        self.current = principal
        response = self.cancel(rid)
        self.assertFalse(entry['event'].is_set(), 'Non-owner changed the cancellation Event')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'cancelled': False, 'request_id': rid})
        # Compare the same ID after settlement; no request-existence oracle.
        isolation.api._settle_run(rid, entry['owner'], entry['slot'])
        missing = self.cancel(rid)
        self.assertEqual((response.status_code, response.json()), (missing.status_code, missing.json()))
        self.assert_no_work()

    def test_same_org_other_user_cannot_cancel(self):
        self.check_foreign(self.b)

    def test_same_user_other_org_cannot_cancel(self):
        self.check_foreign(self.c)

    def test_other_user_other_org_cannot_cancel(self):
        self.check_foreign(self.d)

    def test_owner_can_cancel_repeatedly(self):
        entry = self.reserve('cancel-owner')
        for _ in range(2):
            response = self.cancel('cancel-owner')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'cancelled': True, 'request_id': 'cancel-owner'})
            self.assertTrue(entry['event'].is_set())
        self.assertFalse(entry['slot'].released)
        self.assert_no_work()

    def test_missing_request_keeps_existing_api_contract(self):
        response = self.cancel('cancel-missing')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'cancelled': False, 'request_id': 'cancel-missing'})

    def test_untrusted_client_identity_cannot_cancel(self):
        entry = self.reserve('cancel-untrusted')
        self.app.dependency_overrides.pop(auth.get_current_principal)
        response = self.client.post('/api/chat/stream/cancel-untrusted/cancel',
            headers={'X-User-Id': self.a.user_id, 'X-Organization-Id': self.a.organization_id,
                     'Authorization': 'Bearer SYNTHETIC_INVALID'})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(entry['event'].is_set())
        self.assert_no_work()

    def test_foreign_session_denied_normal_and_sse(self):
        session = '11111111-1111-4111-8111-111111111111'
        self.store.bind_session(session, self.a.organization_id, self.a.user_id)
        self.current = self.b
        for path in ('/api/chat', '/api/chat/stream'):
            with self.subTest(path=path):
                response = self.client.post(path, json={'question': 'سلام', 'provider_mode': 'local',
                    'model': 'ModelA:1', 'session_id': session})
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.store.get_owner(session), (self.a.organization_id, self.a.user_id))
        self.assert_no_work()

    def test_duplicate_id_preserves_original_owner_event_and_lease(self):
        entry = self.reserve('cancel-duplicate')
        with self.assertRaises(isolation.api.HTTPException) as caught:
            self.reserve('cancel-duplicate', self.b)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIs(isolation.api._ACTIVE_STREAMS['cancel-duplicate'], entry)
        self.assertFalse(entry['event'].is_set())
        self.assertFalse(entry['slot'].released)

    def test_rejected_or_failed_model_preflight_releases_reservation(self):
        for error in (isolation.api.ProviderPolicyViolation('SYNTHETIC_POLICY_REJECTED'),
                      RuntimeError('SYNTHETIC_POLICY_FAILURE')):
            with self.subTest(error=type(error).__name__):
                rid = 'cancel-policy-rejected'
                with patch.object(isolation.api, 'validate_provider_request', side_effect=error):
                    with self.assertRaises((isolation.api.HTTPException, RuntimeError)):
                        isolation.api.chat_stream(ChatRequest(question='سلام', provider_mode='local',
                            model='ModelA:1', request_id=rid), principal=self.a,
                            container=self.container, settings=self.settings)
                self.assertNotIn(rid, isolation.api._ACTIVE_STREAMS)
                # Both ID reuse and admission must work after failed preflight.
                entry = self.reserve(rid)
                self.assertFalse(entry['slot'].released)
                self.assertTrue(isolation.api._settle_run(rid, entry['owner'], entry['slot']))
        self.assert_no_work()

    def test_stale_cleanup_cannot_settle_reused_id(self):
        rid = 'cancel-reused'
        old = self.reserve(rid)
        self.assertTrue(isolation.api._settle_run(rid, old['owner'], old['slot']))
        new = self.reserve(rid, self.b)
        self.assertFalse(isolation.api._claim_run(rid, old['owner']))
        self.assertFalse(isolation.api._settle_run(rid, old['owner'], old['slot']))
        self.assertIs(isolation.api._ACTIVE_STREAMS[rid], new)
        self.assertFalse(new['slot'].released)
        self.assertFalse(new['event'].is_set())
        self.current = self.a
        self.assertFalse(self.cancel(rid).json()['cancelled'])
        self.assertFalse(new['event'].is_set())
        self.current = self.b
        self.assertTrue(self.cancel(rid).json()['cancelled'])
        self.assertTrue(new['event'].is_set())

    def test_concurrent_foreign_cancel_and_cleanup_are_isolated(self):
        a = self.reserve('cancel-parallel-a', self.a)
        b = self.reserve('cancel-parallel-b', self.b)
        barrier = Barrier(2)
        def foreign_cancel():
            barrier.wait(timeout=5)
            return isolation.api.cancel_chat_stream('cancel-parallel-a', principal=self.b)
        def settle_other():
            barrier.wait(timeout=5)
            return isolation.api._settle_run('cancel-parallel-b', b['owner'], b['slot'])
        with ThreadPoolExecutor(max_workers=2) as pool:
            f = pool.submit(foreign_cancel)
            g = pool.submit(settle_other)
            self.assertFalse(f.result(timeout=5)['cancelled'])
            self.assertTrue(g.result(timeout=5))
        self.assertFalse(a['event'].is_set())
        self.assertFalse(a['slot'].released)
        self.assertIs(isolation.api._ACTIVE_STREAMS['cancel-parallel-a'], a)
        self.assertTrue(isolation.api.cancel_chat_stream('cancel-parallel-a', principal=self.a)['cancelled'])
        self.assertTrue(a['event'].is_set())
        self.assertTrue(b['slot'].released)
        self.assertFalse(b['event'].is_set())


class PreparedCancellation(unittest.TestCase):
    def setUp(self):
        self.fixture = support.IncidentStatusTemplates('test_natural_status_summary_normal_and_sse')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def ask(self, stream, cancel, rid='cancel-prepared', question='وضعیت تیکت‌ها چطوره؟'):
        session_id = str(uuid4())
        kwargs = dict(principal=self.fixture.principal, provider_mode='local',
            model_override='ModelA:1', request_id=rid, session_id=session_id,
            date_filter='all', cancel_event=cancel)
        if stream:
            events = list(self.fixture.service.stream_ask(question, **kwargs))
            self.assertEqual(events[-1]['type'], 'done')
            self.assertEqual(sum(e['type'] == 'done' for e in events), 1)
            self.assertTrue(events[-1]['cancelled'])
            self.assertFalse(any(e['type'] in ('chunk', 'token') and e.get('content') for e in events))
            self.assertFalse(any((e.get('table') or {}).get('rows') for e in events))
            status = events[-1].get('status')
            if status is None:
                # Existing early-cancel transport contract has a boolean and
                # reason instead of a status string; do not change that API.
                meta = next(e for e in events if e['type'] == 'meta')
                self.assertEqual(meta['meta']['reason'], 'cancelled_before_start')
                status = 'cancelled'
        else:
            result = self.fixture.service.ask(question, **kwargs)
            status = result.meta['status']
            self.assertEqual(result.kind, 'cancelled')
            self.assertEqual(result.answer, '')
            self.assertFalse(getattr(result, 'table', None))
        self.assertEqual(status, 'cancelled')
        self.assertEqual(self.fixture.service.session_store.get(session_id), [])
        self.fixture.assert_no_model()
        return status

    def cancel_after_read(self, index, cancel, malformed=False):
        original = self.fixture.db.exec_readonly
        def driver(*args, **kwargs):
            result = original(*args, **kwargs)
            if len(self.fixture.calls) == index:
                cancel.set()
                if malformed:
                    return {'rows': [], 'columns': [], 'truncated': True}
            return result
        self.fixture.db.exec_readonly = driver

    def test_cancel_during_metadata_stops_summary_normal_and_sse(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                self.fixture.db.exec_readonly = original
                cancel = Event()
                self.cancel_after_read(1, cancel)
                self.ask(stream, cancel)
                self.assertEqual(len(self.fixture.calls), 1, 'New read after metadata cancellation')
                self.assertIn('StringMapBase', self.fixture.calls[0][0])

    def test_cancel_during_metadata_stops_active_count_normal_and_sse(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                self.fixture.db.exec_readonly = original
                cancel = Event()
                self.cancel_after_read(1, cancel)
                self.ask(stream, cancel, question='چند تیکت فعال داریم؟')
                self.assertEqual(len(self.fixture.calls), 1)

    def test_cancel_before_first_read_creates_zero_reads_normal_and_sse(self):
        cancel = Event(); cancel.set()
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.ask(stream, cancel)
                self.assertEqual(self.fixture.calls, [])

    def test_cancel_during_group_read_does_not_start_total_normal_and_sse(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                self.fixture.db.exec_readonly = original
                cancel = Event()
                self.cancel_after_read(2, cancel)
                self.ask(stream, cancel)
                self.assertEqual(len(self.fixture.calls), 2)
                self.assertIn('GROUP BY', self.fixture.calls[-1][0])

    def test_cancel_during_validation_prevents_executor_normal_and_sse(self):
        from app.sql_agent import validator
        original = validator.validate_and_bound
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                cancel = Event()
                def validate(*args, **kwargs):
                    bounded = original(*args, **kwargs)
                    cancel.set()
                    return bounded
                with patch.object(validator, 'validate_and_bound', side_effect=validate):
                    self.ask(stream, cancel)
                self.assertEqual(self.fixture.calls, [])

    def test_cancel_is_not_overridden_by_incomplete_metadata_normal_and_sse(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                self.fixture.db.exec_readonly = original
                cancel = Event()
                self.cancel_after_read(1, cancel, malformed=True)
                self.ask(stream, cancel)
                self.assertEqual(len(self.fixture.calls), 1)

    def test_inflight_read_finishes_but_no_next_read_starts(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                entered, release, cancel = Event(), Event(), Event()
                def driver(*args, **kwargs):
                    result = original(*args, **kwargs)
                    entered.set()
                    if not release.wait(timeout=5):
                        raise AssertionError('Fixture read was not released')
                    return result
                self.fixture.db.exec_readonly = driver
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(self.ask, stream, cancel)
                    try:
                        self.assertTrue(entered.wait(timeout=5))
                        cancel.set()
                        self.assertFalse(future.done(), 'Event is not a forced driver abort')
                    finally:
                        release.set()
                    future.result(timeout=5)
                self.assertEqual(len(self.fixture.calls), 1)
                self.assertEqual(self.fixture.calls[0][3], self.fixture.settings.sql_agent_timeout)

    def test_parallel_prepared_cancellation_does_not_cancel_other_request(self):
        original = self.fixture.db.exec_readonly
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.fixture.calls.clear()
                counts = {'cancel-isolated-a': 0, 'cancel-isolated-b': 0}
                cancel = Event()
                def driver(*args, **kwargs):
                    rid = _measurement.get()['request_id']
                    result = original(*args, **kwargs)
                    with self.fixture.lock:
                        counts[rid] += 1
                    if rid == 'cancel-isolated-a' and counts[rid] == 1:
                        cancel.set()
                    return result
                self.fixture.db.exec_readonly = driver
                def unaffected():
                    kwargs = dict(principal=self.fixture.principal, provider_mode='local',
                        model_override='ModelA:1', request_id='cancel-isolated-b', date_filter='all', cancel_event=Event())
                    if stream:
                        events = list(self.fixture.service.stream_ask('وضعیت تیکت‌ها چطوره؟', **kwargs))
                        return events[-1]['status']
                    return self.fixture.service.ask('وضعیت تیکت‌ها چطوره؟', **kwargs).meta['status']
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a = pool.submit(self.ask, stream, cancel, 'cancel-isolated-a')
                    b = pool.submit(unaffected)
                    self.assertEqual(a.result(timeout=10), 'cancelled')
                    self.assertEqual(b.result(timeout=10), 'done')
                self.assertEqual(counts, {'cancel-isolated-a': 1, 'cancel-isolated-b': 3})
        self.fixture.assert_no_model()

    def test_http_sse_terminal_cancelled_without_success_history(self):
        rid = 'cancel-http-sse'
        original = self.fixture.db.exec_readonly
        def driver(*args, **kwargs):
            result = original(*args, **kwargs)
            if len(self.fixture.calls) == 1:
                isolation.api._ACTIVE_STREAMS[rid]['event'].set()
            return result
        self.fixture.db.exec_readonly = driver
        result, text, terminal = self.fixture.ask(True, 'وضعیت تیکت‌ها چطوره؟', rid)
        self.assertEqual(terminal['status'], 'cancelled')
        self.assertTrue(terminal['cancelled'])
        self.assertEqual(text, '')
        self.assertEqual(len(self.fixture.calls), 1)
        self.assertFalse((result.get('table') or {}).get('rows'))
        self.assertFalse(self.fixture.service.session_store.get(result['session_id']))
        self.assertNotIn(rid, isolation.api._ACTIVE_STREAMS)
        self.fixture.assert_no_model()

    def test_http_cancel_during_model_preflight_starts_no_prepared_read(self):
        # A browser can press Stop while the existing inventory policy is
        # checking the selected model. Authenticated ownership must already
        # be registered then; no tombstone or client identity is trusted.
        @dataclass(frozen=True)
        class Operator(auth.Principal):
            sql_grant: object = None
            week_start: int = 5
        previous = self.fixture.principal
        self.fixture.principal = Operator(previous.user_id, previous.organization_id,
                                          'offline_fixture', previous.sql_grant)
        rid = 'cancel-during-policy'
        entered, release = Event(), Event()
        original = isolation.api.validate_provider_request
        def policy(*args, **kwargs):
            original(*args, **kwargs)
            entered.set()
            if not release.wait(timeout=5):
                raise AssertionError('Policy fixture was not released')
        payload = {'question':'وضعیت تیکت‌ها چطوره؟', 'provider_mode':'local',
                   'model':'ModelA:1', 'date_filter':'all', 'request_id':rid}
        with patch.object(isolation.api, 'validate_provider_request', side_effect=policy):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(self.fixture.client.post, '/api/chat/stream', json=payload)
                try:
                    self.assertTrue(entered.wait(timeout=5))
                    cancelled = self.fixture.client.post(f'/api/chat/stream/{rid}/cancel')
                finally:
                    release.set()
                response = future.result(timeout=10)
        self.assertEqual(cancelled.status_code, 200)
        self.assertTrue(cancelled.json()['cancelled'], 'Preflight cancellation was lost')
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertEqual(events[-1]['type'], 'done')
        self.assertTrue(events[-1]['cancelled'])
        self.assertFalse(any(e.get('status') == 'done' for e in events))
        self.assertFalse(any(e.get('content') for e in events))
        self.assertEqual(self.fixture.calls, [])
        meta = next(e for e in events if e['type'] == 'meta')
        self.assertEqual(self.fixture.service.session_store.get(meta['session_id']), [])
        self.assertNotIn(rid, isolation.api._ACTIVE_STREAMS)
        self.fixture.assert_no_model()


if __name__ == '__main__':
    unittest.main(verbosity=2)
