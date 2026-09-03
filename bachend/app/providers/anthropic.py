"""Anthropic Claude cloud provider.

Anthropic's Messages API does not return token usage in the basic response
without extra fields, so usage is reported as ``None`` (never guessed).
"""

from typing import Any

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse


class AnthropicProvider(ModelProvider):
    name = "anthropic"

    def __init__(self, settings=None) -> None:
        self._settings = settings or get_settings()

    def _messages(self, messages: list[dict[str, str]], system: str | None) -> ModelResponse:
        base = self._settings.anthropic_base_url.rstrip("/")
        url = f"{base}/v1/messages"
        headers = {
            "x-api-key": self._settings.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._settings.anthropic_model,
            "max_tokens": 2048,
            "messages": messages,
        }
        if system:
            payload["system"] = system
        with httpx.Client(timeout=120) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        content = "".join(b.get("text", "") for b in data.get("content", []))
        usage = None
        if "usage" in data:
            usage = {
                "input_tokens": int(data["usage"].get("input_tokens", 0)),
                "output_tokens": int(data["usage"].get("output_tokens", 0)),
                "total_tokens": int(data["usage"].get("input_tokens", 0)) + int(data["usage"].get("output_tokens", 0)),
            }
        return ModelResponse(content=content, usage=usage, provider=self.name)

    def generate(self, prompt: str, system: str | None = None, **kwargs: Any) -> ModelResponse:
        return self._messages([{"role": "user", "content": prompt}], system)

    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        return self._messages(messages, system)
