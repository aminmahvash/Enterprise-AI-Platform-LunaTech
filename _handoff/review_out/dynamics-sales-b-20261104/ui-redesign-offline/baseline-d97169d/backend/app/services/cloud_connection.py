"""Per-principal Model Connection configuration, encrypted with current-user Windows DPAPI.

Supports multiple connection profiles:
- Local / Ollama
- OpenAI
- Anthropic / Claude
- Google / Gemini
- Custom / OpenAI-compatible

API keys are encrypted on disk with Windows DPAPI and NEVER sent to the browser.
All calls to external providers originate strictly from the backend.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
import uuid
from typing import Any

import httpx

from app.core.url_safety import (
    OFFICIAL_ANTHROPIC_BASE,
    OFFICIAL_GEMINI_BASE,
    OFFICIAL_OLLAMA_BASE,
    OFFICIAL_OPENAI_BASE,
    build_openai_chat_url,
    validate_provider_base_url,
)
from app.providers.base import ModelServiceError

logger = logging.getLogger(__name__)

# Recommended default models per provider (sourced from authoritative documentation)
PROVIDER_DEFAULT_MODELS = {
    "local": "qwen2.5:14b",
    "openai": "gpt-4o",
    "anthropic": "claude-3-5-sonnet-20241022",
    "gemini": "gemini-1.5-flash",
    "custom": "gpt-4o",
}

SUPPORTED_PROVIDERS = ("local", "openai", "anthropic", "gemini", "custom")


def _crypt(value: bytes, decrypt: bool = False) -> bytes:
    if os.name != "nt":
        raise ModelServiceError(
            "CLOUD_STORE_UNAVAILABLE",
            "ذخیرهٔ امن این استقرار به Windows DPAPI نیاز دارد.",
            503,
        )

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    function = library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ModelServiceError(
            "CLOUD_STORE_CRYPTO_FAILED",
            "خواندن یا رمزگذاری امن اتصال ممکن نیست؛ کلید را دوباره در تنظیمات ثبت کنید.",
            503,
        )
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(result.data)


def mask_api_key(key: str | None) -> str:
    """Safely mask an API key for UI display without leaking its secret portion."""
    if not key or not isinstance(key, str):
        return ""
    k = key.strip()
    if len(k) <= 8:
        return "••••••••"
    return f"{k[:3]}...{k[-4:]}"


class CloudConnectionStore:
    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self.root = Path(settings.data_dir) / "private_cloud"

    def _path(self, principal: Any) -> Path:
        if principal is None or not hasattr(principal, "pair_key"):
            raise ModelServiceError("CLOUD_IDENTITY_REQUIRED", "هویت معتبر برای اتصال ابری لازم است.", 403)
        return self.root / (hashlib.sha256(principal.pair_key().encode()).hexdigest() + ".bin")

    def _default_state(self) -> dict[str, Any]:
        default_model = getattr(self.settings, "ollama_model", "qwen2.5:14b")
        default_base = getattr(self.settings, "ollama_base_url", OFFICIAL_OLLAMA_BASE)
        default_profile = {
            "id": "default-local",
            "name": "مدل محلی (Ollama)",
            "provider": "local",
            "model": default_model,
            "base_url": default_base,
            "api_key": "",
            "enabled": True,
            "is_default": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        return {
            "active_profile_id": "default-local",
            "consent_given": False,
            "profiles": [default_profile],
        }

    def _read_state(self, principal: Any) -> dict[str, Any]:
        """Read decrypted state from DPAPI store, converting legacy data if needed."""
        path = self._path(principal)
        if not path.exists():
            return self._default_state()
        try:
            raw = json.loads(_crypt(path.read_bytes(), decrypt=True))
        except ModelServiceError:
            raise
        except Exception:
            raise ModelServiceError("CLOUD_STORE_INVALID", "تنظیمات اتصال ابری قابل خواندن نیست.", 503) from None

        if not isinstance(raw, dict):
            return self._default_state()

        # Migrate legacy single-profile format (gemini-only)
        if "profiles" not in raw and raw.get("provider") == "gemini":
            gemini_profile = {
                "id": "gemini-profile",
                "name": "Google Gemini",
                "provider": "gemini",
                "model": raw.get("model", "gemini-1.5-flash"),
                "base_url": OFFICIAL_GEMINI_BASE,
                "api_key": raw.get("api_key", ""),
                "enabled": bool(raw.get("enabled", False)),
                "is_default": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            default_state = self._default_state()
            default_state["profiles"].append(gemini_profile)
            if gemini_profile["enabled"]:
                default_state["active_profile_id"] = "gemini-profile"
            return default_state

        if "profiles" not in raw or not isinstance(raw.get("profiles"), list):
            return self._default_state()

        # Ensure default local profile exists
        has_local = any(p.get("provider") == "local" for p in raw["profiles"])
        if not has_local:
            raw["profiles"].insert(0, self._default_state()["profiles"][0])

        if not raw.get("active_profile_id"):
            raw["active_profile_id"] = raw["profiles"][0]["id"]

        return raw

    def _write_state(self, principal: Any, state: dict[str, Any]) -> None:
        """Write encrypted state to disk using DPAPI."""
        encrypted = _crypt(json.dumps(state, ensure_ascii=False).encode("utf-8"))
        target = self._path(principal)
        temporary = None
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(dir=self.root, suffix=".tmp")
            with os.fdopen(fd, "wb") as stream:
                stream.write(encrypted)
            os.replace(temporary, target)
            temporary = None
        except OSError:
            raise ModelServiceError("CLOUD_STORE_WRITE_FAILED", "ذخیرهٔ امن اتصال ممکن نیست.", 503) from None
        finally:
            if temporary:
                try:
                    Path(temporary).unlink(missing_ok=True)
                except OSError:
                    pass

    # ---- Multi-profile public API ----

    def list_profiles(self, principal: Any) -> dict[str, Any]:
        """List all profiles in safe public form (no raw secrets)."""
        state = self._read_state(principal)
        active_id = state.get("active_profile_id", "default-local")
        consent_given = bool(state.get("consent_given", False))

        public_profiles = []
        for p in state.get("profiles", []):
            prov = p.get("provider", "local")
            key = p.get("api_key", "")
            has_key = bool(key)
            is_active = p.get("id") == active_id

            public_profiles.append({
                "id": p.get("id"),
                "name": p.get("name") or prov,
                "provider": prov,
                "model": p.get("model", ""),
                "base_url": p.get("base_url", ""),
                "key_present": has_key,
                "key_masked": mask_api_key(key) if has_key else "",
                "enabled": bool(p.get("enabled", True)),
                "is_active": is_active,
                "is_default": bool(p.get("is_default", False)),
                "created_at": p.get("created_at"),
                "updated_at": p.get("updated_at"),
            })

        active_prof = next((p for p in public_profiles if p["is_active"]), None)
        if not active_prof and public_profiles:
            active_prof = public_profiles[0]
            active_prof["is_active"] = True

        return {
            "active_profile_id": active_prof["id"] if active_prof else "default-local",
            "active_provider": active_prof["provider"] if active_prof else "local",
            "active_model": active_prof["model"] if active_prof else "",
            "consent_given": consent_given,
            "profiles": public_profiles,
            "storage": "Windows DPAPI / backend",
        }

    def get_profile(self, principal: Any, profile_id: str) -> dict[str, Any] | None:
        """Internal: fetch a single profile including decrypted secret."""
        state = self._read_state(principal)
        for p in state.get("profiles", []):
            if p.get("id") == profile_id:
                return dict(p)
        return None

    def get_active_profile(self, principal: Any) -> dict[str, Any]:
        """Internal: fetch the active profile with decrypted secret for backend inference."""
        state = self._read_state(principal)
        active_id = state.get("active_profile_id", "default-local")
        for p in state.get("profiles", []):
            if p.get("id") == active_id:
                return dict(p)
        if state.get("profiles"):
            return dict(state["profiles"][0])
        return self._default_state()["profiles"][0]

    def save_profile(self, principal: Any, payload: dict[str, Any]) -> dict[str, Any]:
        """Add or update a connection profile with strict field and SSRF validation."""
        if not isinstance(payload, dict):
            raise ModelServiceError("CONFIG_INVALID", "بدنهٔ تنظیمات معتبر نیست.", 400)

        provider = (payload.get("provider") or "").strip().lower()
        if provider not in SUPPORTED_PROVIDERS:
            raise ModelServiceError(
                "PROVIDER_INVALID",
                f"ارائه‌دهنده «{provider}» پشتیبانی نمی‌شود. مجاز: {', '.join(SUPPORTED_PROVIDERS)}",
                400,
            )

        name = (payload.get("name") or "").strip()
        if not name:
            name = {
                "local": "مدل محلی (Ollama)",
                "openai": "OpenAI",
                "anthropic": "Anthropic Claude",
                "gemini": "Google Gemini",
                "custom": "Custom (OpenAI-compatible)",
            }.get(provider, provider)
        if len(name) > 100:
            raise ModelServiceError("NAME_TOO_LONG", "عنوان اتصال نمی‌تواند بیش از ۱۰۰ نویسه باشد.", 400)

        model = (payload.get("model") or "").strip()
        if not model:
            model = PROVIDER_DEFAULT_MODELS.get(provider, "")
        if not model:
            raise ModelServiceError("MODEL_REQUIRED", "وارد کردن نام دقیق مدل الزامی است.", 400)
        if len(model) > 128:
            raise ModelServiceError("MODEL_TOO_LONG", "نام مدل نباید بیش از ۱۲۸ نویسه باشد.", 400)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/\\-]{0,127}", model):
            raise ModelServiceError("MODEL_NAME_INVALID", "شناسهٔ مدل معتبر نیست.", 400)

        # Validate Base URL
        base_url = payload.get("base_url")
        validated_base_url = validate_provider_base_url(provider, base_url)

        # Resolve API Key
        profile_id = (payload.get("id") or "").strip()
        state = self._read_state(principal)
        existing = next((p for p in state.get("profiles", []) if p.get("id") == profile_id), None)

        api_key = payload.get("api_key")
        if api_key is None or api_key == "":
            api_key = existing.get("api_key", "") if existing else ""
        elif isinstance(api_key, str):
            api_key = api_key.strip()
        else:
            raise ModelServiceError("KEY_INVALID", "قالب کلید API نامعتبر است.", 400)

        if len(api_key) > 8192:
            raise ModelServiceError("KEY_TOO_LONG", "کلید API بیش از حد طولانی است.", 400)
        if api_key and api_key in model:
            raise ModelServiceError("KEY_LEAK_IN_MODEL", "کلید نباید در نام مدل تکرار شود.", 400)

        # Cloud providers require an API key
        if provider in ("openai", "anthropic", "gemini") and not api_key:
            raise ModelServiceError(
                "KEY_REQUIRED",
                f"برای ارائه‌دهندهٔ {provider} وارد کردن کلید API الزامی است.",
                400,
            )

        enabled = bool(payload.get("enabled", True))
        now_iso = datetime.now(timezone.utc).isoformat()

        if existing:
            existing.update({
                "name": name,
                "provider": provider,
                "model": model,
                "base_url": validated_base_url,
                "api_key": api_key,
                "enabled": enabled,
                "updated_at": now_iso,
            })
            saved_id = existing["id"]
        else:
            saved_id = profile_id or f"prof-{uuid.uuid4().hex[:12]}"
            new_profile = {
                "id": saved_id,
                "name": name,
                "provider": provider,
                "model": model,
                "base_url": validated_base_url,
                "api_key": api_key,
                "enabled": enabled,
                "is_default": False,
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            state.setdefault("profiles", []).append(new_profile)

        self._write_state(principal, state)
        return self.list_profiles(principal)

    def delete_profile(self, principal: Any, profile_id: str) -> dict[str, Any]:
        """Delete a profile, switching active to default-local if active was deleted."""
        state = self._read_state(principal)
        profiles = state.get("profiles", [])
        target = next((p for p in profiles if p.get("id") == profile_id), None)
        if not target:
            raise ModelServiceError("PROFILE_NOT_FOUND", "پروفایل مورد نظر یافت نشد.", 404)
        if target.get("is_default") and len(profiles) == 1:
            raise ModelServiceError("CANNOT_DELETE_LAST_DEFAULT", "نمی‌توان تنها اتصال پیش‌فرض محلی را حذف کرد.", 400)

        state["profiles"] = [p for p in profiles if p.get("id") != profile_id]
        if state.get("active_profile_id") == profile_id:
            # Fall back to default-local or first available profile
            fallback = next((p for p in state["profiles"] if p.get("is_default")), None)
            if not fallback and state["profiles"]:
                fallback = state["profiles"][0]
            state["active_profile_id"] = fallback["id"] if fallback else "default-local"

        self._write_state(principal, state)
        return self.list_profiles(principal)

    def set_active_profile(self, principal: Any, profile_id: str) -> dict[str, Any]:
        """Activate a profile for subsequent chat requests."""
        state = self._read_state(principal)
        target = next((p for p in state.get("profiles", []) if p.get("id") == profile_id), None)
        if not target:
            raise ModelServiceError("PROFILE_NOT_FOUND", "پروفایل مورد نظر برای گفتگو یافت نشد.", 404)
        if not target.get("enabled", True):
            raise ModelServiceError("PROFILE_DISABLED", "این اتصال در حال حاضر غیرفعال است؛ ابتدا آن را فعال کنید.", 400)

        state["active_profile_id"] = profile_id
        self._write_state(principal, state)
        return self.list_profiles(principal)

    def set_consent(self, principal: Any, consent: bool) -> dict[str, Any]:
        """Record explicit user acknowledgement for cloud data transmission."""
        state = self._read_state(principal)
        state["consent_given"] = bool(consent)
        self._write_state(principal, state)
        return {"status": "success", "consent_given": state["consent_given"]}

    def test_connection(self, principal: Any, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute a short synthetic test request without CRM or schema data. 15s timeout."""
        if not isinstance(payload, dict):
            raise ModelServiceError("CONFIG_INVALID", "پارامترهای آزمون اتصال نامعتبر است.", 400)

        profile_id = payload.get("id") or payload.get("profile_id")
        provider = (payload.get("provider") or "").strip().lower()
        model = (payload.get("model") or "").strip()
        base_url = payload.get("base_url")
        api_key = payload.get("api_key")

        # Resolve missing fields from existing saved profile if profile_id given
        if profile_id:
            saved = self.get_profile(principal, profile_id)
            if saved:
                if not provider:
                    provider = saved.get("provider", "local")
                if not model:
                    model = saved.get("model", "")
                if base_url is None:
                    base_url = saved.get("base_url")
                if api_key is None or api_key == "":
                    api_key = saved.get("api_key", "")

        if not provider:
            provider = "local"
        if provider not in SUPPORTED_PROVIDERS:
            raise ModelServiceError("PROVIDER_INVALID", "ارائه‌دهنده برای آزمون نامعتبر است.", 400)

        if not model:
            model = PROVIDER_DEFAULT_MODELS.get(provider, "")
        if not model:
            raise ModelServiceError("MODEL_REQUIRED", "نام مدل برای آزمون مشخص نشده است.", 400)

        validated_base_url = validate_provider_base_url(provider, base_url)
        started = time.perf_counter()
        timeout_sec = 15.0

        synthetic_prompt = "Say OK"

        try:
            if provider == "local":
                # Ollama health/tag probe with 15s timeout
                endpoint = f"{validated_base_url.rstrip('/')}/api/tags"
                with httpx.Client(timeout=timeout_sec, follow_redirects=False) as client:
                    resp = client.get(endpoint)
                    if resp.status_code != 200:
                        raise ModelServiceError(
                            "OLLAMA_ERROR",
                            f"سرویس Ollama در دسترس نیست (کد وضعیت: {resp.status_code}).",
                            503,
                        )
                    data = resp.json()
                    installed = [
                        (item.get("name") or item.get("model") or "").strip().lower()
                        for item in data.get("models", [])
                    ]
                    clean_m = model.strip().lower()
                    if clean_m and clean_m not in installed and f"{clean_m}:latest" not in installed:
                        raise ModelServiceError(
                            "OLLAMA_MODEL_NOT_FOUND",
                            f"مدل «{model}» در میان مدل‌های نصب‌شده در Ollama یافت نشد.",
                            404,
                        )
                latency_ms = int((time.perf_counter() - started) * 1000)
                return {
                    "status": "success",
                    "provider": "local",
                    "model": model,
                    "latency_ms": latency_ms,
                    "message": f"اتصال به Ollama برقرار شد و مدل «{model}» تأیید شد.",
                }

            if provider in ("openai", "custom"):
                if provider == "openai" and not api_key:
                    raise ModelServiceError("OPENAI_KEY_REQUIRED", "ورود کلید API OpenAI الزامی است.", 400)
                url = build_openai_chat_url(validated_base_url)
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "cline/1.0.0",
                }
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                test_payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "SELECT 1;"}],
                    "max_tokens": 16,
                    "temperature": 0.0,
                }
                with httpx.Client(timeout=timeout_sec, follow_redirects=False) as client:
                    resp = client.post(url, headers=headers, json=test_payload)
                    if resp.status_code == 400 and "responses" in resp.text.lower():
                        resp_url = url.replace("/chat/completions", "/responses")
                        resp_payload = {
                            "model": model,
                            "input": [{"role": "user", "content": "SELECT 1;"}],
                            "max_output_tokens": 16,
                        }
                        resp = client.post(resp_url, headers=headers, json=resp_payload)
                    if resp.status_code == 400 and "content-blocked" in resp.text.lower():
                        raise ModelServiceError("CONTENT_BLOCKED", "ارائه‌دهنده پیام را مسدود کرد (فیلتر محتوای غیرکد).", 400)
                    if resp.status_code in (401, 403):
                        if "unauthorized client" in resp.text.lower():
                            raise ModelServiceError("UNAUTHORIZED_CLIENT", "کلاینت توسط درگاه ارائه‌دهنده مسدود شده است.", 401)
                        raise ModelServiceError("AUTH_FAILED", "کلید API ارائه‌دهنده معتبر نیست (کد ۴۰۱).", 401)
                    if resp.status_code == 404:
                        raise ModelServiceError("MODEL_NOT_FOUND", f"مدل «{model}» در این آدرس یافت نشد (کد ۴۰۴).", 404)
                    if resp.status_code == 429:
                        raise ModelServiceError("QUOTA_EXHAUSTED", "سهمیه یا اعتبار حساب ارائه‌دهنده تمام شده یا محدودیت نرخ اعمال شده است (کد ۴۲۹).", 429)
                    if resp.status_code >= 400:
                        raise ModelServiceError("PROVIDER_ERROR", f"خطای ارائه‌دهنده با کد وضعیت {resp.status_code}.", resp.status_code)

                latency_ms = int((time.perf_counter() - started) * 1000)
                return {
                    "status": "success",
                    "provider": provider,
                    "model": model,
                    "latency_ms": latency_ms,
                    "message": f"اتصال به {provider} با مدل «{model}» با موفقیت برقرار شد.",
                }

            if provider == "anthropic":
                if not api_key:
                    raise ModelServiceError("ANTHROPIC_KEY_REQUIRED", "ورود کلید API برای Anthropic الزامی است.", 400)
                url = f"{validated_base_url.rstrip('/')}/v1/messages"
                headers = {
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                }
                test_payload = {
                    "model": model,
                    "max_tokens": 16,
                    "messages": [{"role": "user", "content": synthetic_prompt}],
                }
                with httpx.Client(timeout=timeout_sec, follow_redirects=False) as client:
                    resp = client.post(url, headers=headers, json=test_payload)
                    if resp.status_code in (401, 403):
                        raise ModelServiceError("ANTHROPIC_AUTH_FAILED", "کلید API برای Anthropic نامعتبر است یا دسترسی ندارد.", 401)
                    if resp.status_code == 404:
                        raise ModelServiceError("ANTHROPIC_MODEL_NOT_FOUND", f"مدل «{model}» در سرویس Anthropic در دسترس نیست.", 404)
                    if resp.status_code == 429:
                        raise ModelServiceError("ANTHROPIC_QUOTA", "اعتبار حساب Anthropic پایان یافته یا محدودیت نرخ درخواست فعال است.", 429)
                    if resp.status_code >= 400:
                        raise ModelServiceError("ANTHROPIC_ERROR", f"پاسخ خطا از Anthropic دریافت شد (کد {resp.status_code}).", resp.status_code)

                latency_ms = int((time.perf_counter() - started) * 1000)
                return {
                    "status": "success",
                    "provider": "anthropic",
                    "model": model,
                    "latency_ms": latency_ms,
                    "message": f"اتصال به Anthropic با مدل «{model}» موفقیت‌آمیز بود.",
                }

            if provider == "gemini":
                if not api_key:
                    raise ModelServiceError("GEMINI_KEY_REQUIRED", "ورود کلید API برای Google Gemini الزامی است.", 400)
                clean_model = model[7:] if model.startswith("models/") else model
                url = f"{validated_base_url.rstrip('/')}/v1beta/models/{clean_model}:generateContent"
                headers = {
                    "x-goog-api-key": api_key,
                    "Content-Type": "application/json",
                }
                test_payload = {
                    "contents": [{"role": "user", "parts": [{"text": synthetic_prompt}]}],
                    "generationConfig": {"maxOutputTokens": 16, "temperature": 0.0},
                }
                with httpx.Client(timeout=timeout_sec, follow_redirects=False) as client:
                    resp = client.post(url, headers=headers, json=test_payload)
                    if resp.status_code == 400:
                        raise ModelServiceError("GEMINI_INVALID_REQUEST", f"درخواست یا مدل «{model}» پذیرفته نشد.", 400)
                    if resp.status_code in (401, 403):
                        raise ModelServiceError("GEMINI_AUTH_FAILED", "کلید API برای Google Gemini نامعتبر است یا مجوز کافی ندارد.", 401)
                    if resp.status_code == 404:
                        raise ModelServiceError("GEMINI_MODEL_NOT_FOUND", f"مدل «{model}» در Google Gemini یافت نشد.", 404)
                    if resp.status_code == 429:
                        raise ModelServiceError("GEMINI_QUOTA", "سهمیه یا اعتبار حساب Gemini تمام شده است.", 429)
                    if resp.status_code >= 400:
                        raise ModelServiceError("GEMINI_ERROR", f"خطای سرویس Gemini با کد {resp.status_code}.", resp.status_code)

                latency_ms = int((time.perf_counter() - started) * 1000)
                return {
                    "status": "success",
                    "provider": "gemini",
                    "model": model,
                    "latency_ms": latency_ms,
                    "message": f"اتصال به Google Gemini با مدل «{model}» تأیید شد.",
                }

        except httpx.TimeoutException:
            raise ModelServiceError("TEST_TIMEOUT", "مهلت پاسخ ارائه‌دهنده به پایان رسید (بیش از ۱۵ ثانیه).", 504) from None
        except httpx.ConnectError:
            raise ModelServiceError("TEST_CONNECT_ERROR", "برقراری ارتباط با سرور ناموفق بود. اتصال شبکه یا آدرس را بررسی کنید.", 503) from None
        except httpx.TransportError as exc:
            raise ModelServiceError("TEST_TRANSPORT_ERROR", f"خطای شبکه در ارتباط با سرور: {type(exc).__name__}", 503) from None

        raise ModelServiceError("TEST_UNKNOWN_ERROR", "خطای پیش‌بینی‌نشده در آزمون اتصال.", 500)

    # ---- Legacy single-profile methods (kept for backward compatibility with existing tests) ----

    def read(self, principal: Any) -> dict[str, Any] | None:
        """Legacy compatibility: returns active Gemini profile or active profile."""
        state = self._read_state(principal)
        for p in state.get("profiles", []):
            if p.get("provider") == "gemini":
                return {
                    "provider": "gemini",
                    "model": p.get("model", ""),
                    "enabled": bool(p.get("enabled", False)),
                    "api_key": p.get("api_key", ""),
                }
        return None

    def public(self, principal: Any) -> dict[str, Any]:
        """Legacy compatibility + enhanced multi-profile overview."""
        active = self.get_active_profile(principal)
        profiles_info = self.list_profiles(principal)
        gemini_rec = self.read(principal)

        return {
            "provider": active.get("provider", "local"),
            "model": active.get("model", ""),
            "enabled": bool(active.get("enabled", True)),
            "key_present": bool(active.get("api_key")),
            "storage": "Windows DPAPI / backend",
            "scope": "current_message_only",
            "active_profile_id": profiles_info["active_profile_id"],
            "consent_given": profiles_info["consent_given"],
            "profiles": profiles_info["profiles"],
        }

    def save(self, principal: Any, payload: dict[str, Any]) -> dict[str, Any]:
        """Legacy compatibility: saves Gemini profile or saves profile."""
        if not isinstance(payload, dict):
            raise ModelServiceError("CLOUD_CONFIG_INVALID", "فیلدهای اتصال معتبر نیستند.", 400)

        # If payload has 'profiles' or full profile fields
        if payload.get("provider") == "gemini" and "id" not in payload:
            key = payload.get("api_key", "")
            if not key:
                previous = self.read(principal)
                key = previous["api_key"] if previous else ""
            if not key or len(key) > 8192 or key in str(payload.get("model", "")):
                raise ModelServiceError("CLOUD_KEY_INVALID", "کلید و نام مدل معتبر را در تنظیمات وارد کنید.", 400)

            # Update or insert gemini profile in state
            state = self._read_state(principal)
            gemini_p = next((p for p in state.get("profiles", []) if p.get("provider") == "gemini"), None)
            now_iso = datetime.now(timezone.utc).isoformat()
            if gemini_p:
                gemini_p.update({
                    "model": payload.get("model", "gemini-1.5-flash"),
                    "api_key": key,
                    "enabled": bool(payload.get("enabled", False)),
                    "updated_at": now_iso,
                })
            else:
                state.setdefault("profiles", []).append({
                    "id": "gemini-profile",
                    "name": "Google Gemini",
                    "provider": "gemini",
                    "model": payload.get("model", "gemini-1.5-flash"),
                    "base_url": OFFICIAL_GEMINI_BASE,
                    "api_key": key,
                    "enabled": bool(payload.get("enabled", False)),
                    "is_default": False,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                })
            if payload.get("enabled"):
                state["active_profile_id"] = "gemini-profile"
                state["consent_given"] = True
            self._write_state(principal, state)
            return self.public(principal)

        return self.save_profile(principal, payload)


def connection_models(models: list[dict], settings: Any, principal: Any) -> list[dict]:
    """Augment available model list with configured connection profiles."""
    try:
        store = CloudConnectionStore(settings)
        info = store.list_profiles(principal)
    except ModelServiceError:
        return [m for m in models if m.get("provider") != "gemini"]

    # Filter out placeholder gemini entries from base models
    rows = [m for m in models if m.get("provider") not in ("gemini", "openai", "anthropic", "custom")]

    for p in info.get("profiles", []):
        prov = p.get("provider")
        mod = p.get("model")
        if not mod:
            continue
        if prov == "local":
            continue  # local models are already enumerated from Ollama tags

        is_active = p.get("is_active", False)
        is_enabled = p.get("enabled", False)
        has_key = p.get("key_present", False)
        available = is_enabled and (has_key or prov == "custom")

        display_name = f"{mod} — {p.get('name')} ({prov})"
        reason = "" if available else ("کلید تنظیم نشده است" if not has_key else "اتصال غیرفعال است")

        rows.append({
            "id": mod,
            "provider": prov,
            "display": display_name,
            "available": available,
            "capabilities": ["chat", "text", "sql"],
            "reason": reason,
            "profile_id": p.get("id"),
            "is_active": is_active,
        })

    return rows
