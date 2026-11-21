"""Reproduce the 18004 owner startup in-process and reveal the masked root cause (credentials redacted)."""
import os, sys, json, pathlib, logging, traceback, re

logging.disable(logging.CRITICAL)
CANON = pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech')
ROOT = pathlib.Path('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree')
OUT = pathlib.Path('C:/Lunatech/review_out/dynamics-sales-b-20261104')

sys.path.insert(0, str(CANON / 'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
sys.path.insert(0, str(ROOT / 'backend'))
values = {k: v for k, v in dotenv_values(CANON / '.env').items() if v is not None}
os.environ.update(values)
os.environ['LUNATECH_OWNER_STATE_DIR'] = json.loads((OUT / 'isolated-state.json').read_text())['path']
os.environ['LUNATECH_ACCEPTANCE_BUDGET'] = str(OUT / 'acceptance-budget.json')
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
SECRET_WORDS = set()
for k, v in values.items():
    if v and len(v) >= 6 and re.search(r'(PASSWORD|PWD|KEY|SECRET|TOKEN)', k, re.I):
        SECRET_WORDS.add(v)
dsn = None

def redact(text):
    text = str(text)
    if dsn:
        text = text.replace(dsn, '(dsn-redacted)')
    for w in SECRET_WORDS:
        text = text.replace(w, '(secret-redacted)')
    text = re.sub(r'(?i)(pwd|password)=[^;]+', r'\1=(redacted)', text)
    return text[:400]

from app.core.config import get_settings
settings = get_settings()
dsn = settings.sql_agent_readonly_dsn

from app.sql_agent import owner_runtime as runtime
from app.sql_agent.owner_enrollment import check_continuous, authorization_fingerprint

print('state dir:', os.environ['LUNATECH_OWNER_STATE_DIR'])
print('ROOT (code under test):', runtime.ROOT)
config = runtime.load_config()
print('config schema_version=', config.get('schema_version'), 'mode=', config.get('mode'),
      'enabled=', config.get('enabled'), 'cloud_policy=', config.get('cloud_policy'))

steps = []
def step(label, fn):
    try:
        value = fn()
        print('OK  ', label, '->', redact(value)[:200])
        steps.append((label, True, None))
        return value
    except Exception as exc:
        ctx = exc.__context__
        print('FAIL', label, '->', type(exc).__name__, ':', redact(exc))
        if ctx is not None:
            print('      underlying:', type(ctx).__name__, ':', redact(ctx))
            c2 = ctx.__context__
            if c2 is not None:
                print('      deeper    :', type(c2).__name__, ':', redact(c2))
        steps.append((label, False, redact(exc)))
        return None

step('check_continuous(config)', lambda: (check_continuous(config), 'passed')[1])
step('authorization_end(config)', lambda: runtime.authorization_end(config))
step('scope_fingerprint compare', lambda: (
    print('      pinned=', str(config.get('scope_hash'))[:16], 'live=', str(authorization_fingerprint())[:16]), 'compared')[1])
step('registered_budget(config)', lambda: (
    __import__('app.sql_agent.owner_enrollment', fromlist=['registered_budget']).registered_budget(config), 'budget built')[1])

def build():
    class A: pass
    a = A(); a.port = 18004; a.configure_owner = False; a.batch_sql_limit = None
    a.batch_provider_limit = None; a.launch_id = 'audit-probe'; a.no_browser = True
    app = runtime.build_runtime(18004)
    return 'runtime built: ' + str(app.state.owner_build['build_id'])[:12]
step('runtime.build_runtime(18004)', build)
