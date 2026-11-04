"""Synthetic 429 transport and installed owner endpoint diagnostics.

Run with the existing offline bootstrap: no secrets, SQL or network access.
The response body, credentials and arbitrary headers must never be logged.
"""
import hashlib
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from app.providers.base import ModelServiceError
from app.providers.openai import OpenAIProvider
from app.sql_agent.trace import measured_request
from test_panel_response_repairs import Panel


SECRET = 'PRIVATE_CRM_CREDENTIAL_BODY_SENTINEL'
URL = 'https://api.groq.com/openai/v1/chat/completions'
HEADERS = {
    'retry-after': '12',
    'x-ratelimit-limit-requests': '1000',
    'x-ratelimit-remaining-requests': '17',
    'x-ratelimit-reset-requests': '2m59.56s',
    'x-ratelimit-limit-tokens': '10000',
    'x-ratelimit-remaining-tokens': '0',
    'x-ratelimit-reset-tokens': '7.66s',
    'x-request-id': 'req_synthetic_429',
    'authorization': SECRET,
    'set-cookie': SECRET,
    'x-debug': SECRET,
}


def response(headers=None):
    return httpx.Response(429, headers=HEADERS if headers is None else headers,
                          text=SECRET, request=httpx.Request('POST', URL))


class RateDiagnostics(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAIProvider(SimpleNamespace(), model='fixture-model',
                                       api_key=SECRET, base_url=URL, provider_name='custom')

    def capture(self, headers=None, stream=False):
        client = Mock()
        client.__enter__ = Mock(return_value=client)
        client.__exit__ = Mock(return_value=False)
        client.post.return_value = response(headers)
        context = Mock()
        context.__enter__ = Mock(return_value=response(headers))
        context.__exit__ = Mock(return_value=False)
        client.stream.return_value = context
        with patch('app.providers.openai.httpx.Client', return_value=client), measured_request('synthetic-rate') as counts:
            with self.assertRaises(ModelServiceError) as failure:
                if stream:
                    list(self.provider._post_chat_stream(URL, {'Authorization': SECRET},
                         {'messages': [{'content': SECRET}]}, timeout_seconds=2))
                else:
                    self.provider._post_chat(URL, {'Authorization': SECRET},
                                             {'messages': [{'content': SECRET}]})
            self.assertEqual((failure.exception.code, failure.exception.status_code), ('OPENAI_QUOTA', 429))
            self.assertEqual(counts['external_model_attempts'], 1)
        (client.stream if stream else client.post).assert_called_once()
        return counts

    def test_allowlisted_rates_and_hashed_request_id_normal_and_stream(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                counts = self.capture(stream=stream)
                diagnostic = counts.get('provider_diagnostic')
                self.assertIsNotNone(diagnostic)
                self.assertEqual(diagnostic['provider'], 'Groq')
                self.assertEqual(diagnostic['status'], 429)
                self.assertEqual(diagnostic['code'], 'OPENAI_QUOTA')
                self.assertEqual(diagnostic['stage'], 'chat_stream' if stream else 'chat_completion')
                self.assertEqual(diagnostic['rate_headers'], {k: v for k, v in HEADERS.items()
                    if k.startswith('x-ratelimit-') or k == 'retry-after'})
                self.assertEqual(diagnostic['provider_request_id_hash'], hashlib.sha256(b'req_synthetic_429').hexdigest()[:16])
                wire = json.dumps(counts)
                self.assertNotIn(SECRET, wire)
                self.assertNotIn('req_synthetic_429', wire)

    def test_untrusted_values_unknown_headers_and_body_are_excluded(self):
        for stream in (False, True):
            counts = self.capture({'retry-after': SECRET, 'x-ratelimit-limit-tokens': SECRET,
                'x-ratelimit-remaining-requests': '-1', 'x-ratelimit-reset-tokens': '1s ' + SECRET,
                'x-request-id': 'invalid id ' + SECRET, 'set-cookie': SECRET}, stream)
            diagnostic = counts.get('provider_diagnostic')
            self.assertIsNotNone(diagnostic)
            self.assertEqual(diagnostic['rate_headers'], {})
            self.assertIsNone(diagnostic['provider_request_id_hash'])
            self.assertNotIn(SECRET, json.dumps(counts))

    def test_absent_headers_do_not_invent_quota_or_key_cause(self):
        diagnostic = self.capture({}).get('provider_diagnostic')
        self.assertIsNotNone(diagnostic)
        self.assertEqual(diagnostic['rate_headers'], {})
        self.assertIsNone(diagnostic['provider_request_id_hash'])
        self.assertNotIn('cause', diagnostic)

    def test_logging_failure_preserves_original_429_without_retry(self):
        from app.sql_agent import trace
        original = trace.event
        def broken_diagnostic(rid, name, **fields):
            if name == 'provider_http_failure':
                raise RuntimeError(SECRET)
            return original(rid, name, **fields)
        with patch.object(trace, 'event', side_effect=broken_diagnostic):
            self.capture()

    def test_persistent_sink_revalidates_diagnostics_and_rejects_free_text(self):
        from app.sql_agent.log import write_run_log
        value = self.capture()['provider_diagnostic']
        value.update(body=SECRET, request_id=SECRET)
        value['rate_headers'].update(authorization=SECRET, **{'x-ratelimit-limit-requests': SECRET})
        with tempfile.TemporaryDirectory() as folder:
            settings = SimpleNamespace(sql_agent_log_path=str(Path(folder)/'metrics.jsonl'))
            write_run_log(dict(provider_diagnostic=value), settings)
            value['observed_utc'] = SECRET
            write_run_log(dict(provider_diagnostic=value), settings)
            wire = Path(settings.sql_agent_log_path).read_text(encoding='utf-8')
            records = [json.loads(line) for line in wire.splitlines()]
        self.assertEqual(records[0]['provider_diagnostic']['rate_headers']['retry-after'], '12')
        self.assertNotIn('x-ratelimit-limit-requests', records[0]['provider_diagnostic']['rate_headers'])
        self.assertNotIn('provider_diagnostic', records[1])
        self.assertNotIn(SECRET, wire)


class OwnerRateDiagnostics(Panel):
    def setUp(self):
        self.real_post = OpenAIProvider._post_chat
        super().setUp()

    def test_owner_normal_sse_persist_safe_diagnostic_and_preserve_pending(self):
        # The fixture ordinarily patches the transport method. Restore that
        # method for this request, and mock its HTTP transport instead.
        synthetic_post = self.post.side_effect
        transport_provider = OpenAIProvider(SimpleNamespace(), model='fixture-model',
            api_key=SECRET, base_url=URL, provider_name='custom')
        for stream in (False, True):
            first = self.request('تعداد تیکتهای خانم نمونگی', stream)
            sid = first['session_id']
            self.request('مالک', stream, sid)
            before = self.service.session_store.get_conversation_context(sid)
            self.calls.clear()
            try:
                client = Mock()
                client.__enter__ = Mock(return_value=client)
                client.__exit__ = Mock(return_value=False)
                client.post.return_value = response()
                self.post.side_effect = lambda *a, **kw: self.real_post(transport_provider, *a, **kw)
                with patch('app.providers.openai.httpx.Client', return_value=client):
                    result = self.request('نازنین نمونگی', stream, sid)
                client.post.assert_called_once()
            finally:
                # Restore the fixture's conservative synthetic proposal for
                # the next subcase; no real provider is ever used.
                self.post.side_effect = synthetic_post
            self.assertEqual(result['meta']['status'], 'generation_failed')
            self.assertEqual(result['meta']['code'], 'OPENAI_QUOTA')
            self.assertEqual(self.calls, [])
            after = self.service.session_store.get_conversation_context(sid)
            self.assertEqual(after.get('semantic_pending'), before.get('semantic_pending'))
            events = [json.loads(line) for line in Path(self.service._settings.sql_agent_log_path).read_text(encoding='utf-8').splitlines()]
            diagnostic = events[-1].get('provider_diagnostic')
            self.assertIsNotNone(diagnostic)
            self.assertEqual(diagnostic['rate_headers']['retry-after'], '12')
            self.assertEqual(events[-1]['provider_status'], 'failed')
            self.assertNotIn('provider_diagnostic', result['meta'])
            self.assertNotIn(SECRET, json.dumps(events))


class StructuredDiagnostics(unittest.TestCase):
    def test_groq_reasoning_contract_keeps_schema_and_completion_ceiling_without_retry(self):
        from app.core.config import Settings
        settings=Settings(_env_file=None)
        provider=OpenAIProvider(settings,model='openai/gpt-oss-120b',api_key='SYNTHETIC',base_url='https://api.groq.com/openai/v1')
        schema=dict(name='test',strict=True,schema=dict(type='object',properties={},required=[],additionalProperties=False))
        with patch.object(provider,'_post_chat',return_value=dict(choices=[dict(message=dict(content='{}'),finish_reason='stop')])) as post:
            provider.generate('SYNTHETIC',json_mode=True,json_schema=schema,max_tokens=700)
        self.assertEqual(post.call_count,1);payload=post.call_args.args[2]
        self.assertEqual(payload['max_completion_tokens'],700);self.assertNotIn('max_tokens',payload)
        self.assertEqual(payload['reasoning_effort'],'low');self.assertEqual(payload['response_format']['json_schema'],schema)
    def test_closed_schema_failure_diagnostic_never_contains_values(self):
        from app.sql_agent import trace
        schema=dict(type='object',properties=dict(mode=dict(type='string',enum=['advice']),name=dict(type='string',maxLength=200)),required=['mode','name'],additionalProperties=False)
        payload=dict(response_format=dict(type='json_schema',json_schema=dict(schema=schema)))
        for raw,reason,field in ((json.dumps(dict(mode=SECRET,name=SECRET)),'json_enum','mode'),(json.dumps(dict(mode=None,name=SECRET)),'json_type','mode'),
                (SECRET,'json_parse','none'),(json.dumps({SECRET:SECRET}),'json_keys','none'),(json.dumps(dict(mode='advice',name='')),'json_valid_unknown_rejection','none')):
            with patch.object(trace,'event') as recorded:
                trace.structured_rejection(payload,dict(failed_generation=raw))
            data=recorded.call_args.kwargs;self.assertEqual(data['reason'],reason);self.assertEqual(data['contract_field'],field)
            self.assertNotIn(SECRET,json.dumps(data));self.assertNotIn('failed_generation',data)

def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(RateDiagnostics),
        OwnerRateDiagnostics('test_owner_normal_sse_persist_safe_diagnostic_and_preserve_pending'),loader.loadTestsFromTestCase(StructuredDiagnostics)])


if __name__ == '__main__':
    unittest.main()
