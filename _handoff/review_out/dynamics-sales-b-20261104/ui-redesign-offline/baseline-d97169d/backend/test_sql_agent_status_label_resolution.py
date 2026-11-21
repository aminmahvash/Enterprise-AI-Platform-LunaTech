"""Same-environment option metadata; actual service/API, synthetic SQL boundary."""
import unittest
import test_sql_agent_finding_a  # Install offline I/O guard before application imports.
import test_crm_context_contract as context
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent import catalog
from dataclasses import replace
from threading import Event


class StatusLabelResolution(unittest.TestCase):
    setUp = context.CrmContextContract.setUp
    ask = context.CrmContextContract.ask
    transport = context.CrmContextContract.transport

    def execute_fixture(self, sql, params=None):
        if 'StringMap' in sql:
            self.observed.append((sql, list(params or [])))
            labels = getattr(self, 'metadata_labels', ['در حال بررسی نمونه'])
            rows = [{'status_code': 1, 'label': label, 'mapping_rows': len(labels)} for label in labels]
            if getattr(self, 'cancel_during_metadata', None) is not None:
                self.cancel_during_metadata.set()
            return ExecutionResult(True, ['status_code', 'label', 'mapping_rows'], rows, False, '', 1)
        return context.CrmContextContract.execute_fixture(self, sql, params)

    def test_reference_status_uses_bound_metadata_in_normal_sse_and_history(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                _, first, _ = self.ask(question='آخرین تیکت', stream=stream)
                sid = first['session_id']
                self.executor.reset_mock(); self.observed.clear(); self.wire.clear()
                _, result, events = self.ask(question='وضعیتش چیه؟', session_id=sid, stream=stream)
                answer = ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
                self.assertEqual(result['meta']['status'], 'done')
                self.assertIn('در حال بررسی نمونه', answer)
                self.assertIn('StateCode', answer); self.assertIn('StatusCode', answer)
                self.assertEqual(result['table']['rows'][0]['StatusCode'], 1)
                self.assertIn('در حال بررسی نمونه', result['table']['value_labels']['StatusCode']['1'])
                self.assertEqual(result['meta']['label_language_id'], 1065)
                self.assertEqual(result['meta']['label_resolution'], 'complete')
                self.assertEqual(self.executor.execute.call_count, 2)
                self.assertEqual(self.observed[-1][1], [112, 'statuscode', 1065])
                self.assertEqual(result['meta']['data_reads'], 2)
                self.assertEqual(result['meta']['llm_calls'], 0); self.assertEqual(self.wire, [])
                history = self.service._sessions.get(sid)
                self.assertEqual(history[-1]['content'], answer)
                self.assertEqual(history[-1]['meta']['status'], 'done')
                if events:self.assertEqual(events[-1]['status'], 'done')

    def test_conflicting_or_missing_metadata_retains_honest_numeric_fallback(self):
        for labels in ([], ['برچسب نمونه اول', 'برچسب نمونه دوم']):
            with self.subTest(labels=labels):
                self.metadata_labels = labels
                _, first, _ = self.ask(question='آخرین تیکت')
                _, result, _ = self.ask(question='وضعیتش چیه؟', session_id=first['session_id'])
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['meta']['label_resolution'], 'partial')
                self.assertIn('StatusCode): 1', result['answer'])
                self.assertIn('برچسب معتبر', result['answer'])
                self.assertNotIn('StatusCode', result['table'].get('value_labels', {}))

    def test_general_turn_after_crm_result_never_sends_transcript_to_provider(self):
        self.allow_provider = True
        for stream in (False, True):
            with self.subTest(stream=stream):
                _, first, _ = self.ask(question='آخرین تیکت', stream=stream)
                sid = first['session_id']
                self.service._sessions.append(sid, 'assistant', 'SYNTHETIC_CRM_ROW_SENTINEL')
                self.wire.clear(); self.executor.reset_mock()
                _, result, _ = self.ask(question='داینامیکس را یک توضیح بده', session_id=sid, stream=stream)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertTrue(self.wire)
                self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL', repr(self.wire))
                self.assertNotIn('SYNTHETIC_TITLE_', repr(self.wire))
                self.executor.execute.assert_not_called()

    def test_mapping_cache_is_request_environment_field_and_language_scoped(self):
        original = catalog.get_active_sources()
        services = []
        for language in (1065, 1033):
            sources = {k: dict(v) for k,v in original.sources.items()}
            source = sources['incident']
            options = dict(source.get('option_values', {}))
            options['StateCode'] = {**dict(options['StateCode']), 'language_id': language}
            source['option_values'] = options
            snapshot = replace(original, sources=sources)
            svc = CatalogIncidentSqlService(self.service._settings, snapshot, self.executor, 'synthetic-labels')
            services.append(svc)
            self.metadata_labels = ['برچسب نمونه '+str(language)]
            self.observed.clear()
            labels, actual = svc.record_option_labels('incident', 'StatusCode')
            self.assertEqual(actual, language)
            self.assertEqual(labels[1], self.metadata_labels[0])
            self.assertEqual(self.observed[-1][1], [112, 'statuscode', language])
            count = len(self.observed)
            self.assertEqual(svc.record_option_labels('incident', 'StatusCode'), (labels, actual))
            self.assertEqual(len(self.observed), count)
            self.assertEqual(svc.record_option_labels('opportunity', 'StatusCode'), ({}, None))
        self.assertNotEqual(services[0]._label_cache, services[1]._label_cache)
        self.assertEqual(services[0].record_option_labels('incident', 'StatusCode')[0][1], 'برچسب نمونه 1065')
        self.assertNotEqual(services[0].record_option_labels('incident', 'StateCode')[0].get(1), 'برچسب نمونه 1065')

    def test_reply_advice_followup_is_an_explicit_local_limit_not_a_sql_failure(self):
        for stream in (False, True):
            _, first, _ = self.ask(question='آخرین تیکت', stream=stream)
            self.executor.reset_mock(); self.wire.clear()
            _, result, events = self.ask(question='به نظرت چی جوابشو بدم و برای درست کردنش باید چیکار کنم',
                session_id=first['session_id'], stream=stream)
            self.assertEqual(result['meta']['status'], 'unsupported')
            self.assertEqual(result['meta']['reason'], 'reply_guidance_unavailable')
            self.assertFalse(result['meta']['query_executed'])
            self.assertEqual(self.wire, []); self.executor.execute.assert_not_called()
            self.assertIn('پیشنهاد خودکار', result.get('answer','') if not stream else ''.join(
                e['content'] for e in events if e['type']=='token'))

    def test_cancellation_during_metadata_does_not_publish_rows_or_commit_success(self):
        _, first, _ = self.ask(question='آخرین تیکت')
        sid = first['session_id']
        reference = self.service._sessions.get_conversation_context(sid)['last_record']
        before = list(self.service._sessions.get(sid))
        self.cancel_during_metadata = Event()
        result = self.service._personal_record_followup('status', reference, catalog.get_active_sources(),
            sid, 'synthetic-cancel', question='وضعیتش چیه؟', cancel_event=self.cancel_during_metadata)
        self.assertEqual(result.meta['status'], 'cancelled')
        self.assertFalse(result.answer)
        self.assertFalse(result.table)
        self.assertEqual(self.service._sessions.get(sid), before)

    def test_missing_dynamics_locale_is_visible_and_not_reported_as_base_language_fallback(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                _, first, _ = self.ask(question='آخرین تیکت', stream=stream)
                self.executor.reset_mock(); self.wire.clear()
                _, result, events = self.ask(question='وضعیتش چیه؟', session_id=first['session_id'], stream=stream)
                answer = ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
                self.assertEqual(result['meta'].get('label_language_resolution'), 'unverified')
                self.assertIs(result['meta'].get('base_language_fallback'), False)
                self.assertIn('فارسی (1065)', answer)
                self.assertIn('زبان رابط کاربر Dynamics', answer)
                self.assertIn('هنوز تأیید نشده', answer)
                self.assertIn('fallback تأییدشده', answer)
                self.assertEqual(result['meta']['label_resolution'], 'complete')  # Code coverage only.
                self.assertEqual((result['meta']['llm_calls'],result['meta']['data_reads']), (0,2))
                self.assertEqual(self.executor.execute.call_count,2); self.assertEqual(self.wire,[])
                self.assertEqual(self.service._sessions.get(first['session_id'])[-1]['content'], answer)
                if events:self.assertEqual(events[-1]['status'],'done')


if __name__ == '__main__': unittest.main()
