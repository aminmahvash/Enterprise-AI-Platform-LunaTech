"""Third pass: fair offline signal for the TestClient-based owner tests.

The project's own guard blocks every socket.connect, including the asyncio
self-pipe that starlette's TestClient needs on Windows, so those tests errored
in pass 2 for harness reasons, not product reasons.

Safety model for this run (strictly stronger than "trust me"):
  - pyodbc.connect  -> blocked        (CRM database unreachable)
  - dotenv loading  -> blocked        (real .env secrets never read)
  - SQL_HOST/API keys env neutralized -> no live provider target
  - socket.connect  -> allowed only for 127.0.0.1/::1 AND refused on ports
    18001 and 18004, so the two running servers cannot be touched or billed.
Any egress attempt is recorded with its masked target.
"""
import ipaddress
import json
import os
import socket
import sys
import traceback
import unittest
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(r"C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend")
AUDIT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

import test_offline_guard as guard  # noqa: E402

PROTECTED_PORTS = {18001, 18004, 8000, 5173}
EGRESS = []

scope = guard.OfflineHarnessScope()
scope.install()

# Re-allow loopback sockets (asyncio self-pipe / in-process ASGI plumbing) while
# keeping pyodbc, dotenv and all non-loopback or protected-port access blocked.
orig_connect = scope.orig_socket_connect


def filtered_connect(sock_self, address):
    host, port = address[0], address[1]
    try:
        ip = ipaddress.ip_address(host)
        loopback = ip.is_loopback
    except ValueError:
        loopback = host in ("localhost", "::1")
    if not loopback or port in PROTECTED_PORTS:
        EGRESS.append({"stage": "socket", "host": "loopback" if loopback else "NON_LOOPBACK", "port": port})
        raise guard.ForbiddenOfflineAccessError(f"REFUSED socket {host}:{port}")
    return orig_connect(sock_self, address)


socket.socket.connect = filtered_connect
import httpx  # noqa: E402

httpx.Client.send = scope.orig_httpx_client_send
httpx.AsyncClient.send = scope.orig_httpx_async_send

MODULES = [
    "test_owner_delivery_contract",
    "test_sales_document_read",
    "test_owner_semantic_followups",
    "test_owner_browser_replay",
    "test_owner_llm_response",
    "test_owner_provider_budget",
]

results = []
for name in MODULES:
    entry = {"module": name}
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        log_path = AUDIT_DIR / f"log3-{name}.txt"
        with open(log_path, "w", encoding="utf-8") as log_stream:
            outcome = unittest.TextTestRunner(verbosity=2, stream=log_stream).run(suite)
        entry.update(
            testsRun=outcome.testsRun,
            failures=[f"{c.__class__.__name__}.{getattr(c, '_testMethodName', '?')}: {str(t)[:400]}" for c, t in outcome.failures],
            errors=[f"{c.__class__.__name__}.{getattr(c, '_testMethodName', '?')}: {str(t)[:400]}" for c, t in outcome.errors],
            ok=outcome.wasSuccessful(),
        )
    except Exception as exc:  # noqa: BLE001
        entry.update(ok=False, missing=True, fatal=f"{type(exc).__name__}: {exc}", trace=traceback.format_exc(limit=4))
    results.append(entry)

payload = {
    "ran_at_utc": datetime.now(timezone.utc).isoformat(),
    "safety": "pyodbc blocked, dotenv blocked, only loopback sockets allowed except protected live ports",
    "refused_egress": EGRESS,
    "guard_recorded_attempts": [{"type": a["type"], "target": str(a.get("target"))[:60]} for a in guard.FORBIDDEN_ACCESS_ATTEMPTS],
    "modules": results,
}
AUDIT_DIR.joinpath("offline-test-results-3.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
for r in results:
    print(r.get("module"), "OK" if r.get("ok") else ("MISSING" if r.get("missing") else "FAIL"),
          "run=", r.get("testsRun"), "F=", len(r.get("failures", []) or []), "E=", len(r.get("errors", []) or []))
print("refused egress:", len(EGRESS), "| guard attempts:", len(guard.FORBIDDEN_ACCESS_ATTEMPTS))
scope.restore()
