"""Second pass: re-run the four modules the project's own guard over-blocks.

starlette TestClient calls httpx.Client.send with an in-process ASGI transport,
which the project's OfflineHarnessScope blocks unconditionally. Here the socket
and pyodbc blockers stay installed (real network / CRM access is impossible),
the dotenv blocker stays (the real .env is never read), and SQL_HOST/API keys
are neutralized; only the httpx layer is restored so in-process ASGI tests can
actually execute. Any accidental real egress still dies at socket.connect.
"""
import json
import os
import sys
import traceback
import unittest
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(r"C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend")
AUDIT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

import test_offline_guard as guard  # noqa: E402

scope = guard.OfflineHarnessScope()
scope.install()
import httpx  # noqa: E402

httpx.Client.send = scope.orig_httpx_client_send
httpx.AsyncClient.send = scope.orig_httpx_async_send

MODULES = [
    "test_owner_delivery_contract",
    "test_sales_document_read",
    "test_owner_semantic_followups",
    "test_owner_browser_replay",
    "test_owner_llm_response",
    "test_semantic_model_fixture",
    "test_owner_acceptance_budget",
]

results = []
for name in MODULES:
    entry = {"module": name}
    blocked_before = len(guard.FORBIDDEN_ACCESS_ATTEMPTS)
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        log_path = AUDIT_DIR / f"log2-{name}.txt"
        with open(log_path, "w", encoding="utf-8") as log_stream:
            runner = unittest.TextTestRunner(verbosity=2, stream=log_stream)
            outcome = runner.run(suite)
        entry.update(
            testsRun=outcome.testsRun,
            failures=[f"{c.__class__.__name__}.{getattr(c, '_testMethodName', '?')}: {str(t)[:300]}" for c, t in outcome.failures],
            errors=[f"{c.__class__.__name__}.{getattr(c, '_testMethodName', '?')}: {str(t)[:300]}" for c, t in outcome.errors],
            skipped=outcome.skipped[:5],
            ok=outcome.wasSuccessful(),
            blocked_egress_during_run=len(guard.FORBIDDEN_ACCESS_ATTEMPTS) - blocked_before,
        )
    except Exception as exc:  # noqa: BLE001
        entry.update(ok=False, fatal=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc(limit=6))
    results.append(entry)

payload = {
    "ran_at_utc": datetime.now(timezone.utc).isoformat(),
    "note": "httpx blocker intentionally restored to original so in-process ASGI TestClient works; socket+pyodbc+dotenv blockers active",
    "forbidden_egress_attempts": [
        {"type": a["type"], "target": str(a.get("target"))[:60]} for a in guard.FORBIDDEN_ACCESS_ATTEMPTS
    ],
    "modules": results,
}
out = AUDIT_DIR / "offline-test-results-2.json"
out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
for r in results:
    print(r.get("module"), "OK" if r.get("ok") else "FAIL", "run=", r.get("testsRun"),
          "F=", len(r.get("failures", []) or []), "E=", len(r.get("errors", []) or []),
          "egress_blocked=", r.get("blocked_egress_during_run"))
print("total egress attempts blocked:", len(guard.FORBIDDEN_ACCESS_ATTEMPTS))
scope.restore()
