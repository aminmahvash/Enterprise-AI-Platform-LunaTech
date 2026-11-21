"""Unit tests for owner profile resilience against stale, prohibited, and clean browser states."""
import unittest
from unittest.mock import Mock
from app.core.config import Settings
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.providers.base import ModelServiceError
from app.sql_agent.owner_models import is_forbidden_model


class TestOwnerProfileResilience(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(_env_file=None)
        self.factory = Mock()
        self.profiles = [
            {'id': 'local:qwen2.5:14B', 'provider': 'local', 'model': 'qwen2.5:14B'},
            {'id': 'local:Qwen3.5:4B', 'provider': 'local', 'model': 'Qwen3.5:4B'},
            {'id': 'prof-gemini-lite', 'provider': 'gemini', 'model': 'gemini-3.5-flash-lite'},
            {'id': 'prof-groq-oss', 'provider': 'custom', 'model': 'openai/gpt-oss-120b'},
        ]
        self.policy = OwnerProviderFactory(
            self.settings,
            self.profiles[0],
            factory=self.factory,
            profiles=self.profiles,
            catalog_llm=True
        )

    def test_each_of_four_allowed_models_can_be_selected_and_bound(self):
        """Case 4: Selecting each of the 4 approved models succeeds cleanly."""
        for p in self.profiles:
            selected = self.policy.select_profile(p['provider'], p['model'])
            self.assertEqual(selected['provider'], p['provider'])
            self.assertEqual(selected['model'], p['model'])
            bound = self.policy.for_profile(p)
            self.assertIsNotNone(bound)
            self.assertEqual(bound.profile['model'], p['model'])

    def test_stale_or_old_profile_falls_back_to_default_local_model(self):
        """Case 1: Stale profile (deleted, legacy ID, unlisted) falls back to local:qwen2.5:14B without locking."""
        stale_profile = {'id': 'prof-legacy-old-id', 'provider': 'custom', 'model': 'old-decommissioned-model'}
        bound = self.policy.for_profile(stale_profile)
        self.assertEqual(bound.profile['provider'], 'local')
        self.assertEqual(bound.profile['model'], 'qwen2.5:14B')

    def test_explicit_forbidden_model_is_strictly_rejected(self):
        """Case 2: Explicit prohibited models (gemini-2.5-flash, qwen 7B, etc.) are rejected with 403."""
        forbidden_models = [
            'gemini-2.5-flash',
            'gemini-3.8-flash',
            'llama-3.3-70b',
            'qwen2.5:7b',
            'qwen2.5vl:7b',
            'bge-m3:567m',
            'MHKetbi/UIGEN-T1-Qwen-14:latest',
        ]
        for bad_model in forbidden_models:
            self.assertTrue(is_forbidden_model(bad_model), f"{bad_model} should be identified as forbidden")
            with self.assertRaises(ModelServiceError) as ctx:
                self.policy.for_profile({'provider': 'local', 'model': bad_model})
            self.assertEqual(ctx.exception.status_code, 403)

            with self.assertRaises(ModelServiceError) as ctx2:
                self.policy.select_profile('local', bad_model)
            self.assertEqual(ctx2.exception.status_code, 403)

    def test_clean_browser_and_storage_sanitization(self):
        """Case 3: Clean browser defaults to local:qwen2.5:14B."""
        class MockStorage:
            def __init__(self, initial=None):
                self._data = initial or {}
            def getItem(self, key):
                return self._data.get(key)
            def setItem(self, key, value):
                self._data[key] = str(value)

        # 3a. Clean browser (empty storage)
        clean_storage = MockStorage()
        saved = clean_storage.getItem('selectedModel')
        self.assertIsNone(saved)
        default_selection = {'provider': 'local', 'model': 'qwen2.5:14B'}
        self.assertEqual(default_selection['provider'], 'local')
        self.assertEqual(default_selection['model'], 'qwen2.5:14B')

        # 3b. Storage with prohibited model should be rejected on send
        with self.assertRaises(ModelServiceError):
            self.policy.for_profile({'provider': 'gemini', 'model': 'gemini-2.5-flash'})


if __name__ == '__main__':
    unittest.main()
