import unittest
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
from fastapi import HTTPException
from app.api.chat import _connection_profile
from app.core.auth import Principal
from app.providers.base import ModelServiceError
from app.sql_agent.owner_provider import OwnerProviderFactory


class TestRoutingItem1(unittest.TestCase):
    def setUp(self):
        self.principal = Principal('u', 'o', 'local_owner_session')
        self.choices = [
            {'id': 'prof-1', 'provider': 'local', 'model': 'qwen2.5:14B'},
            {'id': 'prof-2', 'provider': 'gemini', 'model': 'gemini-3.5-flash-lite'},
            {'id': 'prof-3', 'provider': 'custom', 'model': 'openai/gpt-oss-120b'}
        ]
        self.container = SimpleNamespace(owner_profiles=self.choices)

    def test_match_by_id(self):
        payload = SimpleNamespace(model='prof-2', connection_id=None, provider_mode='gemini')
        p = _connection_profile(payload, self.principal, None, self.container, None)
        self.assertEqual(p['model'], 'gemini-3.5-flash-lite')

    def test_match_by_model_name(self):
        payload = SimpleNamespace(model='gemini-3.5-flash-lite', connection_id=None, provider_mode='gemini')
        p = _connection_profile(payload, self.principal, None, self.container, None)
        self.assertEqual(p['id'], 'prof-2')

    def test_invalid_profile_raises_400(self):
        payload = SimpleNamespace(model='non-existent', connection_id=None, provider_mode='custom')
        with self.assertRaises(HTTPException) as ctx:
            _connection_profile(payload, self.principal, None, self.container, None)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_forbidden_model_raises_403(self):
        payload = SimpleNamespace(model='gemini-2.5-flash', connection_id=None, provider_mode='gemini')
        with self.assertRaises(HTTPException) as ctx:
            _connection_profile(payload, self.principal, None, self.container, None)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_cloud_owner_chain_never_contains_local(self):
        owner_p = OwnerProviderFactory(None, self.choices[1], profiles=self.choices)
        chain = owner_p.chain
        with patch.object(chain, 'get_provider_for_target') as mock_get, patch('time.sleep'):
            mock_prov = MagicMock()
            mock_prov.generate.side_effect = ModelServiceError('GEMINI_UNAVAILABLE', '503', 503)
            mock_get.return_value = mock_prov
            with self.assertRaises(ModelServiceError) as ctx:
                chain.execute('planner', 'hello', system='SYS')
            self.assertEqual(ctx.exception.code, 'GEMINI_UNAVAILABLE')
            targets_called = [c.args[0] for c in mock_get.call_args_list]
            self.assertNotIn('local', targets_called)
            self.assertNotIn('qwen2.5:14B', targets_called)


if __name__ == '__main__':
    unittest.main()
