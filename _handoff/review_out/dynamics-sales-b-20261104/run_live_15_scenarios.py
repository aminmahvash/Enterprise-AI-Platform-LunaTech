"""Live Acceptance Test Runner for Mission fix-20261107 on Port 18004.
Executes 15 scenarios across 2 full cycles with >=3.6s pacing.
"""
import os, sys, json, time, hashlib, logging, pathlib, re
sys.stdout.reconfigure(encoding='utf-8')
from datetime import datetime, timezone

logging.disable(logging.CRITICAL)
ROOT = pathlib.Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
CANON = pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
OUT = pathlib.Path(r'C:\Lunatech\review_out\dynamics-sales-b-20261104')

sys.path.insert(0, str(CANON / 'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
for k, v in dotenv_values(CANON / '.env').items():
    if v is not None: os.environ[k] = v
for k in ('DATA_DIR', 'UPLOAD_DIR', 'VECTOR_STORE_PATH'):
    if os.environ.get(k) and not pathlib.Path(os.environ[k]).is_absolute():
        os.environ[k] = str(CANON / os.environ[k])
os.environ['LUNATECH_OWNER_STATE_DIR'] = json.loads((OUT / 'isolated-state.json').read_text())['path']
os.environ['LUNATECH_ACCEPTANCE_BUDGET'] = str(OUT / 'acceptance-budget.json')
sys.path.insert(0, str(ROOT / 'backend'))

import httpx
from app.sql_agent import owner_runtime as runtime, owner_enrollment as enrollment
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime, lock_file
from app.sql_agent.catalog import PersonalSqlGrant, with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore, execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.sql_budget import sql_category

activate_runtime(18004, ROOT)
cfg = runtime.load_config()
enrollment.check_continuous(cfg)
settings = __import__('app.core.config', fromlist=['get_settings']).get_settings().model_copy(deep=True)
settings.sql_agent_timeout = 15
settings.sql_agent_max_rows = 20

_, profile = runtime.existing_profile(settings)
status = control(18004)
if not status or not status.get('ready') or not status.get('loaded_code_verified'):
    raise RuntimeError(f'RUNTIME_NOT_READY: {status}')

print(f"Server Ready: build_id={status['build_id']}, runtime_id={status['runtime_id']}, pid={status['pid']}", flush=True)

# Register live cycles in budget
budget_path = OUT / 'acceptance-budget.json'

def register_cycle(cycle_num):
    with open(OUT / 'acceptance-budget.lock', 'a+b') as f:
        if f.tell() == 0: f.write(b'0'); f.flush()
        f.seek(0); lock_file(f, True)
        try:
            b_data = json.loads(budget_path.read_text(encoding='utf-8'))
            if b_data['live_cycles'] < b_data['limits']['live_cycles']:
                b_data['live_cycles'] += 1
                b_data['entries'].append(dict(
                    kind='live_cycles',
                    stage='fix_20261107_cycle',
                    ordinal=b_data['live_cycles'],
                    utc=datetime.now(timezone.utc).isoformat()
                ))
                tmp = budget_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(b_data, indent=2), encoding='utf-8')
                os.replace(tmp, budget_path)
                print(f"Cycle {cycle_num} registered in acceptance budget (ordinal: {b_data['live_cycles']}).", flush=True)
            else:
                print(f"Cycle capacity reached: {b_data['live_cycles']}/{b_data['limits']['live_cycles']}", flush=True)
        finally:
            f.seek(0); lock_file(f, False)

base = enrollment.restricted_snapshot()
grant = PersonalSqlGrant(
    'LunaGroup_MSCRM', base.catalog_version,
    tuple((s['schema'] + '.' + s['physical_name'], tuple(s['columns'])) for s in base.sources.values()),
    runtime.authorization_end(cfg), approved_contracts=enrollment.CONTRACTS
)
base = with_approved_contracts(base.__class__(**{**base.__dict__, 'access_grant': grant, 'catalog_llm': True}))
snapshot = SemanticCatalogStore(runtime.config_path().parent / 'semantic-catalog', base).apply(base)
reader = runtime.OwnerReadOnlyClient(settings, None, budget=enrollment.registered_budget(cfg))
executor = SqlExecutor(settings, client=reader)

http = httpx.Client(base_url='http://127.0.0.1:18004', headers={'Origin': 'http://127.0.0.1:18004'}, trust_env=False, timeout=600)
login = control(18004, 'bootstrap')
response = http.post('/api/local-owner/bootstrap', json=login)
login.clear()
if response.status_code != 200:
    raise RuntimeError('AUTHENTICATION_FAILED: ' + str(response.status_code))

print("Bootstrap authenticated successfully.", flush=True)

trace_log_path = pathlib.Path(status['log_path'])

def get_latest_trace_id():
    try:
        lines = trace_log_path.read_text(encoding='utf-8').splitlines()
        for l in reversed(lines):
            try:
                ev = json.loads(l)
                if ev.get('trace_id'):
                    return ev['trace_id']
            except Exception:
                pass
    except Exception:
        pass
    return "unknown"

def ask_turn(question, sid=None, visible=None):
    time.sleep(3.6)  # Maintain >= 3.5s pacing
    body = dict(
        question=question,
        provider_mode=profile['provider'],
        model=profile['model'],
        connection_id=profile['id'],
        date_filter='all'
    )
    if sid: body['session_id'] = sid
    if visible: body['visible_result_id'] = visible

    start_t = time.perf_counter()
    events = []
    with http.stream('POST', '/api/chat/stream', json=body) as resp:
        for line in resp.iter_lines():
            if line.startswith('data: '):
                try:
                    events.append(json.loads(line[6:]))
                except Exception:
                    pass
    elapsed = time.perf_counter() - start_t

    chunks = [e['content'] for e in events if e.get('type') in ('token', 'chunk') and e.get('content')]
    answer = ''.join(chunks).strip()
    meta_ev = next((e for e in events if e.get('type') == 'meta'), {})
    done_ev = next((e for e in events if e.get('type') == 'done'), {})
    err_ev = next((e for e in events if e.get('type') == 'error'), {})

    status_str = done_ev.get('status') or (meta_ev.get('meta') or {}).get('status') or ('error' if err_ev else 'unknown')
    session_id = meta_ev.get('session_id')
    table = meta_ev.get('table') or {}
    result_id = table.get('result_id')
    rows = table.get('rows') or []

    # Get trace_id from trace log
    trace_id = get_latest_trace_id()

    return dict(
        question=question,
        answer=answer,
        status=status_str,
        session_id=session_id,
        result_id=result_id,
        table_rows=len(rows),
        elapsed=elapsed,
        trace_id=trace_id,
        meta=meta_ev.get('meta') or {}
    )

SCENARIOS = [
    ("S01", "قدیمی‌ترین تیکت باز چیه؟", False),
    ("S02", "کی ثبتش کرده؟", True), # dependent on S01
    ("S03", "بزرگترین فرصت باز چقدره و مال کیه؟", False),
    ("S04", "فرصتای علی مختاری کدومان؟ بزرگترینش کدومه؟", False),
    ("S05", "جمع کل فرصت‌های علی مختاری چقدره؟", False),
    ("S06", "فرصت‌های شرکت رزین آویژه نامجو اسپادان را نشان بده", False),
    ("S07", "فرصت‌های رشد طیور زواره چطور؟", False),
    ("S08", "این ماه چندتا فرصت باز ثبت شده؟", False),
    ("S09", "سرنخی که هنوز کسی دنبالش نرفته داریم؟ چندتاست؟", False),
    ("S10", "سوژه‌های پرتکرار تیکت‌های این ماه چی بوده؟", False),
    ("S11", "تیکت‌های لایسنس رو بیار", False),
    ("S12", "تیکت بحرانی باز داریم که بیشتر از سه روز مونده باشه؟", False),
    ("S13", "فرصت‌های تساتین", False),
    ("S14", "چرا تعداد تیکت‌های این ماه زیاد شد؟", False),
    ("S15", "تو دقیقاً چیا رو میتونی جواب بدی و چه چیزایی رو نمیتونی؟", False)
]

all_cycle_results = {}

for cycle_idx in (1, 2):
    print(f"\n==========================================", flush=True)
    print(f"=== STARTING ACCEPTANCE CYCLE {cycle_idx} ===", flush=True)
    print(f"==========================================", flush=True)
    register_cycle(cycle_idx)
    cycle_res = []
    
    current_sid = None
    current_res_id = None
    
    for code, q, is_dependent in SCENARIOS:
        print(f"\n[{code}] Testing: '{q}' (Cycle {cycle_idx})...", flush=True)
        if not is_dependent:
            current_sid = None
            current_res_id = None
        
        res = ask_turn(q, sid=current_sid, visible=current_res_id)
        if not is_dependent:
            current_sid = res['session_id']
            current_res_id = res['result_id']
            
        print(f"  -> status={res['status']}, elapsed={res['elapsed']:.2f}s, trace={res['trace_id']}", flush=True)
        print(f"  -> Answer preview: {res['answer'][:150]}...", flush=True)
        cycle_res.append({**res, 'code': code})
        
    all_cycle_results[f"cycle_{cycle_idx}"] = cycle_res

out_json = OUT / 'live_15_results.json'
out_json.write_text(json.dumps(all_cycle_results, indent=2, ensure_ascii=False), encoding='utf-8')
print(f"\nAll 15 scenarios completed across 2 cycles! Saved to {out_json}", flush=True)
