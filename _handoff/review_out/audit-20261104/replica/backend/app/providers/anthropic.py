"""Anthropic Claude cloud provider.

Interacts with Anthropic Messages API (POST /v1/messages).
Token usage is extracted from response when present.
Errors are mapped to clear Persian messages.
"""

from typing import Any

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse, ModelServiceError


class AnthropicProvider(ModelProvider):
    name = "anthropic"

    def __init__(
        self,
        settings: Any = None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._model = model or getattr(self._settings, "anthropic_model", "claude-3-5-sonnet-20241022")
        self._api_key = api_key if api_key is not None else getattr(self._settings, "anthropic_api_key", "")
        self._base_url = (
            base_url or getattr(self._settings, "anthropic_base_url", "https://api.anthropic.com")
        ).strip().rstrip("/")

    @property
    def model(self) -> str:
        return self._model

    def _with_model(self, model: str) -> "AnthropicProvider":
        return AnthropicProvider(
            self._settings,
            model=model,
            api_key=self._api_key,
            base_url=self._base_url,
        )

    def _messages(
        self,
        messages: list[dict[str, str]],
        system: str | None,
        max_tokens: int | None = None,
        timeout: float = 60.0,
    ) -> ModelResponse:
        if not self._api_key:
            raise ModelServiceError("ANTHROPIC_KEY_REQUIRED", "کلید API برای Anthropic تنظیم نشده است.", 503)

        url = f"{self._base_url}/v1/messages"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        limit = max_tokens or getattr(self._settings, "default_max_tokens", 2048) or 2048
        payload: dict[str, Any] = {
            "model": self._model,
            "max_tokens": limit,
            "messages": messages,
        }
        if system:
            payload["system"] = system

        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code in (401, 403):
                    raise ModelServiceError("ANTHROPIC_AUTH_FAILED", "احراز هویت Anthropic پذیرفته نشد؛ کلید API را بررسی کنید.", 401)
                if resp.status_code == 404:
                    raise ModelServiceError("ANTHROPIC_MODEL_UNAVAILABLE", f"مدل «{self._model}» در سرویس Anthropic در دسترس نیست.", 404)
                if resp.status_code == 429:
                    raise ModelServiceError("ANTHROPIC_QUOTA", "سهمیه یا اعتبار حساب Anthropic تمام شده یا محدودیت نرخ اعمال شده است.", 429)
                if resp.status_code >= 400:
                    raise ModelServiceError("ANTHROPIC_REQUEST_FAILED", f"درخواست به Anthropic با خطای {resp.status_code} مواجه شد.", resp.status_code)
                data = resp.json()
        except ModelServiceError:
            raise
        except httpx.TimeoutException:
            raise ModelServiceError("ANTHROPIC_TIMEOUT", "مهلت پاسخ سرویس Anthropic به پایان رسید (Timeout).", 504) from None
        except httpx.ConnectError:
            raise ModelServiceError("ANTHROPIC_CONNECT_ERROR", "اتصال به سرویس Anthropic برقرار نشد. شبکه را بررسی کنید.", 503) from None
        except httpx.TransportError as exc:
            raise ModelServiceError("ANTHROPIC_NETWORK_ERROR", f"خطای شبکه در ارتباط با Anthropic: {type(exc).__name__}", 503) from None

        content = "".join(b.get("text", "") for b in data.get("content", []))
        usage = None
        if "usage" in data:
            inp = int(data["usage"].get("input_tokens", 0) or 0)
            out = int(data["usage"].get("output_tokens", 0) or 0)
            usage = {
                "input_tokens": inp,
                "output_tokens": out,
                "total_tokens": inp + out,
            }
        return ModelResponse(content=content, usage=usage, provider=self.name, model=self._model)

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        return self._messages([{"role": "user", "content": prompt}], system, max_tokens=max_tokens)

    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        return self._messages(messages, system, max_tokens=max_tokens)
