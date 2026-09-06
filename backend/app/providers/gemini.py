"""Google Gemini cloud provider.

Token usage (from ``usageMetadata``) is passed through verbatim when the
API reports it.
"""

from typing import Any

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse

_USAGE_MAP = {"promptTokenCount": "input_tokens", "candidatesTokenCount": "output_tokens", "totalTokenCount": "total_tokens"}


class GeminiProvider(ModelProvider):
    name = "gemini"

    def __init__(self, settings=None) -> None:
        self._settings = settings or get_settings()

    def _generate_content(self, contents: list) -> ModelResponse:
        base = self._settings.gemini_base_url.rstrip("/")
        url = (
            f"{base}/v1beta/models/{self._settings.gemini_model}:generateContent"
            f"?key={self._settings.gemini_api_key}"
        )
        payload = {"contents": contents}
        with httpx.Client(timeout=120) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        content = ""
        try:
            content = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError):
            content = ""

        usage = None
        um = data.get("usageMetadata")
        if um:
            usage = {
                _USAGE_MAP[k]: int(um.get(k, 0))
                for k in _USAGE_MAP
                if um.get(k) is not None
            }
        return ModelResponse(content=content, usage=usage, provider=self.name)

    def generate(self, prompt: str, system: str | None = None, **kwargs: Any) -> ModelResponse:
        parts: list[dict[str, Any]] = []
        if system:
            parts.append({"text": f"[سیستم]: {system}"})
        parts.append({"text": prompt})
        return self._generate_content([{"role": "user", "parts": parts}])

    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        history = []
        if system:
            history.append({"role": "user", "parts": [{"text": f"[سیستم]: {system}"}]})
        for msg in messages:
            role = "model" if msg.get("role") == "assistant" else "user"
            history.append({"role": role, "parts": [{"text": msg.get("content", "")}]})
        return self._generate_content(history)
