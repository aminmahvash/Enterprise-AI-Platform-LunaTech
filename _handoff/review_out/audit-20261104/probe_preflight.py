"""One masked read-only preflight probe: prints only exception class + SQLSTATE, never DSN/credentials."""
import os, sys, json, pathlib, logging
logging.disable(logging.CRITICAL)
CANON = pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech')
ROOT = pathlib.Path('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree')
OUT = pathlib.Path('C:/Lunatech/review_out/dynamics-sales-b-20261104')

sys.path.insert(0, str(CANON / 'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
sys.path.insert(0, str(ROOT / 'backend'))
env = dict(os.environ)
env.update({k: v for k, v in dotenv_values(CANON / '.env').items() if v is not None})
env['LUNATECH_OWNER_STATE_DIR'] = json.loads((OUT / 'isolated-state.json').read_text())['path']
env['LUNATECH_ACCEPTANCE_BUDGET'] = str(OUT / 'acceptance-budget.json')
env['PYTHONIOENCODING'] = 'utf-8'
for k, v in env.items():
    if k not in os.environ or os.environ[k] != v:
        os.environ[k] = v

from app.core.config import get_settings
settings = get_settings()

# Report only the host/port part of the targets, never the credential material.
def host_of(value):
    if not isinstance(value, str) or not value.strip():
        return '(empty)'
    parts = dict()
    for chunk in value.split(';'):
        if '=' in chunk:
            k, v = chunk.split('=', 1)
            parts[k.strip().lower()] = v.strip()
    server = parts.get('server') or parts.get('host') or '(no server key)'
    return 'keys=%s server=%s' % (','.join(sorted(parts)) or '-', server)

print('SQL_AGENT_ENABLED =', getattr(settings, 'sql_agent_enabled', None))
print('readonly dsn shape:', host_of(settings.sql_agent_readonly_dsn))
print('general dsn shape :', host_of(getattr(settings, 'sql_dsn', None)))

# TCP reachability only (no login, no query).
import socket
for label, value in (('agent', settings.sql_agent_readonly_dsn), ('general', getattr(settings, 'sql_dsn', None))):
    if not isinstance(value, str) or not value.strip():
        print(label, ': no dsn configured'); continue
    parts = dict()
    for chunk in value.split(';'):
        if '=' in chunk:
            k, v = chunk.split('=', 1)
            parts[k.strip().lower()] = v.strip()
    server = parts.get('server') or parts.get('host') or ''
    named = '\\' not in server and ',' not in server
    host = server.split('\\')[0].split(',')[0]
    port = server.split(',')[1] if ',' in server else ('1433' if not named else '')
    print(label, 'host=', host, 'port=', port or '(named instance - needs SQL Browser)', 'named=', named)
    if port:
        s = socket.socket(); s.settimeout(4)
        try:
            s.connect((host, int(port))); print('   TCP', host, port, 'OPEN')
        except Exception as exc:
            print('   TCP', host, port, 'FAIL', type(exc).__name__, exc.errno)
        finally:
            s.close()

# Actual preflight: connect + identity verification, printing only masked signals.
try:
    import pyodbc
    print('pyodbc import: OK', pyodbc.version)
except Exception as exc:
    print('pyodbc import: FAIL', type(exc).__name__); sys.exit(0)

try:
    conn = pyodbc.connect(settings.sql_agent_readonly_dsn, autocommit=False, readonly=True,
                          timeout=getattr(settings, 'sql_connect_timeout', 10))
    print('connect: OK')
    try:
        from app.sql_agent.owner_runtime import verify_execution_connection
    except ImportError:
        from app.sql.client import verify_execution_connection
    verify_execution_connection(conn, settings)
    print('verify_execution_connection: OK')
    conn.close()
except Exception as exc:
    code = getattr(exc, 'verification_code', None)
    sqlstate = exc.args[0] if isinstance(exc.args, tuple) and exc.args and isinstance(exc.args[0], str) and len(str(exc.args[0])) == 5 else None
    print('PREFLIGHT FAIL:', type(exc).__name__, '| verification_code=', code, '| sqlstate=', sqlstate)
