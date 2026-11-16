"""Bounded recovery of a single provider stage in an owner request."""
from contextlib import contextmanager
from contextvars import ContextVar
from random import uniform
from time import sleep

import httpx

from app.core.request_lifetime import current
from app.providers.base import ModelServiceError
from app.sql_agent.trace import event

_progress = ContextVar("owner_provider_progress", default=None)
FORMAT_CODES = {"MODEL_JSON_INVALID", "GEMINI_INVALID_JSON", "GEMINI_INVALID_RESPONSE"}
NETWORK_CODES = {"GEMINI_TIMEOUT", "OPENAI_TIMEOUT", "GEMINI_UNAVAILABLE",
                 "OPENAI_CONNECT_ERROR", "OPENAI_NETWORK_ERROR", "PROVIDER_NETWORK_TIMEOUT"}
CONFIG_CODES = {"GEMINI_KEY_MISSING", "GEMINI_TIMEOUT_INVALID", "LOCAL_PROVIDER_LIMIT"}
BUSY_MESSAGE = "سرویس هوش مصنوعی الان شلوغ است"


@contextmanager
def retry_progress(send):
    token = _progress.set(send)
    try:
        yield
    finally:
        _progress.reset(token)


def transient(error):
    return (error.code in NETWORK_CODES
            or error.status_code in {429, 503} and error.code not in CONFIG_CODES)


def run_model_stage(send, *, stage, request_id, cloud):
    """Retry the same delegate and input, sharing a twenty-second backoff budget."""
    lifetime = current()
    remaining_wait = 20.0
    repair = False
    for attempt in range(1, 4 if cloud else 2):
        try:
            try:
                result = send(repair)
            except httpx.TimeoutException:
                raise ModelServiceError("PROVIDER_NETWORK_TIMEOUT", BUSY_MESSAGE, 504) from None
        except ModelServiceError as error:
            code = error.status_code
            if error.code in FORMAT_CODES:
                reason = "json_format"
            elif transient(error):
                reason = "provider_temporary"
            else:
                reason = "provider_error"
            event(request_id, "provider_stage_attempt", stage=stage, attempt=attempt, status_code=code, reason=reason)
            if not cloud or attempt == 3 or reason == "provider_error" or (reason == "json_format" and repair):
                raise
            limit = less_than_lifetime(remaining_wait, lifetime)
            retry_after = getattr(error, "retry_after_seconds", None)
            delay = max((1, 3)[attempt - 1] + uniform(-0.25, 0.25), retry_after or 0.0)
            if delay > limit:
                raise
            remaining_wait -= delay
            if reason == "json_format":
                repair = True
            if progress := _progress.get():
                progress(attempt + 1)
            event(request_id, "provider_stage_retry", stage=stage, attempt=attempt + 1,
                  status_code=code, delay_seconds=round(delay, 3), reason=reason)
            lifetime.wait(delay) if lifetime is not None else sleep(delay)
        else:
            event(request_id, "provider_stage_attempt", stage=stage, attempt=attempt, status_code=200)
            return result


def less_than_lifetime(wait, lifetime):
    return min(wait, max(0, lifetime.remaining() - 0.1)) if lifetime is not None else wait
