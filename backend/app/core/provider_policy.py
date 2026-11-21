"""Server-side Provider & Model Policy Enforcement (Package 1).

Guarantees:
- Client CANNOT select an off-policy provider, cloud destination, or unapproved model.
- In pilot mode (settings.pilot_mode=True):
  * Only approved local/intranet backends ("local") and allowlisted models are permitted.
  * Explicit or fallback "cloud" requests are rejected fail-closed BEFORE retrieval and model execution.
  * Base URL for local provider (ollama_base_url) is strictly checked against approved intranet/localhost list.
  * Fallback to cloud on error is prohibited.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class ProviderPolicyViolation(ValueError):
    """Raised when a client request or routing choice violates server provider policy."""
    pass


def validate_provider_request(
    provider_mode: str | None,
    model: str | None,
    settings: Settings,
) -> None:
    """Validate provider_mode and model against server policy before any retrieval or execution."""
    if not getattr(settings, "pilot_mode", False):
        return

    mode = (provider_mode or "auto").strip().lower()

    # 1. Enforce mode restrictions in pilot
    if mode == "cloud":
        raise ProviderPolicyViolation(
            "حالت ابری (cloud) در نسخه پایلوت مجاز نیست. فقط پردازش محلی امن مجاز است."
        )

    # 2. Enforce model allowlist if an explicit model was requested
    if model:
        cleaned_model = model.strip()
        allowed_models = settings.pilot_allowed_model_set
        if cleaned_model not in allowed_models:
            raise ProviderPolicyViolation(
                f"مدل «{cleaned_model}» در فهرست مجاز پایلوت قرار ندارد. مدل‌های مجاز: {sorted(allowed_models)}"
            )

    # 3. Enforce approved intranet/localhost URL for local Ollama provider
    base_url = (settings.ollama_base_url or "").strip().rstrip("/")
    allowed_urls = settings.pilot_allowed_ollama_url_set
    if base_url not in allowed_urls:
        raise ProviderPolicyViolation(
            f"آدرس سرویس محلی ({base_url}) در فهرست آدرس‌های تأییدشده شبکه داخلی نیست."
        )


def enforce_factory_provider_policy(provider_name: str, settings: Settings) -> None:
    """Ensure the concrete provider class requested from the factory complies with pilot policy."""
    if not getattr(settings, "pilot_mode", False):
        return

    name = (provider_name or "").strip().lower()
    allowed_providers = settings.pilot_allowed_provider_set
    # sentence_transformers is allowed for local embedding
    if name not in allowed_providers and name != "sentence_transformers":
        raise ProviderPolicyViolation(
            f"ایجاد پرووایدر «{name}» در نسخه پایلوت ممنوع است. فقط {sorted(allowed_providers)} مجاز است."
        )
