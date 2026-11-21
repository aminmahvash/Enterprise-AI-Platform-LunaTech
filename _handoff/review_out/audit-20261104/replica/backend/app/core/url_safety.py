"""URL validation, normalization, and SSRF protection for model providers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit

from app.providers.base import ModelServiceError

# Metadata service IP / hostnames that must always be blocked
_BLOCKED_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "metadata.google.internal",
    "100.100.100.200",
    "169.254.170.2",
    "instance-data",
})

# Official base URLs for cloud providers
OFFICIAL_OPENAI_BASE = "https://api.openai.com/v1"
OFFICIAL_ANTHROPIC_BASE = "https://api.anthropic.com"
OFFICIAL_GEMINI_BASE = "https://generativelanguage.googleapis.com"
OFFICIAL_OLLAMA_BASE = "http://127.0.0.1:11434"

# Default approved intranet/loopback destinations for Custom endpoints
DEFAULT_ALLOWED_CUSTOM_LOCAL_HOSTS = frozenset({
    "127.0.0.1",
    "localhost",
    "::1",
})


def is_private_or_loopback_ip(ip_str: str) -> bool:
    """Check if an IP string belongs to private, loopback, link-local, or reserved ranges."""
    try:
        ip = ipaddress.ip_address(ip_str)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return False


def resolve_and_check_ssrf(
    hostname: str,
    allow_local: bool = False,
    extra_allowed_hosts: set[str] | None = None,
) -> None:
    """Resolve hostname and ensure it does not target cloud metadata or unapproved private networks."""
    lower_host = hostname.strip().lower()
    if lower_host in _BLOCKED_METADATA_HOSTS:
        raise ModelServiceError(
            "SSRF_METADATA_BLOCKED",
            "دسترسی به سرویس‌های metadata ابری غیرمجاز است.",
            400,
        )

    allowed = set(DEFAULT_ALLOWED_CUSTOM_LOCAL_HOSTS) if allow_local else set()
    if extra_allowed_hosts:
        allowed.update(h.lower() for h in extra_allowed_hosts)

    if lower_host in allowed:
        return

    # Check if host is a literal IP address
    if is_private_or_loopback_ip(lower_host):
        if not allow_local:
            raise ModelServiceError(
                "SSRF_PRIVATE_NETWORK_BLOCKED",
                f"دسترسی به آدرس خصوصی یا داخلی «{lower_host}» بدون تأیید صریح مجاز نیست.",
                400,
            )
        return

    # Try DNS resolution to check resolved IP
    try:
        infos = socket.getaddrinfo(lower_host, None)
        for family, _, _, _, sockaddr in infos:
            ip_str = sockaddr[0]
            if ip_str in _BLOCKED_METADATA_HOSTS:
                raise ModelServiceError(
                    "SSRF_METADATA_BLOCKED",
                    "دسترسی به سرویس‌های metadata ابری غیرمجاز است.",
                    400,
                )
            if is_private_or_loopback_ip(ip_str) and lower_host not in allowed:
                raise ModelServiceError(
                    "SSRF_PRIVATE_NETWORK_BLOCKED",
                    f"دامنه «{lower_host}» به آدرس خصوصی «{ip_str}» اشاره دارد که مجاز نیست.",
                    400,
                )
    except socket.gaierror:
        # If DNS cannot resolve right now, we allow save but test connection will catch network failure
        pass


def validate_provider_base_url(
    provider: str,
    base_url: str | None,
    allowed_local_hosts: set[str] | None = None,
) -> str:
    """Validate and normalize base_url according to provider type and security rules."""
    prov = (provider or "").strip().lower()
    url = (base_url or "").strip()

    if prov == "local":
        if not url:
            return OFFICIAL_OLLAMA_BASE
        try:
            parsed = urlsplit(url)
        except Exception:
            raise ModelServiceError("INVALID_URL", "آدرس سرویس محلی نامعتبر است.", 400) from None

        if parsed.scheme not in ("http", "https"):
            raise ModelServiceError("INVALID_URL_SCHEME", "آدرس سرویس محلی باید با http یا https باشد.", 400)
        if parsed.username or parsed.password:
            raise ModelServiceError("INVALID_URL_CREDENTIALS", "قرار دادن نام‌کاربری و رمز در آدرس ممنوع است.", 400)
        if parsed.query or parsed.fragment:
            raise ModelServiceError("INVALID_URL_PARAMS", "آدرس سرویس نباید شامل پارامتر یا hash باشد.", 400)

        host = (parsed.hostname or "").lower()
        if host in _BLOCKED_METADATA_HOSTS:
            raise ModelServiceError("SSRF_METADATA_BLOCKED", "دسترسی به سرویس metadata غیرمجاز است.", 400)
        return url.rstrip("/")

    if prov == "openai":
        return OFFICIAL_OPENAI_BASE

    if prov == "anthropic":
        return OFFICIAL_ANTHROPIC_BASE

    if prov == "gemini":
        return OFFICIAL_GEMINI_BASE

    if prov == "custom":
        if not url:
            raise ModelServiceError("CUSTOM_URL_REQUIRED", "برای اتصال Custom واردکردن Base URL الزامی است.", 400)
        try:
            parsed = urlsplit(url)
        except Exception:
            raise ModelServiceError("INVALID_URL", "آدرس Base URL برای Custom نامعتبر است.", 400) from None

        if parsed.scheme not in ("http", "https"):
            raise ModelServiceError("INVALID_URL_SCHEME", "آدرس Custom باید با http یا https شروع شود.", 400)
        host = (parsed.hostname or "").lower()
        if not host:
            raise ModelServiceError("INVALID_URL_HOST", "نام میزبان در Base URL نامعتبر است.", 400)
        if parsed.scheme == "http" and not is_private_or_loopback_ip(host) and host not in DEFAULT_ALLOWED_CUSTOM_LOCAL_HOSTS:
            raise ModelServiceError("HTTPS_REQUIRED", "برای سرویس‌های ابری، پروتکل امن HTTPS الزامی است.", 400)
        if parsed.username or parsed.password:
            raise ModelServiceError("INVALID_URL_CREDENTIALS", "قرار دادن نام‌کاربری و رمز در URL مجاز نیست.", 400)
        if parsed.query or parsed.fragment:
            raise ModelServiceError("INVALID_URL_PARAMS", "Base URL نباید شامل پارامترهای query یا fragment باشد.", 400)

        # SSRF checks
        resolve_and_check_ssrf(host, allow_local=True, extra_allowed_hosts=allowed_local_hosts)
        return clean_openai_base_url(url)

    raise ModelServiceError("INVALID_PROVIDER", f"ارائه‌دهنده «{provider}» نامعتبر است.", 400)


def clean_openai_base_url(url: str) -> str:
    """Normalize base URL for OpenAI-compatible endpoints, eliminating duplicate /v1/v1 or trailing slashes."""
    u = (url or "").strip().rstrip("/")
    if u.endswith("/chat/completions"):
        u = u[:-len("/chat/completions")].rstrip("/")
    # Eliminate any duplicate /v1/v1 occurrences
    while re.search(r"/v1/v1(/|$)", u):
        u = re.sub(r"/v1/v1(/|$)", r"/v1\1", u).rstrip("/")
    return u


def build_openai_chat_url(base_url: str) -> str:
    """Build the exact chat/completions URL without producing /v1/v1."""
    clean = clean_openai_base_url(base_url)
    if clean.endswith("/v1"):
        return f"{clean}/chat/completions"
    return f"{clean}/v1/chat/completions"
