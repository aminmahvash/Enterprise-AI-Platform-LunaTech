import os
from unittest import TestCase
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.providers.extra_openai import extra_profiles
from app.providers.factory import ProviderFactory
from app.sql_agent.owner_models import public_models
from app.sql_agent.owner_provider import OwnerProviderFactory


class ExtraProvider(TestCase):
    def test_profiles_are_pinned_to_env_and_never_publish_the_key(self):
        env = {"EXTRA_LLM_API_KEY": "fixture-secret", "EXTRA_LLM_BASE_URL": "https://example.test/gateway/v1",
               "EXTRA_LLM_MODELS": "vendor/one, vendor/two, vendor/one"}
        settings = Settings(_env_file=None)
        with patch.dict(os.environ, env, clear=False):
            profiles = extra_profiles()
            self.assertEqual([row["id"] for row in public_models(profiles)], ["vendor/one", "vendor/two"])
            self.assertNotIn("fixture-secret", repr(public_models(profiles)))
            policy = OwnerProviderFactory(settings, profiles[0], profiles=profiles, selected_model_only=True)
            self.assertTrue(policy._approved_language_destination())
            with self.assertRaises(ValueError):
                ProviderFactory(settings).create_from_profile(dict(profiles[0], base_url="https://unapproved.test"))

    def test_openai_completion_uses_selected_model_and_reports_upstream_id(self):
        env = {"EXTRA_LLM_API_KEY": "fixture-secret", "EXTRA_LLM_BASE_URL": "https://example.test/gateway/v1",
               "EXTRA_LLM_MODELS": "vendor/one,vendor/two"}
        with patch.dict(os.environ, env, clear=False):
            provider = ProviderFactory(Settings(_env_file=None)).create_from_profile(extra_profiles()[1])
            response = {"model": "vendor/two-actual",
                        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
            provider._post_chat = Mock(return_value=response)
            answer = provider.generate("fixture", json_mode=True, json_schema={"schema": {}})
        url, _, payload = provider._post_chat.call_args.args
        self.assertEqual(url, "https://example.test/gateway/v1/chat/completions")
        self.assertEqual(payload["model"], "vendor/two")
        self.assertEqual(answer.model, "vendor/two-actual")
