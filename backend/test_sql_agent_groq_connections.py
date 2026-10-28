"""Actual provider HTTP path, synthetic transport; no network or credentials."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from unittest.mock import patch
import test_sql_agent_finding_a  # Install offline I/O guard before app imports.
import httpx
from app.core.config import Settings
from app.providers.openai import OpenAIProvider

REAL_CLIENT = httpx.Client
BASE = 'https://api.groq.com/openai/v1'


class GroqConnections(unittest.TestCase):
    def setUp(self):
        close = getattr(OpenAIProvider, 'close_shared_clients', None)
        if close: close()
        self.clients = []
        self.requests = []
        self.lock = Lock()
        self.barrier = None
        self.settings = Settings(_env_file=None)

    def tearDown(self):
        close = getattr(OpenAIProvider, 'close_shared_clients', None)
        if close: close()
        for client in self.clients: client.close()

    def handler(self, request):
        import json
        message = json.loads(request.content)['messages'][-1]['content']
        with self.lock:
            self.requests.append((message, request.headers.get('authorization'), request.headers.get('cookie')))
        if self.barrier: self.barrier.wait(timeout=3)
        return httpx.Response(200, json={'choices': [{'message': {'content': message}, 'finish_reason': 'stop'}]},
                              headers={'set-cookie': 'untrusted_state=must_not_cross_requests; Path=/'})

    def client(self, *a, **kw):
        kw['transport'] = httpx.MockTransport(self.handler)
        client = REAL_CLIENT(*a, **kw)
        self.clients.append(client)
        return client

    def provider(self, key='SYNTHETIC_KEY_A'):
        return OpenAIProvider(self.settings, model='openai/gpt-oss-120b', api_key=key,
                              base_url=BASE, provider_name='custom')

    def test_distinct_provider_instances_reuse_connection_client(self):
        with patch('httpx.Client', side_effect=self.client):
            self.assertEqual(self.provider().generate('first', json_mode=True).content, 'first')
            self.assertEqual(self.provider().generate('second', json_mode=True).content, 'second')
            self.assertEqual(len(self.clients), 1)
            self.assertFalse(self.clients[0].is_closed)
            self.assertEqual([r[2] for r in self.requests], [None, None])

    def test_different_credentials_have_separate_clients_and_headers(self):
        with patch('httpx.Client', side_effect=self.client):
            self.provider().generate('first', json_mode=True)
            self.provider('SYNTHETIC_KEY_B').generate('second', json_mode=True)
            self.assertEqual(len(self.clients), 2)
            self.assertEqual([r[1] for r in self.requests], ['Bearer SYNTHETIC_KEY_A', 'Bearer SYNTHETIC_KEY_B'])
            self.assertEqual([r[2] for r in self.requests], [None, None])

    def test_concurrent_turns_share_transport_without_sharing_messages(self):
        self.barrier = Barrier(2)
        with patch('httpx.Client', side_effect=self.client):
            with ThreadPoolExecutor(2) as pool:
                jobs = [pool.submit(self.provider().generate, text, json_mode=True) for text in ('request_A', 'request_B')]
                self.assertEqual([j.result(timeout=5).content for j in jobs], ['request_A', 'request_B'])
            self.assertEqual(len(self.clients), 1)
            self.assertEqual(sorted(r[0] for r in self.requests), ['request_A', 'request_B'])

    def test_timeout_and_429_still_fail_without_retry(self):
        from app.providers.base import ModelServiceError
        calls = []
        def limited(request):
            calls.append(request.extensions['timeout']['read'])
            return httpx.Response(429, json={})
        with patch.object(self, 'handler', limited), patch('httpx.Client', side_effect=self.client):
            with self.assertRaises(ModelServiceError) as raised:
                self.provider().generate('bounded', json_mode=True, timeout_seconds=2.5)
            self.assertEqual(raised.exception.code, 'OPENAI_QUOTA')
            self.assertEqual(calls, [2.5])

    def test_full_cache_does_not_close_another_requests_shared_client(self):
        with patch.object(OpenAIProvider, '_max_shared_clients', 1), patch('httpx.Client', side_effect=self.client):
            self.provider().generate('first', json_mode=True)
            self.provider('SYNTHETIC_KEY_B').generate('second', json_mode=True)
            self.provider().generate('third', json_mode=True)
            self.assertEqual(len(self.clients), 2)
            self.assertFalse(self.clients[0].is_closed)
            self.assertTrue(self.clients[1].is_closed)
            OpenAIProvider.close_shared_clients()
            self.assertTrue(self.clients[0].is_closed)

    def test_environment_change_and_timeout_do_not_mutate_prior_client(self):
        import os
        seen = []
        def handled(request):
            seen.append(request.extensions['timeout']['read'])
            return httpx.Response(200, json={'choices': [{'message': {'content': '{}'}, 'finish_reason': 'stop'}]})
        with patch.object(self, 'handler', handled), patch('httpx.Client', side_effect=self.client):
            self.provider().generate('first', json_mode=True, timeout_seconds=2)
            self.provider().generate('second', json_mode=True, timeout_seconds=3)
            with patch.dict(os.environ, {'NO_PROXY': 'synthetic.invalid'}):
                self.provider().generate('third', json_mode=True, timeout_seconds=4)
            self.assertEqual(seen, [2, 3, 4])
            self.assertEqual(len(self.clients), 2)


if __name__ == '__main__': unittest.main()
