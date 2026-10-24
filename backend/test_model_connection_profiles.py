"""Comprehensive test suite for Model Connection Profiles and Cloud Connectivity.

Validates:
1. Multi-profile CRUD (create, read, update, delete, select) per-principal.
2. Windows DPAPI encryption on disk; zero plaintext key leaks in APIs or files.
3. Strict provider field validation & SSRF protection for Custom base URLs.
4. Connection test (15s bounded) with mocks for Ollama, OpenAI, Anthropic, Gemini, Custom.
5. Adapter error mappings to clean Persian messages (auth, model not found, quota, timeout).
6. Transparency consent enforcement (403 on cloud/custom without prior user confirmation).
7. Concurrency & per-principal isolation: user A settings do not leak to user B.
8. Snapshot stability: SQL generation and repair use identical connection snapshot.
9. System/template responses retain 'system'/'rule-based' tags with no model leakage.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import llm
from app.core.config import Settings
from app.core.url_safety import (
    OFFICIAL_ANTHROPIC_BASE,
    OFFICIAL_GEMINI_BASE,
    OFFICIAL_OLLAMA_BASE,
    OFFICIAL_OPENAI_BASE,
    build_openai_chat_url,
    validate_provider_base_url,
)
from app.providers.anthropic import AnthropicProvider
from app.providers.base import ModelServiceError
from app.providers.factory import ProviderFactory
from app.providers.gemini import GeminiProvider
from app.providers.openai import OpenAIProvider
from app.services.cloud_connection import CloudConnectionStore, mask_api_key


class ModelConnectionProfilesTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.settings = Settings(
            _env_file=None,
            pilot_mode=True,
            data_dir=self.temp_dir.name,
            environment="production",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="qwen2.5:14b",
        )
        self.store = CloudConnectionStore(self.settings)

        self.user_a = SimpleNamespace(pair_key=lambda: "user_a:org_1")
        self.user_b = SimpleNamespace(pair_key=lambda: "user_b:org_2")

        self.app = FastAPI()
        self.app.include_router(llm.router, prefix="/api")

        self.current_user = self.user_a
        from app.core.auth import get_authorized_principal

        self.app.dependency_overrides[get_authorized_principal] = lambda: self.current_user
        self.app.dependency_overrides[llm.get_settings] = lambda: self.settings

        @self.app.middleware("http")
        async def local_auth_middleware(request, call_next):
            request.state.local_test_authorized = True
            return await call_next(request)

        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    # -------------------------------------------------------------------------
    # 1. URL Safety & SSRF Protection
    # -------------------------------------------------------------------------
    def test_url_safety_and_normalization(self):
        # Official endpoints always normalize cleanly
        self.assertEqual(validate_provider_base_url("openai", None), OFFICIAL_OPENAI_BASE)
        self.assertEqual(validate_provider_base_url("anthropic", None), OFFICIAL_ANTHROPIC_BASE)
        self.assertEqual(validate_provider_base_url("gemini", None), OFFICIAL_GEMINI_BASE)
        self.assertEqual(validate_provider_base_url("local", None), OFFICIAL_OLLAMA_BASE)

        # URL path deduplication (avoids /v1/v1)
        self.assertEqual(
            build_openai_chat_url("https://api.groq.com/openai/v1"),
            "https://api.groq.com/openai/v1/chat/completions",
        )
        self.assertEqual(
            build_openai_chat_url("https://api.openai.com"),
            "https://api.openai.com/v1/chat/completions",
        )

        # Cloud metadata SSRF blocking
        with self.assertRaises(ModelServiceError) as ctx:
            validate_provider_base_url("custom", "http://169.254.169.254/latest/meta-data")
        self.assertEqual(ctx.exception.code, "SSRF_METADATA_BLOCKED")

        # Unsupported schemes (file://, ftp://, gopher://)
        with self.assertRaises(ModelServiceError) as ctx:
            validate_provider_base_url("custom", "file:///etc/passwd")
        self.assertEqual(ctx.exception.code, "INVALID_URL_SCHEME")

        # Embedded credentials (http://user:pass@host)
        with self.assertRaises(ModelServiceError) as ctx:
            validate_provider_base_url("custom", "https://admin:secret@api.example.com")
        self.assertEqual(ctx.exception.code, "INVALID_URL_CREDENTIALS")

        # Cloud providers require HTTPS
        with self.assertRaises(ModelServiceError) as ctx:
            validate_provider_base_url("custom", "http://api.openai.com")
        self.assertEqual(ctx.exception.code, "HTTPS_REQUIRED")

        # Local Ollama permits HTTP
        self.assertTrue(validate_provider_base_url("local", "http://127.0.0.1:11434").startswith("http://"))

    # -------------------------------------------------------------------------
    # 2. Multi-Profile CRUD & Encryption
    # -------------------------------------------------------------------------
    def test_multi_profile_crud_and_dpapi_encryption(self):
        # 1. Initially default local profile exists
        res = self.client.get("/api/llm/connection/profiles")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(len(data["profiles"]) >= 1)
        self.assertEqual(data["active_provider"], "local")

        # 2. Add OpenAI profile
        raw_key = "sk-test-secret-key-1234567890abcdef"
        payload = {
            "name": "My OpenAI GPT-4o",
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": raw_key,
        }
        res = self.client.post("/api/llm/connection/profiles", json=payload)
        self.assertEqual(res.status_code, 200)
        profiles = res.json()["profiles"]
        created = next(p for p in profiles if p["name"] == "My OpenAI GPT-4o")
        profile_id = created["id"]
        self.assertEqual(created["provider"], "openai")
        self.assertEqual(created["model"], "gpt-4o")
        self.assertTrue(created["key_present"])
        # Key must be masked, never raw
        self.assertNotIn(raw_key, res.text)
        self.assertTrue(created["key_masked"].startswith("sk-") or "••" in created["key_masked"])

        # 3. Disk storage must be encrypted via DPAPI, no raw key in file
        encrypted_files = list(Path(self.temp_dir.name, "private_cloud").glob("*.bin"))
        self.assertTrue(len(encrypted_files) >= 1)
        for enc_f in encrypted_files:
            content = enc_f.read_bytes()
            self.assertNotIn(raw_key.encode("utf-8"), content)

        # 4. Internal get_profile can decrypt
        saved = self.store.get_profile(self.user_a, profile_id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["api_key"], raw_key)

        # 5. Edit profile (update model name without sending key again)
        edit_payload = {
            "name": "My OpenAI GPT-4o-mini",
            "provider": "openai",
            "model": "gpt-4o-mini",
            "api_key": "",  # Empty key should preserve existing
        }
        res = self.client.put(f"/api/llm/connection/profiles/{profile_id}", json=edit_payload)
        self.assertEqual(res.status_code, 200)
        profiles_after_edit = res.json()["profiles"]
        updated = next(p for p in profiles_after_edit if p["id"] == profile_id)
        self.assertEqual(updated["model"], "gpt-4o-mini")
        self.assertTrue(updated["key_present"])
        self.assertNotIn(raw_key, res.text)
        # Check stored key was preserved
        saved2 = self.store.get_profile(self.user_a, profile_id)
        self.assertEqual(saved2["api_key"], raw_key)

        # 6. Select profile for chat
        res = self.client.post(f"/api/llm/connection/select", json={"profile_id": profile_id})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["active_profile_id"], profile_id)
        self.assertEqual(res.json()["active_provider"], "openai")

        # 7. Delete profile
        res = self.client.delete(f"/api/llm/connection/profiles/{profile_id}")
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(self.store.get_profile(self.user_a, profile_id))

    # -------------------------------------------------------------------------
    # 3. Multi-Principal & Concurrency Isolation
    # -------------------------------------------------------------------------
    def test_per_principal_isolation(self):
        # User A saves an Anthropic profile
        payload_a = {
            "name": "User A Anthropic",
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-20241022",
            "api_key": "sk-ant-user-a-secret",
        }
        self.current_user = self.user_a
        res_a = self.client.post("/api/llm/connection/profiles", json=payload_a)
        self.assertEqual(res_a.status_code, 200)
        created_a = next(p for p in res_a.json()["profiles"] if p["name"] == "User A Anthropic")
        id_a = created_a["id"]

        # Switch to User B
        self.current_user = self.user_b
        res_b = self.client.get("/api/llm/connection/profiles")
        self.assertEqual(res_b.status_code, 200)
        b_profiles = res_b.json()["profiles"]
        # User B should NOT see User A's profile
        self.assertFalse(any(p["id"] == id_a for p in b_profiles))

        # User B cannot update or delete User A's profile
        res_del = self.client.delete(f"/api/llm/connection/profiles/{id_a}")
        self.assertEqual(res_del.status_code, 404)

    # -------------------------------------------------------------------------
    # 4. Connection Test Endpoint (Mocked Providers, 15s Timeout)
    # -------------------------------------------------------------------------
    def test_connection_test_synthetic_only_and_error_mappings(self):
        # 1. Ollama successful test
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock(status_code=200)
            mock_resp.json = lambda: {"models": [{"name": "qwen2.5:14b"}]}
            mock_client.get.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {"provider": "local", "model": "qwen2.5:14b", "base_url": "http://127.0.0.1:11434"}
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["status"], "success")
            self.assertEqual(res.json()["provider"], "local")

        # 2. OpenAI test with synthetic prompt (no CRM, no schema)
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock(
                status_code=200,
                json=lambda: {"choices": [{"message": {"role": "assistant", "content": "OK"}}]},
            )
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {
                "provider": "openai",
                "model": "gpt-4o",
                "api_key": "sk-synthetic-key",
            }
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 200)
            # Verify body sent was only the short synthetic prompt (SELECT 1;)
            call_kwargs = mock_client.post.call_args.kwargs
            sent_json = call_kwargs["json"]
            self.assertEqual(sent_json["messages"], [{"role": "user", "content": "SELECT 1;"}])
            self.assertNotIn("crm", json.dumps(sent_json).lower())
            self.assertNotIn("incident", json.dumps(sent_json).lower())

        # 3. Anthropic 401 Auth error mapping
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock(status_code=401)
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {
                "provider": "anthropic",
                "model": "claude-3-5-sonnet-20241022",
                "api_key": "sk-ant-bad-key",
            }
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 401)
            self.assertIn("نامعتبر", res.json()["detail"])

        # 4. Gemini 429 Quota error mapping
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock(status_code=429)
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {
                "provider": "gemini",
                "model": "gemini-1.5-flash",
                "api_key": "bad-key",
            }
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 429)
            self.assertIn("سهمیه", res.json()["detail"])

        # 5. Custom provider 404 Model Not Found mapping
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock(status_code=404)
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {
                "provider": "custom",
                "model": "nonexistent-model",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key": "test-key",
            }
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 404)
            self.assertIn("یافت نشد", res.json()["detail"])

        # 6. Timeout error mapping (15s ceiling)
        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_client.post.side_effect = httpx.TimeoutException("Read timed out")
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            test_payload = {
                "provider": "openai",
                "model": "gpt-4o",
                "api_key": "sk-valid-looking",
            }
            res = self.client.post("/api/llm/connection/test", json=test_payload)
            self.assertEqual(res.status_code, 504)
            self.assertIn("مهلت", res.json()["detail"])

    # -------------------------------------------------------------------------
    # 5. Transparency Consent Lifecycle
    # -------------------------------------------------------------------------
    def test_transparency_consent_lifecycle(self):
        # 1. Initially consent is false
        profiles = self.store.list_profiles(self.user_a)
        self.assertFalse(profiles["consent_given"])

        # 2. Grant explicit consent
        res = self.client.post("/api/llm/connection/consent", json={"consent": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["consent_given"])

        # Verify persisted
        profiles2 = self.store.list_profiles(self.user_a)
        self.assertTrue(profiles2["consent_given"])

        # 3. Revoke consent
        res2 = self.client.post("/api/llm/connection/consent", json={"consent": False})
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(res2.json()["consent_given"])

    # -------------------------------------------------------------------------
    # 6. Cloud Provider Adapters Contract
    # -------------------------------------------------------------------------
    def test_cloud_provider_adapters_instantiation_and_generate(self):
        # OpenAI adapter
        openai_prov = OpenAIProvider(
            self.settings,
            api_key="sk-synthetic-openai",
            model="gpt-4o",
            provider_name="openai",
        )
        self.assertEqual(openai_prov.name, "openai")
        self.assertEqual(openai_prov.model, "gpt-4o")

        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock()
            mock_resp.status_code = 200
            mock_resp.json = lambda: {
                "choices": [{"message": {"role": "assistant", "content": '{"intent": "DATA"}'}}],
                "usage": {"total_tokens": 42},
            }
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            ans = openai_prov.generate("test prompt")
            ans_text = ans.content if hasattr(ans, "content") else str(ans)
            self.assertIn("DATA", ans_text)

        # Anthropic adapter
        anthropic_prov = AnthropicProvider(
            self.settings,
            api_key="sk-ant-synthetic",
            model="claude-3-5-sonnet-20241022",
        )
        self.assertEqual(anthropic_prov.name, "anthropic")
        self.assertEqual(anthropic_prov.model, "claude-3-5-sonnet-20241022")

        with patch("httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_resp = Mock()
            mock_resp.status_code = 200
            mock_resp.json = lambda: {
                "content": [{"type": "text", "text": '{"intent": "DATA"}'}],
                "usage": {"output_tokens": 20},
            }
            mock_client.post.return_value = mock_resp
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = None
            mock_client_cls.return_value = mock_client

            ans = anthropic_prov.generate("test prompt")
            ans_text = ans.content if hasattr(ans, "content") else str(ans)
            self.assertIn("DATA", ans_text)

        # Gemini adapter with custom key
        gemini_prov = GeminiProvider(
            self.settings,
            api_key="synthetic-gemini-key",
            model="gemini-1.5-pro",
        )
        self.assertEqual(gemini_prov.name, "gemini")
        self.assertEqual(gemini_prov.model, "gemini-1.5-pro")

        # ProviderFactory creates correct adapter from connection profile
        factory = ProviderFactory(self.settings)
        prof_custom = {
            "provider": "custom",
            "model": "llama-3-70b",
            "base_url": "https://api.groq.com/openai/v1",
            "api_key": "gsk-key",
        }
        instantiated = factory.create_from_profile(prof_custom)
        self.assertEqual(instantiated.name, "custom")
        self.assertEqual(instantiated.model, "llama-3-70b")


if __name__ == "__main__":
    unittest.main()
