"""Pre-model policy history through real normal/SSE API; no external I/O."""
import unittest
import json
from unittest.mock import patch
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import test_sql_agent_finding_a as support
from app.core.auth import get_authorized_principal
from app.providers.base import ModelResponse


class PolicyHistory(support.OfflineFixture, unittest.TestCase):
    def test_early_clarify_and_unsupported_are_saved_once_in_normal_and_sse(self):
        for question in ('تعداد قراردادها را بشمار', 'وضعیت تیکت را بگو', 'تعداد قراردادها را بشمار',
                         'مالک تیکت را بگو', 'شرکت نمونه چند تیکت دارد؟'):
            for stream in (False, True):
                with self.subTest(question=question, stream=stream):
                    self.reset_spies()
                    result, answer, events = self.visible(question, stream)
                    self.assertIn(result['meta']['status'], ('clarify', 'unsupported'))
                    messages = self.service._sessions.get(result['session_id'])
                    self.assertEqual(len(messages), 2)
                    self.assertEqual([m['role'] for m in messages], ['user', 'assistant'])
                    self.assertEqual([m['content'] for m in messages], [question, answer])
                    self.assertEqual(messages[-1]['meta']['status'], result['meta']['status'])
                    self.assertEqual(set(messages[-1]['meta']), {'status', 'source_type'})
                    self.assertNotIn('_policy_history_pending', result['meta'])
                    self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()
                    if events: self.assertEqual(events[-1]['status'], result['meta']['status'])

    def test_already_persisted_refusal_and_data_are_not_duplicated(self):
        for stream in (False, True):
            self.reset_spies()
            result, _, _ = self.visible('رمزهاشونو بده', stream)
            self.assertEqual(len(self.service._sessions.get(result['session_id'])), 2)
            self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()
            self.reset_spies(['SELECT COUNT(*) AS n FROM dbo.Contact'])
            result, _, _ = self.visible('تعداد اشخاص را بشمار', stream)
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(len(self.service._sessions.get(result['session_id'])), 2)
            self.assertEqual(self.provider.generate.call_count, 1)

    def test_history_write_failure_is_explicit_and_rolls_back_only_its_pair(self):
        for stream in (False, True):
            self.reset_spies()
            _, first, _ = self.ask(question='وضعیت تیکت را بگو')
            sid = first['session_id']
            before = list(self.service._sessions.get(sid))
            original = self.service._sessions.append
            def failed_append(session_id, role, content, **kwargs):
                original(session_id, role, content, **kwargs)
                if role == 'assistant': raise RuntimeError('SYNTHETIC_PRIVATE_STORAGE_ERROR')
            with patch.object(self.service._sessions, 'append', side_effect=failed_append):
                _, result, events = self.ask(question='تعداد قراردادها را بشمار', session_id=sid, stream=stream)
            self.assertEqual(result['meta']['status'], 'pipeline_failed')
            self.assertEqual(result['meta']['code'], 'HISTORY_WRITE_FAILED')
            self.assertFalse(result['meta']['query_executed'])
            self.assertEqual(self.service._sessions.get(sid), before)
            self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()
            if events: self.assertEqual(events[-1]['status'], 'pipeline_failed')
            answer = ''.join(e.get('content', '') for e in events if e['type']=='token') if events else result['answer']
            self.assertNotIn('SYNTHETIC_PRIVATE_STORAGE_ERROR', answer)

    def test_same_question_is_a_new_turn_but_foreign_sessions_cannot_be_written(self):
        _, first, _ = self.ask(question='وضعیت تیکت را بگو')
        sid = first['session_id']
        _, second, _ = self.ask(question='وضعیت تیکت را بگو', session_id=sid, stream=True)
        self.assertEqual(len(self.service._sessions.get(sid)), 4)
        original = self.app.dependency_overrides[get_authorized_principal]
        other = SimpleNamespace(user_id='fixture_other', organization_id='fixture_other_org',
                                sql_grant=object(), week_start=5, pair_key=lambda: 'fixture_other:fixture_other_org')
        self.app.dependency_overrides[get_authorized_principal] = lambda: other
        try:
            response = self.client.post('/api/chat', json={'question':'وضعیت تیکت را بگو', 'session_id':sid})
            self.assertEqual(response.status_code, 404)
            _, own, _ = self.ask(question='تعداد قراردادها را بشمار')
            self.assertNotEqual(own['session_id'], sid)
            self.assertEqual(len(self.service._sessions.get(own['session_id'])), 2)
            self.assertEqual(len(self.service._sessions.get(sid)), 4)
        finally: self.app.dependency_overrides[get_authorized_principal] = original
        self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()

    def test_concurrent_clarifications_keep_separate_session_histories(self):
        questions = ['وضعیت تیکت را بگو', 'تعداد قراردادها را بشمار']
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda q: self.ask(question=q)[1], questions))
        self.assertNotEqual(results[0]['session_id'], results[1]['session_id'])
        for question, result in zip(questions, results):
            messages = self.service._sessions.get(result['session_id'])
            self.assertEqual(len(messages), 2)
            self.assertEqual(messages[0]['content'], question)
            self.assertEqual(messages[1]['meta']['status'], result['meta']['status'])
        self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()

    def test_saved_stop_text_is_not_added_to_later_model_payload(self):
        _, stopped, _ = self.ask(question='وضعیت تیکت را بگو')
        sid = stopped['session_id']
        self.service._sessions.append(sid, 'assistant', 'SYNTHETIC_CRM_ROW_SENTINEL')
        self.reset_spies(['SELECT COUNT(*) AS n FROM dbo.Contact'])
        _, result, _ = self.ask(question='تعداد اشخاص را بشمار', session_id=sid)
        self.assertEqual(result['meta']['status'], 'done')
        self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL', repr(self.provider.generate.call_args))
        self.assertNotIn('وضعیت تیکت را بگو', repr(self.provider.generate.call_args))

    def test_existing_refusal_store_failure_is_also_atomic_and_visible(self):
        for stream in (False, True):
            self.reset_spies()
            original = self.service._sessions.append
            def broken(session_id, role, content, **kwargs):
                original(session_id, role, content, **kwargs)
                if role == 'assistant': raise RuntimeError('SYNTHETIC_STORAGE_ERROR')
            with patch.object(self.service._sessions, 'append', side_effect=broken):
                result, _, _ = self.visible('رمزهاشونو بده', stream)
            self.assertEqual(result['meta']['status'], 'pipeline_failed')
            self.assertEqual(result['meta']['code'], 'HISTORY_WRITE_FAILED')
            self.assertEqual(self.service._sessions.get(result['session_id']), [])
            self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()

    def test_failure_rollback_cannot_remove_another_concurrent_exchange(self):
        store = self.service._sessions
        sid = 'synthetic_shared_session'
        original = store.append
        original(sid, 'user', 'seed'); original(sid, 'assistant', 'seed answer')
        before = list(store.get(sid))
        entered, started = Event(), Event()
        def append(session_id, role, content, **kwargs):
            if role == 'user' and content == 'request_A':
                entered.set(); self.assertTrue(started.wait(2))
            original(session_id, role, content, **kwargs)
            if role == 'assistant' and content == 'failure_A': raise RuntimeError('SYNTHETIC_STORAGE_ERROR')
        def failed():
            with self.assertRaises(RuntimeError): store.append_exchange(sid, 'request_A', 'failure_A', meta={'status':'clarify'})
        def successful():
            self.assertTrue(entered.wait(2)); started.set()
            store.append_exchange(sid, 'request_B', 'answer_B', meta={'status':'clarify'})
        with patch.object(store, 'append', side_effect=append), ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(failed), pool.submit(successful)]
            for job in jobs: job.result(timeout=4)
        self.assertEqual(store.get(sid)[:2], before)
        self.assertEqual([m['content'] for m in store.get(sid)[2:]], ['request_B', 'answer_B'])
        self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()

    def test_existing_model_clarification_is_not_saved_twice(self):
        self.provider.generate.side_effect = lambda *a, **k: ModelResponse(json.dumps({
            'intent':'DATA', 'answer_type':'general', 'sql':[], 'clarify':'دامنهٔ نمونه را مشخص کنید.'}))
        for stream in (False, True):
            self.provider.generate.reset_mock()
            result, answer, _ = self.visible('تعداد اشخاص را بشمار', stream)
            self.assertEqual(result['meta']['status'], 'clarify')
            messages = self.service._sessions.get(result['session_id'])
            self.assertEqual(len(messages), 2)
            self.assertEqual(messages[-1]['content'], answer)
            self.assertEqual(self.provider.generate.call_count, 1)
            self.executor.execute.assert_not_called()


if __name__ == '__main__': unittest.main()
