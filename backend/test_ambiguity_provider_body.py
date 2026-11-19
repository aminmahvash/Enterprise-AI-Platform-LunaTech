from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import httpx

from app.providers.base import ModelServiceError
from app.providers.gemini import GeminiProvider


class AmbiguityProviderBodyTest(TestCase):
    def test_error_body_redacts_before_truncation(self):
        secret = "fixture-private-provider-key"
        settings = SimpleNamespace(gemini_api_key="", gemini_base_url="", stream_buffer_timeout_seconds=30)
        provider = GeminiProvider(settings, model="fixture", api_key=secret)
        response = httpx.Response(400, json={"error": {"message": "x" * 1990 + secret, "status": secret}})
        with patch("app.providers.gemini.model_request", return_value=response), self.assertRaises(ModelServiceError) as error:
            provider._request("POST", "/fixture", payload={})
        body = error.exception.provider_body
        self.assertNotIn(secret[:8], body["message"])
        self.assertEqual(body["status"], "[redacted]")
        self.assertEqual(body["code"], 400)
