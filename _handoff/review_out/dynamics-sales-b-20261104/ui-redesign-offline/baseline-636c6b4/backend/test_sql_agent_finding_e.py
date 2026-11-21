"""Finding E: detection normalization must never rewrite a bound name literal."""
import json
import unittest
from unittest.mock import Mock
import test_sql_agent_finding_a as support
import test_incident_customer_count_contract as prepared
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.semantic_request import parse_request
from app.services.question_router import QuestionRouter, QuestionRoute, RouteDecision


class LiteralContractFinding(support.OfflineFixture, unittest.TestCase):
    def test_router_count_latest_and_classifier_keep_original_name(self):
        router = QuestionRouter()
        for name in ('نمونه كيان', 'نمونه Foo', 'نمونه\u200cكيان', 'نمونه  كيان'):
            with self.subTest(name=name):
                question = 'تعداد تیکت‌های مشتری ' + name
                decision = router.classify(question, allow_data_lookup=False)
                scope = router.incident_count_scope(question, decision)
                self.assertEqual(scope['name'], name)
                self.assertTrue(scope['eligible'])
                match = router.match_prepared(question, decision)
                self.assertEqual(match['name'], name)
                latest = 'آخرین تیکت شرکت ' + name + ' را نشان بده'
                decision = router.classify(latest, allow_data_lookup=False)
                self.assertEqual((decision.params or {}).get('name'), name)
                match = router.match_prepared(latest, decision)
                self.assertIsNotNone(match)
                self.assertEqual(match['name'], name)

    def test_exact_and_prefix_contract_values_are_original(self):
        name = 'كيان\u200cنمونه ١ Foo'
        for question in ('تعداد اشخاص با نام «' + name + '»',
                         'اشخاص که نامشان با عبارت ' + name + ' شروع می شود را فهرست کن'):
            with self.subTest(question=question):
                request = parse_request(question, catalog.get_active_sources())
                self.assertFalse(request.issue, request)
                self.assertEqual(len(request.predicates), 1)
                self.assertEqual(request.predicates[0].values, (name,))

    def test_prefix_literal_survives_generation_and_repair_in_both_transports(self):
        name = 'كيان\u200cنمونه ١ Foo'
        question = 'اشخاص که نامشان با عبارت ' + name + ' شروع می شود را فهرست کن'
        sql = "SELECT TOP 2 FullName FROM dbo.Contact WHERE FullName LIKE N'" + name + "%' ORDER BY ContactId"
        for repair in (False, True):
            for stream in (False, True):
                with self.subTest(repair=repair, stream=stream):
                    self.reset_spies([sql, sql] if repair else [sql])
                    ok = ExecutionResult(True, ['FullName'], [{'FullName': name}], False, '', 1)
                    self.executor.execute.side_effect = [ExecutionResult(False, [], [], False, 'synthetic_failure', 1), ok] if repair else [ok]
                    result, answer, events = self.visible(question, stream)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(self.provider.generate.call_count, 2 if repair else 1)
                    self.assertEqual(self.executor.execute.call_count, 2 if repair else 1)
                    for call in self.provider.generate.call_args_list:
                        contract = json.loads(call.kwargs['system'].split('REQUEST_CONTRACT=')[1].splitlines()[0])
                        self.assertEqual(contract['predicates'][0]['values'], [name])
                        self.assertIn(name, call.kwargs['system'])
                    self.assertIn(name, self.executor.execute.call_args.args[0])
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual(history[0]['content'], question)
                    self.assertEqual(history[-1]['content'], answer)
                    if events:self.assertEqual(events[-1]['status'], 'done')

    def test_model_cannot_rewrite_exact_literal_during_generation_or_repair(self):
        name = 'مخاطب نمونه كيان ١ Foo'
        question = 'تعداد اشخاص با نام «' + name + '»'
        good = "SELECT COUNT(*) AS n FROM dbo.Contact WHERE FullName=N'" + name + "'"
        bad = good.replace('كيان ١ Foo', 'کیان 1 foo')
        for repair in (False, True):
            for stream in (False, True):
                with self.subTest(repair=repair, stream=stream):
                    self.reset_spies([good, bad] if repair else [bad])
                    self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(False, [], [], False, 'synthetic_failure', 1)
                    result, answer, events = self.visible(question, stream)
                    self.assertEqual(result['meta']['status'], 'validation_rejected', result)
                    self.assertEqual(self.provider.generate.call_count, 2 if repair else 1)
                    self.assertEqual(self.executor.execute.call_count, int(repair))
                    self.assertEqual(self.service._sessions.get(result['session_id']), [])
                    if events:self.assertEqual(events[-1]['status'], 'validation_rejected')

    def test_production_customer_relationship_remains_disabled(self):
        for stream in (False, True):
            self.reset_spies()
            question='تعداد تیکت‌های مشتری نمونه كيان'
            result, answer, events = self.visible(question, stream)
            self.assertEqual(result['meta']['status'], 'unsupported', result)
            self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
            history=self.service._sessions.get(result['session_id'])
            self.assertEqual([m['role'] for m in history], ['user','assistant'])
            self.assertEqual(history[0]['content'], question)
            self.assertEqual(history[1]['content'], answer)
            self.assertEqual(history[1]['meta']['status'], result['meta']['status'])
            if events:self.assertEqual(events[-1]['status'], 'unsupported')


class PreparedLiteralFinding(unittest.TestCase):
    setUp = prepared.CustomerCountContract.setUp
    ask = prepared.CustomerCountContract.ask
    execute = prepared.CustomerCountContract.execute

    def test_approved_offline_fixture_binds_only_original_name_and_preserves_history(self):
        # Existing relationship fixture only. Production configuration is untouched.
        self.executor.execute = Mock(wraps=self.executor.execute)
        for name in ('نمونه كيان', 'نمونه کیان', 'نمونه Foo', 'نمونه\u200cكيان', 'نمونه  كيان'):
            self.db_fixture.execute('UPDATE dbo.Account SET Name=? WHERE AccountId=?', (name, prepared.ACCOUNT))
            for stream in (False, True):
                with self.subTest(name=name, stream=stream):
                    self.calls.clear();self.executor.execute.reset_mock()
                    question = 'تعداد تیکت‌های مشتری ' + name
                    result, answer, terminal = self.ask(stream, question)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(result['table']['rows'], [{'total_count': 7}])
                    self.assertEqual(self.executor.execute.call_count, 3)
                    self.assertTrue(all(params and all(p == name for p in params) for _, params, _, _ in self.calls[:2]))
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual(history[0]['content'], question)
                    self.assertEqual(history[-1]['content'], answer)
                    if terminal:self.assertEqual(terminal['status'], 'done')


if __name__ == '__main__':unittest.main()
