"""Owner-configured OpenAI-compatible chat/completions connection."""
import os
from urllib.parse import urlsplit

from app.providers.openai import OpenAIProvider


def extra_profiles():
    api_key = os.environ.get("EXTRA_LLM_API_KEY", "").strip()
    url = os.environ.get("EXTRA_LLM_BASE_URL", "").strip().rstrip("/")
    models = dict.fromkeys(value.strip() for value in os.environ.get("EXTRA_LLM_MODELS", "").split(","))
    try:
        parsed = urlsplit(url)
    except ValueError:
        return []
    if (not api_key or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        return []
    return [
        dict(id=f"extra:{model}", provider="custom", model=model, base_url=url,
             api_key=api_key, env_extra=True)
        for model in models if model
    ]


class ExtraOpenAIProvider(OpenAIProvider):
    responses_api_compatibility = False
    report_upstream_model = True

    def _chat_url(self):
        base = self._base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        path = urlsplit(base).path
        return base + ("/chat/completions" if path else "/v1/chat/completions")

    def _chat_completion(self, *args, **kwargs):
        # The owner's semantic parser validates the returned JSON locally.
        kwargs.pop("json_schema", None)
        return super()._chat_completion(*args, **kwargs)
