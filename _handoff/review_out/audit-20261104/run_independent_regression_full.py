"""Independent reproduction of the recorded 226-test offline regression claim.

Runs each recorded regression module as its own subprocess, from the worktree
root, with an audit-level network filter:
  - pyodbc.connect blocked            -> CRM unreachable
  - dotenv load blocked              -> real .env secrets never read
  - SQL_HOST neutralized, keys empty  -> no live provider target
  - socket.connect allowed only on loopback, refused on 18001/18004/8000/5173
    so the two live servers cannot be touched or billed
Each child installs the filter before importing the app; refused attempts are
counted and reported. Bytecode writing is disabled so nothing lands in the repo.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

WORKTREE = Path(r"C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree")
AUDIT = Path(__file__).resolve().parent
PY = Path(r"C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe")
RECORDED = AUDIT / "recorded-regression-list.json"

CHILD = r"""
import ipaddress, json, os, socket, sys, unittest
sys.path.insert(0, 'backend')
import test_offline_guard as g
scope = g.OfflineHarnessScope(); scope.install()
import os as _os; _os.environ['SQL_AGENT_ENABLED'] = 'true'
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
try:
    suite = unittest.defaultTestLoader.loadTestsFromName(mod)
    out = open(sys.argv[2], 'w', encoding='utf-8')
    r = unittest.TextTestRunner(verbosity=1, stream=out).run(suite)
    print(json.dumps({'module': mod, 'run': r.testsRun, 'failures': len(r.failures),
                      'errors': len(r.errors), 'skipped': len(r.skipped), 'ok': r.wasSuccessful(),
                      'refused_egress': refused, 'guard_attempts': len(g.FORBIDDEN_ACCESS_ATTEMPTS),
                      'first_error': str(r.errors[0][1])[:300] if r.errors else (str(r.failures[0][1])[:300] if r.failures else '')}))
except Exception as e:
    print(json.dumps({'module': mod, 'fatal': type(e).__name__ + ': ' + str(e)[:200]}))
scope.restore()
"""

recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
modules = [e["file"].removesuffix(".py") for e in recorded]
rows = []
for m in modules:
    log = AUDIT / f"full-{m}.txt"
    proc = subprocess.run(
        [str(PY), "-B", "-c", CHILD, m, str(log)],
        cwd=str(AUDIT / "replica"), capture_output=True, text=True, timeout=600,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    line = [l for l in proc.stdout.strip().splitlines() if l.startswith("{")]
    rows.append(json.loads(line[-1]) if line else {"module": m, "fatal": (proc.stderr or proc.stdout)[-300:]})
    r = rows[-1]
    print(f"{m:42s} {'OK ' if r.get('ok') else 'FAIL'} run={r.get('run')} F={r.get('failures')} E={r.get('errors')} {r.get('fatal','')[:80]}")

total_run = sum(r.get("run", 0) or 0 for r in rows)
summary = {
    "ran_at_utc": datetime.now(timezone.utc).isoformat(),
    "modules_recorded": len(recorded),
    "modules_executed": len(rows),
    "total_tests_run": total_run,
    "failed_modules": [r["module"] for r in rows if not r.get("ok")],
    "egress_refused_total": sum(len(r.get("refused_egress", [])) for r in rows),
    "rows": rows,
}
(AUDIT / "independent-regression-full.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
print("TOTAL tests run:", total_run, "| failed modules:", summary["failed_modules"], "| egress refused:", summary["egress_refused_total"])
