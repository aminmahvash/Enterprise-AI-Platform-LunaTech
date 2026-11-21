"""Dedicated live acceptance runner for unblock-20261106 on Port 18004."""
import os, sys, json, time, hashlib, logging, pathlib, re
sys.stdout.reconfigure(encoding='utf-8')
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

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
from app.sql_agent.acceptance_budget import activate_runtime, reserve
from app.sql_agent.catalog import PersonalSqlGrant, with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore, execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.sql_budget import sql_category
from app.sql_agent.temporal_contract import calculate_temporal_bounds

activate_runtime(18004, ROOT)
cfg = runtime.load_config()
enrollment.check_continuous(cfg)
settings = __import__('app.core.config', fromlist=['get_settings']).get_settings().model_copy(deep=True)
settings.sql_agent_timeout = 15
settings.sql_agent_max_rows = 20

_, profile = runtime.existing_profile(settings)
start = control(18004)
if not start or not start.get('ready') or not start.get('loaded_code_verified'):
    raise RuntimeError('RUNTIME_NOT_VERIFIED')

# Record 1 live cycle in acceptance budget
budget_path = OUT / 'acceptance-budget.json'
from app.sql_agent.acceptance_budget import lock_file
with open(OUT / 'acceptance-budget.lock', 'a+b') as f:
    if f.tell() == 0: f.write(b'0'); f.flush()
    f.seek(0); lock_file(f, True)
    try:
        b_data = json.loads(budget_path.read_text(encoding='utf-8'))
        if b_data['live_cycles'] >= b_data['limits']['live_cycles']:
            raise RuntimeError('CYCLE_CAPACITY_INSUFFICIENT')
        b_data['live_cycles'] += 1
        b_data['entries'].append(dict(kind='live_cycles', stage='acceptance_live_unblock', ordinal=b_data['live_cycles'], utc=datetime.now(timezone.utc).isoformat()))
        tmp = budget_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(b_data, indent=2), encoding='utf-8')
        os.replace(tmp, budget_path)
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

def get_budget():
    return json.loads(budget_path.read_text(encoding='utf-8'))

initial_budget = get_budget()
print(f"Initial Budget: SQL={initial_budget['native_sql']}/{initial_budget['limits']['native_sql']}, "
      f"Provider={initial_budget['provider']}/{initial_budget['limits']['provider']}, "
      f"Cycles={initial_budget['live_cycles']}/{initial_budget['limits']['live_cycles']}", flush=True)

results = []

def run_ref_sql(label, sql, params=()):
    with sql_category('reference'):
        val = execute_authorized(executor, snapshot, sql, list(params))
    if not val.ok:
        print(f"Reference SQL failed: {label} -> {val.error}", flush=True)
        return None
    return val.rows

def extract_number(text):
    m = re.search(r'(\d[\d,]*)', text)
    if m:
        return int(m.group(1).replace(',', ''))
    return None

def ask_turn(num_label, question, sid=None, visible=None):
    time.sleep(3.6)  # Maintain >=3.5s pacing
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

    chunks = [e['content'] for e in events if e.get('type') == 'chunk' and e.get('content')]
    answer = ''.join(chunks).strip()
    meta_ev = next((e for e in events if e.get('type') == 'meta'), {})
    done_ev = next((e for e in events if e.get('type') == 'done'), {})
    err_ev = next((e for e in events if e.get('type') == 'error'), {})

    status = done_ev.get('status') or (meta_ev.get('meta') or {}).get('status') or ('error' if err_ev else 'unknown')
    session_id = meta_ev.get('session_id')
    table = meta_ev.get('table') or {}
    result_id = table.get('result_id')
    rows = table.get('rows') or []

    return dict(
        num=num_label,
        question=question,
        answer=answer,
        status=status,
        session_id=session_id,
        result_id=result_id,
        table_rows=len(rows),
        elapsed=elapsed,
        events=events,
        provider=meta_ev.get('provider') or done_ev.get('provider'),
        model=meta_ev.get('model') or done_ev.get('model'),
        meta=meta_ev.get('meta') or {}
    )

print("\n--- Starting Live Acceptance Scenario (3 questions) ---", flush=True)

# Question 1: سلام
print("Executing Q1: سلام ...", flush=True)
q1 = ask_turn(1, "سلام")
print(f"Q1 Finished: status={q1['status']}, elapsed={q1['elapsed']:.2f}s, model={q1['model']}", flush=True)
print(f"Q1 Answer: {q1['answer'][:150]}...", flush=True)
results.append(q1)

# Question 2: تیکت‌های باز را نمایش بده
print("\nExecuting Q2: تیکت‌های باز را نمایش بده ...", flush=True)
q2 = ask_turn(2, "تیکت‌های باز را نمایش بده", sid=q1['session_id'])
print(f"Q2 Finished: status={q2['status']}, elapsed={q2['elapsed']:.2f}s, rows={q2['table_rows']}, result_id={q2['result_id']}", flush=True)
print(f"Q2 Answer: {q2['answer'][:150]}...", flush=True)
results.append(q2)

# Question 3: این هفته چند تیکت اومده؟
print("\nExecuting Q3: این هفته چند تیکت اومده؟ ...", flush=True)
as_of_dt = datetime.now(timezone.utc)
tehran_zone = ZoneInfo('Asia/Tehran')
tehran_as_of = as_of_dt.astimezone(tehran_zone)

# Calculate temporal bounds for reference SQL
bounds = calculate_temporal_bounds('this_week', now=as_of_dt)
print(f"As-of UTC: {as_of_dt.isoformat()}, Tehran: {tehran_as_of.isoformat()}", flush=True)
print(f"This Week Bounds UTC: [{bounds.start_utc} -> {bounds.end_utc}]", flush=True)
print(f"This Week Bounds Tehran: [{bounds.start_tehran} -> {bounds.end_tehran}]", flush=True)

# Reference SQL: Count tickets created in this week interval
# Notice: Question 3 is asked in a fresh session or global context to count all tickets of this week
ref_rows = run_ref_sql('Q3_ref_count',
    'SELECT COUNT_BIG([IncidentId]) AS [total] FROM [dbo].[Incident] WHERE [CreatedOn] >= ? AND [CreatedOn] < ?',
    (bounds.start_utc, bounds.end_utc)
)
ref_count = ref_rows[0]['total'] if ref_rows else None
print(f"Reference SQL Count: {ref_count}", flush=True)

q3 = ask_turn(3, "این هفته چند تیکت اومده؟")
q3['as_of_utc'] = as_of_dt.isoformat()
q3['as_of_tehran'] = tehran_as_of.isoformat()
q3['bounds_utc'] = f"[{bounds.start_utc} -> {bounds.end_utc}]"
q3['bounds_tehran'] = f"[{bounds.start_tehran} -> {bounds.end_tehran}]"
q3['ref_count'] = ref_count
q3_count = extract_number(q3['answer'])
q3['assistant_count'] = q3_count
print(f"Q3 Finished: status={q3['status']}, elapsed={q3['elapsed']:.2f}s, assistant_count={q3_count}, ref_count={ref_count}", flush=True)
print(f"Q3 Answer: {q3['answer']}", flush=True)
results.append(q3)

# Budget accounting
final_budget = get_budget()
sql_used = final_budget['native_sql'] - initial_budget['native_sql']
provider_used = final_budget['provider'] - initial_budget['provider']
cycles_used = final_budget['live_cycles'] - initial_budget['live_cycles']

owner_sql_reserved = final_budget['limits']['native_sql'] - final_budget['native_sql']
owner_prov_reserved = final_budget['limits']['provider'] - final_budget['provider']

print(f"\n--- Budget Accounting ---", flush=True)
print(f"Agent Consumption: SQL={sql_used}, Provider={provider_used}, Cycles={cycles_used}", flush=True)
print(f"Owner Reserved Balance Remaining: SQL={owner_sql_reserved}, Provider={owner_prov_reserved}", flush=True)
print(f"Cumulative Totals: SQL={final_budget['native_sql']}/{final_budget['limits']['native_sql']}, Provider={final_budget['provider']}/{final_budget['limits']['provider']}, Cycles={final_budget['live_cycles']}/{final_budget['limits']['live_cycles']}", flush=True)

# Save live results to JSON
(OUT / 'live-unblock-results.json').write_text(json.dumps({
    'timestamp': datetime.now(timezone.utc).isoformat(),
    'build_id': start.get('build_id'),
    'runtime_id': start.get('runtime_id'),
    'initial_budget': initial_budget,
    'final_budget': final_budget,
    'consumed': {'native_sql': sql_used, 'provider': provider_used, 'live_cycles': cycles_used},
    'owner_reserved': {'native_sql': owner_sql_reserved, 'provider': owner_prov_reserved},
    'results': results
}, indent=2, ensure_ascii=False), encoding='utf-8')
print("Saved live results to live-unblock-results.json", flush=True)
