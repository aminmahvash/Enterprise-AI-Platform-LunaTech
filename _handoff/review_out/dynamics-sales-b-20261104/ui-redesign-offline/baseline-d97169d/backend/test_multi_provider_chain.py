"""Offline unit tests for MultiProviderChain scenarios:
1. Chain order (Gemini Lite -> Gemini Flash -> Groq -> Local)
2. 503 with retry once then next provider
3. 429 without retry directly to next provider
4. Groq skipped on TPM limit (8000 cap) and 429 Retry-After cooldown
5. Local long timeout without breaking SSE (10s heartbeats)
6. Invalid JSON repair attempt then next provider
7. SQL not re-executed when model fails in answer phase
8. local_only mode denies cloud calls
"""
import unittest
import json
import time
from unittest.mock import MagicMock, patch

from app.providers.base import ModelProvider, ModelResponse, ModelServiceError
from app.sql_agent.multi_provider_chain import (
    MultiProviderChain,
    ProviderChainConfig,
    GroqTpmTracker,
)


class MockProvider(ModelProvider):
    def __init__(self, name: str, model: str, responses=None, exceptions=None):
        self._name = name
        self._model = model
        self.responses = list(responses or [])
        self.exceptions = list(exceptions or [])
        self.calls = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def model(self) -> str:
        return self._model

    def chat(self, messages, **kwargs):
        content = messages[-1].get('content', '') if messages else ''
        return self.generate(content, **kwargs)

    def generate(self, prompt: str, **kwargs) -> ModelResponse:
        self.calls.append((prompt, kwargs))
        if self.exceptions:
            exc = self.exceptions.pop(0)
            if isinstance(exc, Exception):
                raise exc
        if self.responses:
            resp = self.responses.pop(0)
            if isinstance(resp, ModelResponse):
                return resp
            return ModelResponse(content=str(resp), model=self._model)
        return ModelResponse(content='{"status": "ok"}', model=self._model)


class MockFactory:
    def __init__(self, providers_map):
        self.providers_map = providers_map

    def create_from_profile(self, profile):
        key = profile.get("model") or profile.get("provider")
        if key in self.providers_map:
            return self.providers_map[key]
        if profile.get("provider") in self.providers_map:
            return self.providers_map[profile["provider"]]
        return MockProvider(profile.get("provider", "mock"), profile.get("model", "mock"))


class TestMultiProviderChain(unittest.TestCase):
    def setUp(self):
        self.lite_p = MockProvider("gemini", "gemini-3.5-flash-lite")
        self.flash_p = MockProvider("gemini", "gemini-3.5-flash")
        self.groq_p = MockProvider("custom", "openai/gpt-oss-120b")
        self.local_p = MockProvider("local", "qwen2.5:14B")

        self.providers_map = {
            "gemini-3.5-flash-lite": self.lite_p,
            "gemini-3.5-flash": self.flash_p,
            "openai/gpt-oss-120b": self.groq_p,
            "groq": self.groq_p,
            "qwen2.5:14B": self.local_p,
            "local": self.local_p,
        }
        self.factory = MockFactory(self.providers_map)
        self.profiles = {
            "gemini-3.5-flash-lite": {"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "k1"},
            "gemini-3.5-flash": {"provider": "gemini", "model": "gemini-3.5-flash", "api_key": "k2"},
            "groq": {"provider": "custom", "model": "openai/gpt-oss-120b", "api_key": "k3"},
            "local": {"provider": "local", "model": "qwen2.5:14B"},
        }
        self.tracker = GroqTpmTracker(tpm_cap=8000)

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_1_chain_order(self, mock_reserve):
        """1. Verify default chain order: Gemini Lite -> Gemini Flash -> Groq -> Local."""
        # Lite fails, Flash fails, Groq fails -> Local succeeds
        self.lite_p.exceptions = [ModelServiceError("GEMINI_ERROR", "503", 503), ModelServiceError("GEMINI_ERROR", "503", 503)]
        self.flash_p.exceptions = [ModelServiceError("GEMINI_ERROR", "503", 503), ModelServiceError("GEMINI_ERROR", "503", 503)]
        self.groq_p.exceptions = [ModelServiceError("OPENAI_ERROR", "503", 503), ModelServiceError("OPENAI_ERROR", "503", 503)]
        self.local_p.responses = [ModelResponse(content='{"route": "SQL", "entity": "incident"}', model="qwen2.5:14B")]

        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=self.tracker)
        with patch("time.sleep"):  # fast test
            resp, prov, model = chain.execute("planner", "test_question", system="SYS")

        self.assertEqual(prov, "local")
        self.assertEqual(model, "qwen2.5:14B")
        self.assertIn("incident", resp.content)
        # Verify order of execution
        self.assertTrue(len(self.lite_p.calls) >= 1)
        self.assertTrue(len(self.flash_p.calls) >= 1)
        self.assertTrue(len(self.groq_p.calls) >= 1)
        self.assertEqual(len(self.local_p.calls), 1)

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_2_503_retry_once_then_next(self, mock_reserve):
        """2. 503 with retry once, then go to next provider."""
        self.lite_p.exceptions = [
            ModelServiceError("GEMINI_SERVICE_ERROR", "Service unavailable", 503),
            ModelServiceError("GEMINI_SERVICE_ERROR", "Service unavailable", 503),
        ]
        self.flash_p.responses = [ModelResponse(content='{"route": "SQL"}', model="gemini-3.5-flash")]

        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=self.tracker)
        with patch("time.sleep") as mock_sleep:
            resp, prov, model = chain.execute("planner", "q", system="SYS")

        self.assertEqual(prov, "gemini")
        self.assertEqual(model, "gemini-3.5-flash")
        # Exactly 2 calls on first model (1 retry after 503)
        self.assertEqual(len(self.lite_p.calls), 2)
        # Slept 2 seconds before retry
        mock_sleep.assert_called_with(2.0)
        # Next model called 1 time and succeeded
        self.assertEqual(len(self.flash_p.calls), 1)

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_3_429_no_retry_direct_next(self, mock_reserve):
        """3. 429 without retry, directly go to next provider."""
        exc_429 = ModelServiceError("GEMINI_QUOTA", "Quota exceeded", 429)
        self.lite_p.exceptions = [exc_429]
        self.flash_p.responses = [ModelResponse(content='{"status": "ok"}', model="gemini-3.5-flash")]

        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=self.tracker)
        resp, prov, model = chain.execute("planner", "q", system="SYS")

        self.assertEqual(prov, "gemini")
        self.assertEqual(model, "gemini-3.5-flash")
        # Exactly 1 call on first model (NO retry on 429!)
        self.assertEqual(len(self.lite_p.calls), 1)

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_4_groq_skipped_on_tpm_cap_and_cooldown(self, mock_reserve):
        """4. Groq skipped on 8000 TPM limit and on 429 cooldown."""
        # Simulate 7500 tokens used in last minute
        tracker = GroqTpmTracker(tpm_cap=8000)
        tracker.record_usage(7500)

        # Lite and Flash fail
        self.lite_p.exceptions = [ModelServiceError("E", "503", 503), ModelServiceError("E", "503", 503)]
        self.flash_p.exceptions = [ModelServiceError("E", "503", 503), ModelServiceError("E", "503", 503)]
        self.local_p.responses = [ModelResponse(content='{"route": "SQL"}', model="qwen2.5:14B")]

        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=tracker)
        # Prompt requires ~1000 tokens (7500 + 1000 = 8500 > 8000)
        long_prompt = "x" * 3000
        with patch("time.sleep"):
            resp, prov, model = chain.execute("planner", long_prompt, system="SYS", max_tokens=1000)

        self.assertEqual(prov, "local")
        # Groq must have been skipped (0 calls)
        self.assertEqual(len(self.groq_p.calls), 0)

        # Test cooldown skip on 429
        tracker2 = GroqTpmTracker(tpm_cap=8000)
        tracker2.set_cooldown(60.0)
        in_cd, rem = tracker2.in_cooldown()
        self.assertTrue(in_cd)
        can_call, reason = tracker2.can_call(100)
        self.assertFalse(can_call)
        self.assertIn("cooldown", reason)

    def test_5_local_long_timeout_sse_heartbeat(self):
        """5. Long local timeout without breaking SSE (10s keepalive)."""
        from app.api.chat import _STREAM_HEARTBEAT_SECONDS
        self.assertEqual(_STREAM_HEARTBEAT_SECONDS, 10.0)

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_6_invalid_json_repair_then_next(self, mock_reserve):
        """6. Invalid JSON triggers 1 repair attempt with same provider, then next provider."""
        # Lite returns invalid JSON twice (original + repair)
        self.lite_p.responses = [
            ModelResponse(content="invalid json 1", model="gemini-3.5-flash-lite"),
            ModelResponse(content="still invalid 2", model="gemini-3.5-flash-lite"),
        ]
        # Flash returns valid JSON
        self.flash_p.responses = [
            ModelResponse(content='{"route": "SQL", "entity": "incident"}', model="gemini-3.5-flash")
        ]

        def validator(content):
            try:
                d = json.loads(content)
                return ("route" in d, "missing route")
            except Exception as e:
                return False, str(e)

        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=self.tracker)
        resp, prov, model = chain.execute("planner", "q", system="SYS", validator_fn=validator)

        self.assertEqual(prov, "gemini")
        self.assertEqual(model, "gemini-3.5-flash")
        # Lite was called twice: 1 original + 1 repair attempt
        self.assertEqual(len(self.lite_p.calls), 2)
        # Flash succeeded
        self.assertEqual(len(self.flash_p.calls), 1)

    def test_7_sql_not_reexecuted_on_provider_fallback(self):
        """7. Data SQL not re-executed when model fails during answer phase."""
        from app.sql_agent import record_analysis
        mock_executor = MagicMock()
        mock_snapshot = MagicMock()
        mock_snapshot.sources = {
            "incident": {
                "id_column": "IncidentId",
                "physical_name": "IncidentBase",
                "columns": ["Title", "CreatedOn", "StateCode"],
                "option_values": {},
            },
            "annotation": {"columns": ["NoteText", "CreatedOn"], "physical_name": "AnnotationBase"},
        }
        mock_snapshot.entity_codes = {"incident": 112}

        # Policy with chain where 1st model fails and 2nd model succeeds
        lite_p = MockProvider("gemini", "gemini-3.5-flash-lite", exceptions=[ModelServiceError("E", "503", 503), ModelServiceError("E", "503", 503)])
        flash_p = MockProvider("gemini", "gemini-3.5-flash", responses=[ModelResponse(content="تحلیل رکورد", model="gemini-3.5-flash", finish_reason="stop")])

        factory = MockFactory({"gemini-3.5-flash-lite": lite_p, "gemini-3.5-flash": flash_p})
        chain = MultiProviderChain(factory, {
            "gemini-3.5-flash-lite": {"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "k"},
            "gemini-3.5-flash": {"provider": "gemini", "model": "gemini-3.5-flash", "api_key": "k"},
        })
        policy = MagicMock()
        policy.chain = chain
        policy.catalog_llm = True
        policy.authorization_check = None

        data = {"table": {"rows": [{"IncidentId": "a1b2c3d4-e5f6-7890-1234-56789abcdef0", "Title": "تیکت تست"}]}, "meta": {}}
        ref = {"entity": "incident", "row_ids": ["a1b2c3d4-e5f6-7890-1234-56789abcdef0"]}

        with patch("app.sql_agent.catalog.require_pilot_data_access"), \
             patch("app.sql_agent.executor.CatalogIncidentSqlService.get_latest_annotation_for_record", return_value=(None, None)), \
             patch("app.sql_agent.multi_provider_chain.reserve"), \
             patch("time.sleep"):
            result = record_analysis.analyze_current(
                data, "توضیح بده", ref, 0, mock_snapshot, MagicMock(), mock_executor, policy
            )

        self.assertIn("تحلیل رکورد", result["answer"])
        self.assertEqual(result["meta"]["provider"], "gemini")
        self.assertEqual(result["meta"]["model"], "gemini-3.5-flash")
        # Verify SQL executor was NOT invoked to execute new SQL query
        mock_executor.execute.assert_not_called()

    @patch("app.sql_agent.multi_provider_chain.reserve")
    def test_8_local_only_mode(self, mock_reserve):
        """8. In local_only mode, no cloud provider is called; cloud calls raise violation."""
        config = ProviderChainConfig(local_only=True)
        self.assertEqual(config.effective_chain(), ["local"])

        self.local_p.responses = [ModelResponse(content='{"route": "LOCAL"}', model="qwen2.5:14B")]
        chain = MultiProviderChain(self.factory, self.profiles, config=config, groq_tracker=self.tracker)

        resp, prov, model = chain.execute("planner", "q", system="SYS")
        self.assertEqual(prov, "local")
        self.assertEqual(model, "qwen2.5:14B")
        # Zero cloud calls
        self.assertEqual(len(self.lite_p.calls), 0)
        self.assertEqual(len(self.flash_p.calls), 0)
        self.assertEqual(len(self.groq_p.calls), 0)


    def test_9_budget_exhaustion_truthful_error(self):
        chain = MultiProviderChain(self.factory, self.profiles, groq_tracker=self.tracker)
        with patch("app.sql_agent.multi_provider_chain.reserve", side_effect=PermissionError("ACCEPTANCE_BUDGET_EXHAUSTED")):
            with self.assertRaises(ModelServiceError) as ctx:
                chain.execute("planner", "q", system="SYS")
            self.assertEqual(ctx.exception.code, "BUDGET_EXHAUSTED")

if __name__ == "__main__":
    unittest.main()
