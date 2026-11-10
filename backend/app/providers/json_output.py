"""Opt-in extraction for a provider reply whose envelope is checked by its caller."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import re

_wrapped_json = ContextVar("accept_wrapped_provider_json", default=False)


@contextmanager
def allow_wrapped_json():
    token = _wrapped_json.set(True)
    try:
        yield
    finally:
        _wrapped_json.reset(token)


def wrapped_json_allowed():
    return _wrapped_json.get()


def first_object(content):
    if not isinstance(content, str) or len(content) > 12000:
        raise ValueError("model_json")
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", content):
        try:
            value, _ = decoder.raw_decode(content, match.start())
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("model_json")


def safe_model_excerpt(content):
    from app.sql_agent.record_analysis import clean_text

    if not isinstance(content, str):
        return ""
    text = clean_text(content)
    text = re.sub(
        r'(?i)("(?:password|pwd|api[_ -]?key|secret|access[_ -]?token|connection[_ -]?string)"\s*:\s*)"[^"\r\n]*"',
        r'\1"[REDACTED]"', text,
    )
    return text[:2000]
