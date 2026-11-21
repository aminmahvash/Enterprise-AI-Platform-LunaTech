"""Regression test for the SSE exception mapper.

Run from project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_stream_error_mapping.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "backend")

import httpx

from app.api.chat import _stream_error_component


def main() -> int:
    cases = (
        (httpx.ConnectError("connection refused"), "HTTP_CLIENT"),
        (httpx.ReadTimeout("timed out"), "OLLAMA_OR_CLOUD"),
        (RuntimeError("original producer error"), "FASTAPI"),
    )
    for exc, expected in cases:
        actual = _stream_error_component(exc)
        if actual != expected:
            print(f"FAIL expected={expected} actual={actual}")
            return 1
        print(f"PASS {type(exc).__name__} -> {actual}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
