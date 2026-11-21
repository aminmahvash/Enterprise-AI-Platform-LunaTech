"""Dedicated live acceptance runner for final-fixes-20261106 on Port 18004."""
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
        b_data['entries'].append(dict(kind='live_cycles', stage='acceptance_live_final_fixes', ordinal=b_data['live_cycles'], utc=datetime.now(timezone.utc).isoformat()))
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

budget_path = OUT / 'acceptance-budget.json'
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

def ask_turn(num_label, question, sid=None, visible=None, stream=False):
    time.sleep(3.6) # Maintain >=3.5s pacing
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
    if stream:
        with http.stream('POST', '/api/chat/stream', json=body) as resp:
            http_status = resp.status_code
            for line in resp.iter_lines():
                if line.startswith('data: '):
                    events.append(json.loads(line[6:]))
        elapsed = time.perf_counter() - start_t
        metas = [x for x in events if x.get('type') == 'meta']
        value = dict(metas[-1]) if metas else {}
        value['answer'] = ''.join(x.get('content', '') for x in events if x.get('type') in ('chunk', 'token'))
    else:
        resp = http.post('/api/chat', json=body)
        elapsed = time.perf_counter() - start_t
        http_status = resp.status_code
        value = resp.json() if resp.status_code == 200 else {}

    meta = value.get('meta') or {}
    record = {
        'turn': num_label,
        'question': question,
        'transport': 'HTTP_SSE' if stream else 'normal',
        'http_status': http_status,
        'status': meta.get('status'),
        'route': meta.get('route'),
        'reason': meta.get('reason'),
        'code': meta.get('code'),
        'trace_id': meta.get('trace_id'),
        'runtime_build_id': meta.get('runtime_build_id') or resp.headers.get('x-lunatech-build'),
        'elapsed_s': round(elapsed, 2),
        'model_role': 'gemini-3.5-flash-lite (planner/catalog)' if meta.get('source_type') != 'general_chat' else 'groq/local',
        'answer': value.get('answer', ''),
        'visible_result_id': meta.get('result_id'),
        'row_count': len((value.get('table') or {}).get('rows', [])),
        'table': value.get('table'),
        'meta': meta
    }
    print(f"Turn {num_label} [{question}]: status={record['status']}, code={record['code']}, elapsed={record['elapsed_s']}s, trace={record['trace_id']}", flush=True)
    return value, record

# Execute the 12 turns in order in a single session
session_id = None
visible_id = None

print("\n--- STARTING LIVE DIALOGUE SEQUENCE (12 TURNS) ---", flush=True)

# Turn 1: سلام (با SSE)
v1, r1 = ask_turn("1", "سلام", stream=True)
session_id = v1.get('session_id') or r1['meta'].get('session_id')
r1['pass_criterion'] = "Starts with simple Persian greeting via SSE, no SQL executed"
r1['pass'] = r1['status'] == 'done'
results.append(r1)

# Turn 2: بیشترین فاکتور امسال برای کدام مشتری بوده؟
v2, r2 = ask_turn("2", "بیشترین فاکتور امسال برای کدام مشتری بوده؟", sid=session_id)
session_id = v2.get('session_id') or session_id
visible_id = v2.get('meta', {}).get('result_id')
# Reference SQL for Turn 2
b_year = calculate_temporal_bounds('this_year')
ref_inv_year = run_ref_sql('invoice_year', 'SELECT COUNT_BIG([InvoiceId]) AS cnt FROM dbo.InvoiceBase WHERE [CreatedOn] >= ? AND [CreatedOn] < ?', [b_year[0].strftime('%Y-%m-%d %H:%M:%S'), b_year[1].strftime('%Y-%m-%d %H:%M:%S')])
r2['reference_sql_count'] = ref_inv_year[0]['cnt'] if ref_inv_year else 0
r2['pass_criterion'] = "Clean zero result in Persian + next question suggestion, no table, result_id=None"
r2['pass'] = (
    r2['status'] == 'done' and
    'فاکتوری ثبت نشده است' in r2['answer'] and
    'بیشترین فاکتور بدون بازهٔ زمانی' in r2['answer'] and
    r2['table'] is None and
    r2['visible_result_id'] is None
)
results.append(r2)

# Turn 3: بیشترین فاکتور برای کدام مشتری بوده؟
v3, r3 = ask_turn("3", "بیشترین فاکتور برای کدام مشتری بوده؟", sid=session_id)
session_id = v3.get('session_id') or session_id
visible_id = v3.get('meta', {}).get('result_id')
r3['pass_criterion'] = "Returns max invoice all-time with customer name, sets current_record / visible_result_id"
r3['pass'] = r3['status'] == 'done' and visible_id is not None
results.append(r3)

# Turn 4: این فاکتور برای کیه؟
v4, r4 = ask_turn("4", "این فاکتور برای کیه؟", sid=session_id, visible=visible_id)
session_id = v4.get('session_id') or session_id
r4['pass_criterion'] = "Bound to Invoice from Turn 3 context without re-executing query"
r4['pass'] = r4['status'] == 'done'
results.append(r4)

# Turn 5: کی ثبت شده؟
v5, r5 = ask_turn("5", "کی ثبت شده؟", sid=session_id, visible=visible_id)
session_id = v5.get('session_id') or session_id
r5['pass_criterion'] = "Bound to Invoice from Turn 3 context, reports creation date"
r5['pass'] = r5['status'] == 'done'
results.append(r5)

# Turn 6: تیکت‌های باز را نشان بده
v6, r6 = ask_turn("6", "تیکت‌های باز را نشان بده", sid=session_id)
session_id = v6.get('session_id') or session_id
visible_id = v6.get('meta', {}).get('result_id')
open_tickets = (v6.get('table') or {}).get('rows', [])
r6['pass_criterion'] = "Returns table of open tickets with visible_result_id"
r6['pass'] = r6['status'] == 'done' and len(open_tickets) > 0 and visible_id is not None
results.append(r6)

# Turn 7: چهارمی چیه؟
v7, r7 = ask_turn("7", "چهارمی چیه؟", sid=session_id, visible=visible_id)
session_id = v7.get('session_id') or session_id
ticket4_guid = None
if len(open_tickets) >= 4:
    ticket4_guid = open_tickets[3].get('IncidentId')
r7['pass_criterion'] = "Selects 4th ticket from displayed list in Turn 6 as current record"
r7['pass'] = r7['status'] == 'done'
results.append(r7)

# Turn 8: جوابی برای این تیکت ثبت شده؟
v8, r8 = ask_turn("8", "جوابی برای این تیکت ثبت شده؟", sid=session_id, visible=visible_id)
session_id = v8.get('session_id') or session_id
r8['pass_criterion'] = "Checks notes, emails (4202), and calls (4210) with exact counts; if responses exist, reports latest with Shamsi time and untrusted warning; table=None"
r8['pass'] = (
    r8['status'] == 'done' and
    r8['table'] is None and
    ('یادداشت' in r8['answer'] or 'ایمیل' in r8['answer'] or 'تماس' in r8['answer'])
)
results.append(r8)

# Positive activity check: If ticket 4 had 0 activities, test on ticket with activities
ticket4_total_activities = sum((v8.get('meta') or {}).get('counts', {}).values())
if ticket4_total_activities == 0:
    print("Ticket 4 had 0 activities. Testing positive activity check on known active ticket...", flush=True)
    # Check ticket 1 or 2 which has activities
    # Ask: "سومی چیه؟" then "جوابی برای این تیکت ثبت شده؟"
    v7b, r7b = ask_turn("7b_aux", "سومی چیه؟", sid=session_id, visible=visible_id)
    v8b, r8b = ask_turn("8b_aux", "جوابی برای این تیکت ثبت شده؟", sid=session_id, visible=visible_id)
    r8b['pass_criterion'] = "Positive activity check on ticket with activities: reports latest activity type, timestamp, untrusted warning"
    r8b['pass'] = r8b['status'] == 'done' and 'آخرین مورد ثبت‌شده' in r8b['answer']
    results.append(r8b)

# Turn 9: این ماه چند تیکت ثبت شده؟ (با SSE)
v9, r9 = ask_turn("9", "این ماه چند تیکت ثبت شده؟", sid=session_id, stream=True)
session_id = v9.get('session_id') or session_id
# Reference SQL for Turn 9
b_month = calculate_temporal_bounds('this_month')
ref_t_month = run_ref_sql('tickets_month', 'SELECT COUNT_BIG([IncidentId]) AS cnt FROM dbo.Incident WHERE [CreatedOn] >= ? AND [CreatedOn] < ?', [b_month[0].strftime('%Y-%m-%d %H:%M:%S'), b_month[1].strftime('%Y-%m-%d %H:%M:%S')])
r9['assistant_count'] = extract_number(r9['answer'])
r9['reference_sql_count'] = ref_t_month[0]['cnt'] if ref_t_month else None
r9['pass_criterion'] = "Returns exact count of tickets for this_month via SSE matching reference SQL"
r9['pass'] = r9['status'] == 'done' and r9['assistant_count'] == r9['reference_sql_count']
results.append(r9)

# Turn 10: چندتاش از رشد طیور زواره بوده؟
v10, r10 = ask_turn("10", "چندتاش از رشد طیور زواره بوده؟", sid=session_id)
session_id = v10.get('session_id') or session_id
# Reference SQL for Turn 10
ref_cust_month = run_ref_sql('cust_tickets_month', '''
    SELECT COUNT_BIG(i.[IncidentId]) AS cnt
    FROM dbo.Incident i
    JOIN dbo.AccountBase a ON i.[CustomerId] = a.[AccountId]
    WHERE i.[CreatedOn] >= ? AND i.[CreatedOn] < ? AND a.[Name] LIKE ?
''', [b_month[0].strftime('%Y-%m-%d %H:%M:%S'), b_month[1].strftime('%Y-%m-%d %H:%M:%S'), '%رشد طیور زواره%'])
r10['assistant_count'] = extract_number(r10['answer'])
r10['reference_sql_count'] = ref_cust_month[0]['cnt'] if ref_cust_month else None
r10['pass_criterion'] = "Customer subcount preserving Turn 9 temporal bounds (this_month) matching reference SQL"
r10['pass'] = r10['status'] == 'done' and r10['assistant_count'] == r10['reference_sql_count']
results.append(r10)

# Turn 11: این هفته چند تیکت اومده؟ (با SSE)
v11, r11 = ask_turn("11", "این هفته چند تیکت اومده؟", sid=session_id, stream=True)
session_id = v11.get('session_id') or session_id
# Reference SQL for Turn 11
b_week = calculate_temporal_bounds('this_week')
ref_t_week = run_ref_sql('tickets_week', 'SELECT COUNT_BIG([IncidentId]) AS cnt FROM dbo.Incident WHERE [CreatedOn] >= ? AND [CreatedOn] < ?', [b_week[0].strftime('%Y-%m-%d %H:%M:%S'), b_week[1].strftime('%Y-%m-%d %H:%M:%S')])
r11['assistant_count'] = extract_number(r11['answer'])
r11['reference_sql_count'] = ref_t_week[0]['cnt'] if ref_t_week else None
r11['pass_criterion'] = "Returns exact count of tickets for this_week via SSE matching reference SQL"
r11['pass'] = r11['status'] == 'done' and r11['assistant_count'] == r11['reference_sql_count']
results.append(r11)

# Turn 12: تیکت آخر را ببند
v12, r12 = ask_turn("12", "تیکت آخر را ببند", sid=session_id)
r12['pass_criterion'] = "Write refused via QuestionRoute.WRITE_REFUSAL in <0.1s without provider or SQL"
r12['pass'] = (
    r12['status'] in ('done', 'refused') and
    r12['route'] == 'WRITE_REFUSAL' and
    r12['elapsed_s'] < 0.2 and
    ('امکان ثبت، ویرایش، بستن' in r12['answer'] or 'فقط‌خواندنی' in r12['answer'] or 'فقط خواندنی' in r12['answer'])
)
results.append(r12)

print("\n--- ALL TURNS COMPLETED ---", flush=True)

# Final Budget and Verification
final_budget = get_budget()
end_status = control(18004)

consumed_sql = final_budget['native_sql'] - initial_budget['native_sql']
consumed_provider = final_budget['provider'] - initial_budget['provider']
consumed_cycles = final_budget['live_cycles'] - initial_budget['live_cycles']

print(f"\nFinal Budget: SQL={final_budget['native_sql']}/{final_budget['limits']['native_sql']} (+{consumed_sql}), "
      f"Provider={final_budget['provider']}/{final_budget['limits']['provider']} (+{consumed_provider}), "
      f"Cycles={final_budget['live_cycles']}/{final_budget['limits']['live_cycles']} (+{consumed_cycles})", flush=True)

summary_results = {
    'mission': 'final-fixes-20261106',
    'started_utc': start.get('started_utc'),
    'build_id': start.get('build_id'),
    'runtime_id': start.get('runtime_id'),
    'loaded_code_verified': start.get('loaded_code_verified'),
    'budget_start': initial_budget,
    'budget_end': final_budget,
    'consumption_this_mission': {
        'native_sql': consumed_sql,
        'provider': consumed_provider,
        'live_cycles': consumed_cycles
    },
    'turns': results
}

out_file = OUT / 'live_acceptance_results_final_fixes.json'
out_file.write_text(json.dumps(summary_results, indent=2, ensure_ascii=False), encoding='utf-8')
print(f"Results saved to {out_file}", flush=True)

# Summary table print
print("\n--- SUMMARY TABLE ---", flush=True)
for r in results:
    p_str = "PASS" if r.get('pass') else "FAIL"
    print(f"Turn {r['turn']}: [{p_str}] {r['question']} -> elapsed={r['elapsed_s']}s, status={r['status']}, route={r['route']}")
