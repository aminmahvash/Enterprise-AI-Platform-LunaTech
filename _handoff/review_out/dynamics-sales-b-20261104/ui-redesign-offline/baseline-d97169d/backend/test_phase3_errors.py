"""Phase 3 safe-error + logging audit (synthetic, isolated).

Run: backend\\.venv\\Scripts\\python.exe backend\\test_phase3_errors.py

Covers mission §7: chat/chat_stream error paths, ChatService error events,
the global exception handler, the access-log middleware, startup audit /
warm-up wiring (with synthetic substitutes), file-error validation, and
the former record=None/record.filename crash. Raw internals (tracebacks,
SQL/parameters, connection strings, file content) must never reach API
responses or ordinary logs; diagnostics stay non-sensitive and traceable
via stable codes + request ids. No real SQL/model/network.
"""

from __future__ import annotations

import logging
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, "backend")

import test_phase3_verify as V  # noqa: E402
from test_golden import build_chat_service  # noqa: E402

FAILURES: list[str] = []


def check(label, actual, expected):
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label, cond, detail=""):
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:240]}")
        FAILURES.append(label)


class _LogCapture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def _app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


def _file_stubs():
    """Stub set where the global-SQL fallback yields None so the real file
    branch (record lookup) is exercised instead of the model path."""
    return (
        patch.object(V._S, "_mapping", V._mapping),
        patch.object(V._S, "_execute", V._fake_execute),
        patch.object(V._S, "_sql", lambda self: V._FakeSqlClient()),
        patch.object(V.Company360Service, "_read", V._company_read),
        patch("app.services.chat_service.ChatService._maybe_answer_global_sql",
              return_value=None),
    )


def test_record_none_safe():
    print("E1) missing file id -> safe ValueError, no AttributeError")
    with V._stubs():
        V.clear_optionset_cache()
        from app.services.incident_sql import _ENTITY_LIST_CACHE
        _ENTITY_LIST_CACHE.clear()
        try:
            p1, p2, p3, p4, p5 = _file_stubs()
            with p1, p2, p3, p4, p5:
                service = build_chat_service()
                try:
                    # Stream file branch (the fixed record.filename-on-None
                    # site): DOCUMENT_RAG yields no direct result, so the
                    # real record lookup runs.
                    list(service.stream_ask("متن فایل را بگو", session_id=None,
                                            file_ids=["no-such-file"], request_id="e1"))
                    check_true("raises", False, "")
                except ValueError as exc:
                    check("fixed message", str(exc), "فایل «no-such-file» یافت نشد.")
                except AttributeError:
                    check_true("no AttributeError", False, "record.filename on None")
        finally:
            _ENTITY_LIST_CACHE.clear()
            V.clear_optionset_cache()


def test_api_value_error_shape():
    print("E2) API 400 shape + ordinary logs carry no args")
    from starlette.testclient import TestClient
    service = build_chat_service()
    client = TestClient(_app(service), raise_server_exceptions=False)
    capture = _LogCapture()
    chat_logger = logging.getLogger("app.api.chat")
    chat_logger.addHandler(capture)
    try:
        p1, p2, p3, p4, p5 = _file_stubs()
        with p1, p2, p3, p4, p5:
            r = client.post("/api/chat", json={"question": "متن فایل را بگو",
                                               "session_id": str(uuid.uuid4()),
                                               "file_ids": ["no-such-file"]})
    finally:
        chat_logger.removeHandler(capture)
    check("status 400", r.status_code, 400)
    check_true("fixed detail", "یافت نشد" in r.text, r.text[:200])
    check_true("no traceback in body", "Traceback" not in r.text, r.text[:200])
    error_recs = [rec for rec in capture.records if rec.levelno >= logging.ERROR]
    check_true("logged", len(error_recs) >= 1, "")
    check_true("no args in ordinary log",
               all("no-such-file" not in (rec.getMessage() or "") for rec in error_recs),
               [rec.getMessage()[:120] for rec in error_recs])


def test_unhandled_handler_generic():
    print("E3) global handler never reflects internals")
    import app.main as main_module
    from fastapi import FastAPI
    from fastapi.testclient import TestClient as TC  # noqa: F401 (documents client parity)

    from starlette.testclient import TestClient
    from app.main import create_app

    real_audit = main_module.service_status.audit_services
    calls = []
    main_module.service_status.audit_services = lambda: calls.append(1) or {}
    from app.core.config import get_settings
    settings = get_settings()
    saved_warmup = settings.ollama_warmup_enabled
    settings.ollama_warmup_enabled = False
    try:
        app = create_app()
        # Lifespan (startup audit + warm-up wiring) runs only inside the
        # client context manager; bare clients never trigger it.
        with TestClient(app, raise_server_exceptions=False) as client:
            check_true("audit ran once", calls == [1], calls)

            @app.get("/__boom_test_only")
            async def _boom():
                raise RuntimeError("synthetic secret TRACEBACK marker SQL [dbo].[x]")

            r = client.get("/__boom_test_only")
            check("status 500", r.status_code, 500)
            body = r.text
            check_true("generic detail", "خطای داخلی سرور" in body, body[:200])
            for needle in ("TRACEBACK", "[dbo].[x]", "RuntimeError"):
                check_true(f"no leak {needle}", needle not in body, body[:200])
            r2 = client.get("/no-such-route-xyz")
            check("404 intact", r2.status_code, 404)
            r3 = client.get("/")
            check("root 200", r3.status_code, 200)
    finally:
        main_module.service_status.audit_services = real_audit
        settings.ollama_warmup_enabled = saved_warmup


def test_model_error_codes():
    print("E4) provider error mapping carries codes, no raw text")
    import httpx
    service = build_chat_service()
    sid = str(uuid.uuid4())

    def _raising_provider(exc):
        from types import SimpleNamespace

        def _gen(messages, system=None, max_tokens=None, **kwargs):
            raise exc
            yield

        return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                               stream_chat=_gen)

    def _case(exc, code, fragment):
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_raising_provider(exc)):
                events = list(service.stream_ask("سلام", session_id=sid,
                                                 request_id=f"e4-{uuid.uuid4().hex[:6]}"))
        err = next((e for e in events if e.get("type") == "error"), {})
        check(f"{code} code", err.get("code"), code)
        check_true(f"{code} generic", fragment in (err.get("message") or ""), err)
        check_true(f"{code} no raw", "secret-marker" not in str(err), str(err)[:200])

    req = httpx.Request("POST", "http://synthetic.invalid/x")
    _case(httpx.ConnectError("secret-marker-conn"), "model_connect_error", "اتصال")
    _case(httpx.ReadTimeout("secret-marker-timeout"), "model_timeout", "مهلت")
    _case(httpx.RemoteProtocolError("secret-marker-remote"), "model_disconnect", "ناگهانی")
    _case(httpx.HTTPStatusError("secret-marker-http", request=req,
                                response=httpx.Response(500, request=req)),
          "model_http_error", "سرویس model")


def main():
    test_record_none_safe()
    test_api_value_error_shape()
    test_unhandled_handler_generic()
    test_model_error_codes()
    print(f"ERRORS: {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
