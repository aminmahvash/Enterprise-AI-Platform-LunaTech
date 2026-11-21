"""Re-run the four modules that failed in the junction pass, inside an isolated
replica of the worktree backend, to separate harness/path artifacts from real
product failures. Same network posture: pyodbc blocked, dotenv blocked,
loopback-only sockets, live ports 18001/18004 refused.
"""
import ipaddress
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
REPLICA = AUDIT / "replica"
PY = Path(r"C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe")
MODULES = ["test_sql_agent_stabilization_dates", "test_crm_semantics_contract", "test_semantic_catalog_admin", "test_crm_semantics_contract"]

CHILD = r"""
import ipaddress, json, socket, sys, unittest
sys.path.insert(0, 'backend')
import test_offline_guard as g
scope = g.OfflineHarnessScope(); scope.install()
import os as _os; _os.environ["SQL_AGENT_ENABLED"] = "true"
from app.core.config import get_settings; get_settings.cache_clear()
orig = scope.orig_socket_connect
refused = []
def fc(s, a):
    host, port = a[0], a[1]
    try: lb = ipaddress.ip_address(host).is_loopback
    except ValueError: lb = host in ('localhost', '::1')
    if not lb or port in {18001, 18004, 8000, 5173}:
        refused.append((('loopback' if lb else 'EXTERNAL'), port)); raise g.ForbiddenOfflineAccessError('REFUSED')
    return orig(s, a)
socket.socket.connect = fc
import httpx
httpx.Client.send = scope.orig_httpx_client_send
httpx.AsyncClient.send = scope.orig_httpx_async_send
mod = sys.argv[1]
suite = unittest.defaultTestLoader.loadTestsFromName(mod)
out = open(sys.argv[2], 'w', encoding='utf-8')
r = unittest.TextTestRunner(verbosity=2, stream=out).run(suite)
errs = [{'test': f'{c.__class__.__name__}.{getattr(c,"_testMethodName","?")}', 'text': str(t)[:900]} for c, t in (r.errors + r.failures)]
print(json.dumps({'module': mod, 'run': r.testsRun, 'failures': len(r.failures), 'errors': len(r.errors),
                  'ok': r.wasSuccessful(), 'refused_egress': refused, 'detail': errs[:4]}))
scope.restore()
"""

rows = []
for m in MODULES:
    log = AUDIT / f"repc-{m}.txt"
    proc = subprocess.run([str(PY), "-B", "-c", CHILD, m, str(log)], cwd=str(REPLICA),
                          capture_output=True, text=True, timeout=600,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    line = [l for l in proc.stdout.strip().splitlines() if l.startswith("{")]
    rows.append(json.loads(line[-1]) if line else {"module": m, "fatal": (proc.stderr or "")[-400:]})
    r = rows[-1]
    print(f"{m:38s} {'OK' if r.get('ok') else 'FAIL'} run={r.get('run')} F={r.get('failures')} E={r.get('errors')}")

AUDIT.joinpath("replica-rerun-2.json").write_text(json.dumps(
    {"ran_at_utc": datetime.now(timezone.utc).isoformat(), "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
