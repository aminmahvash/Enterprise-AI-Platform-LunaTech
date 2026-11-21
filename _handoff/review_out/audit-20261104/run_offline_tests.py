"""Read-only auditor harness: run selected offline contract tests from the 18004 worktree.

Guards (socket/pyodbc/httpx/dotenv) are installed before any app import, so any
attempt to reach a network provider, the CRM database, or to load .env fails fast.
Nothing in the audited trees is written; all outputs land in this audit directory.
"""
import io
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

MODULES = [
    "test_sql_agent_validator_contract",
    "test_owner_delivery_contract",
    "test_sales_document_read",
    "test_owner_semantic_followups",
    "test_stage2_security",
    "test_owner_browser_replay",
    "test_owner_isolated_state",
]

results = []
for name in MODULES:
    entry = {"module": name}
    blocked_before = len(guard.FORBIDDEN_ACCESS_ATTEMPTS)
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        log_path = AUDIT_DIR / f"log-{name}.txt"
        with open(log_path, "w", encoding="utf-8") as log_stream:
            runner = unittest.TextTestRunner(verbosity=2, stream=log_stream)
            outcome = runner.run(suite)
        entry.update(
            testsRun=outcome.testsRun,
            failures=len(outcome.failures),
            errors=len(outcome.errors),
            skipped=len(outcome.skipped),
            ok=outcome.wasSuccessful(),
            detail=[f"{c.__class__.__name__}.{getattr(c, '_testMethodName', '?')}" for c, _ in (outcome.failures + outcome.errors)],
            blocked_during_run=len(guard.FORBIDDEN_ACCESS_ATTEMPTS) - blocked_before,
            log_tail=log_path.read_text(encoding="utf-8")[-2500:],
        )
    except Exception as exc:  # noqa: BLE001
        entry.update(ok=False, fatal=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc(limit=6))
    results.append(entry)

attempts = [
    {"type": a["type"], "method": a["method"], "stack": str(a.get("stack"))[:200]}
    for a in guard.FORBIDDEN_ACCESS_ATTEMPTS
]

payload = {
    "ran_at_utc": datetime.now(timezone.utc).isoformat(),
    "source_worktree": str(BACKEND),
    "cwd": os.getcwd(),
    "offline_guard_installed": scope.is_active,
    "forbidden_access_attempts": attempts,
    "modules": results,
}
out = AUDIT_DIR / "offline-test-results.json"
out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps({k: payload[k] for k in ("forbidden_access_attempts",)}, indent=2))
for r in results:
    print(r.get("module"), "ok" if r.get("ok") else "FAIL", r.get("testsRun"), "F", r.get("failures"), "E", r.get("errors"))
scope.cleanup() if hasattr(scope, "cleanup") else None
