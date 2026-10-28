"""Observed structured provider failure, actual adapter/agent/API; synthetic I/O."""
import unittest
import json
from types import SimpleNamespace
from unittest.mock import patch
import test_sql_agent_finding_a as support  # Offline guard before application imports.
import httpx
from app.providers.openai import OpenAIProvider
from app.sql_agent.executor import ExecutionResult
import test_crm_dispatch_contract as dispatch

REAL_CLIENT = dispatch.model_contract.REAL_CLIENT


class JsonValidationRetry(support.OfflineFixture, unittest.TestCase):
    def request(self, replies, stream=False, *, sql_failure=False, error_message='SYNTHETIC_PROVIDER_MESSAGE', raw_output='SYNTHETIC_RAW_OUTPUT'):
        self.executor.reset_mock()
        self.executor.execute.side_effect = (lambda *a, **k: ExecutionResult(False, [], [], False, 'SYNTHETIC_DB_ERROR', 1)) if sql_failure else self.execute
        self.service._settings.sql_agent_cloud_schema_approved = True
        profile = dict(provider='custom', model='openai/gpt-oss-120b', base_url='https://synthetic.invalid/v1', api_key='SYNTHETIC_KEY')
        adapter = OpenAIProvider(self.service._settings, model=profile['model'], base_url=profile['base_url'], api_key=profile['api_key'], provider_name='custom')
        store = SimpleNamespace(get_profile=lambda *a: dict(profile), _read_state=lambda *a: {'consent_given': True})
        self.http_calls = []
        self.http_paths = []
        sequence = list(replies)
        def transport(request):
            self.http_calls.append(json.loads(request.content))
            self.http_paths.append(request.url.path)
            status, code = sequence.pop(0)
            if status != 200:
                return httpx.Response(status, json={'error': {'code': code,
                    'message': error_message, 'failed_generation': raw_output}})
            content = json.dumps(dict(intent='DATA', answer_type='count', answer_fields=['n'],
                                      sql=['SELECT COUNT(*) AS n FROM dbo.Account'], clarify=None))
            return httpx.Response(200, json={'model': profile['model'],
                'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]})
        with patch('app.services.cloud_connection.CloudConnectionStore', return_value=store), \
             patch('app.providers.factory.ProviderFactory', return_value=SimpleNamespace(create_from_profile=lambda *a: adapter)), \
             patch('httpx.Client', side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(transport), **kw)), \
             patch.object(adapter, 'generate', wraps=adapter.generate) as generate:
            response = self.client.post('/api/chat/stream' if stream else '/api/chat', json={
                'question': 'تعداد مشتریان را بشمار', 'provider_mode': 'custom', 'model': profile['model'],
                'connection_id': 'fixture', 'history': [{'role': 'assistant', 'content': 'SYNTHETIC_CRM_ROW_SENTINEL'}]})
            self.assertEqual(response.status_code, 200)
            events = [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith('data: ')] if stream else []
            result = next(x for x in events if x['type'] == 'meta') if events else response.json()
            answer = ''.join(x.get('content', '') for x in events if x['type'] == 'token') if events else result['answer']
            attempts = generate.call_count
        return result, answer, events, attempts

    def test_structured_json_failure_uses_existing_format_slot_in_both_transports(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                result, answer, events, attempts = self.request([(400, 'json_validate_failed'), (200, None)], stream)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual((attempts, len(self.http_calls), result['meta']['llm_calls']), (2, 2, 2))
                self.assertEqual(self.executor.execute.call_count, 1)
                self.assertNotIn('FORMAT CORRECTION', self.http_calls[0]['messages'][0]['content'])
                self.assertIn('FORMAT CORRECTION', self.http_calls[1]['messages'][0]['content'])
                self.assertEqual([p['max_tokens'] for p in self.http_calls], [self.agent._settings.sql_agent_sql_max_tokens] * 2)
                contracts = [next(line for line in p['messages'][0]['content'].splitlines() if line.startswith('REQUEST_CONTRACT=')) for p in self.http_calls]
                self.assertEqual(*contracts)
                self.assertNotIn('SYNTHETIC_RAW_OUTPUT', repr(self.http_calls))
                self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL', repr(self.http_calls))
                if events: self.assertEqual(events[-1]['status'], 'done')

    def test_exhausted_json_failures_have_no_sql_no_empty_success_and_same_response(self):
        answers = []
        for stream in (False, True):
            result, answer, events, attempts = self.request([(400, 'json_validate_failed')] * 2, stream)
            self.assertEqual(result['meta']['status'], 'generation_failed')
            self.assertFalse(result['meta']['query_executed'])
            self.assertEqual((attempts, len(self.http_calls), result['meta']['llm_calls']), (2, 2, 2))
            self.executor.execute.assert_not_called()
            self.assertTrue(answer)
            self.assertNotIn('SYNTHETIC_PROVIDER_MESSAGE', answer)
            self.assertNotIn('SYNTHETIC_RAW_OUTPUT', answer)
            if events: self.assertEqual(events[-1]['status'], 'generation_failed')
            answers.append(answer)
        self.assertEqual(*answers)

    def test_other_provider_failures_do_not_spend_a_format_retry(self):
        for status, code in ((400, 'unclassified'), (401, 'invalid_api_key'), (429, 'rate_limit_exceeded')):
            for stream in (False, True):
                result, answer, events, attempts = self.request([(status, code)], stream)
                self.assertEqual(result['meta']['status'], 'generation_failed')
                self.assertEqual((attempts, len(self.http_calls)), (1, 1))
                self.executor.execute.assert_not_called()

    def test_format_slot_cannot_be_followed_by_a_third_call_to_repair_sql(self):
        for stream in (False, True):
            result, _, events, attempts = self.request([(400, 'json_validate_failed'), (200, None)], stream, sql_failure=True)
            self.assertEqual(result['meta']['status'], 'execution_failed')
            self.assertEqual((attempts, len(self.http_calls)), (2, 2))
            self.assertEqual(self.executor.execute.call_count, 1)
            if events: self.assertEqual(events[-1]['status'], 'execution_failed')

    def test_valid_first_response_needs_only_one_generation(self):
        result, _, _, attempts = self.request([(200, None)])
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual((attempts, len(self.http_calls), self.executor.execute.call_count), (1, 1, 1))

    def test_error_text_is_not_a_structured_json_rejection(self):
        result, _, _, attempts = self.request([(400, 'unclassified')], error_message='json_validate_failed')
        self.assertEqual(result['meta']['status'], 'generation_failed')
        self.assertEqual((attempts, len(self.http_calls)), (1, 1))
        self.executor.execute.assert_not_called()

    def test_invalid_generation_text_cannot_trigger_a_responses_endpoint_probe(self):
        result, _, _, attempts = self.request([(400, 'json_validate_failed'), (200, None)], raw_output='responses SYNTHETIC_RAW_OUTPUT')
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual((attempts, len(self.http_calls)), (2, 2))
        self.assertEqual(self.http_paths, ['/v1/chat/completions'] * 2)
        self.assertNotIn('SYNTHETIC_RAW_OUTPUT', repr(self.http_calls))

    def test_quota_on_the_format_retry_is_final_and_never_becomes_success(self):
        for stream in (False, True):
            result, _, events, attempts = self.request([(400, 'json_validate_failed'), (429, 'rate_limit_exceeded')], stream)
            self.assertEqual(result['meta']['status'], 'generation_failed')
            self.assertEqual(result['meta']['code'], 'OPENAI_QUOTA')
            self.assertEqual((attempts, len(self.http_calls)), (2, 2))
            self.executor.execute.assert_not_called()
            if events: self.assertEqual(events[-1]['status'], 'generation_failed')


if __name__ == '__main__': unittest.main()
