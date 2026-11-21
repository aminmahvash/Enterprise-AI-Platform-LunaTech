import os, sys, json, time, pathlib
sys.stdout.reconfigure(encoding='utf-8')
import httpx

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

from app.sql_agent import owner_runtime as runtime
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime

activate_runtime(18004, ROOT)
cfg = runtime.load_config()
status = control(18004)
if not status or not status.get('ready'):
    raise RuntimeError(f'SERVER_NOT_READY: {status}')

http = httpx.Client(base_url='http://127.0.0.1:18004', headers={'Origin': 'http://127.0.0.1:18004'}, trust_env=False, timeout=600)
login = control(18004, 'bootstrap')
resp = http.post('/api/local-owner/bootstrap', json=login)
login.clear()
if resp.status_code != 200:
    raise RuntimeError('AUTH_FAILED: ' + str(resp.status_code))
print("Authenticated successfully on 18004.")

trace_log_path = pathlib.Path(status['log_path'])

def get_trace_events(rid):
    try:
        lines = trace_log_path.read_text(encoding='utf-8').splitlines()
        req_events = []
        for l in lines:
            try:
                ev = json.loads(l)
                if ev.get('request_id') == rid:
                    req_events.append(ev)
            except Exception:
                pass
        return req_events
    except Exception:
        return []

def ask(question, profile):
    time.sleep(3.6)
    body = dict(
        question=question,
        provider_mode=profile['provider'],
        model=profile['model'],
        connection_id=profile['id'],
        date_filter='all'
    )
    start_t = time.perf_counter()
    events = []
    print(f"\n---> Asking: '{question}' with model {profile['provider']}:{profile['model']}")
    with http.stream('POST', '/api/chat/stream', json=body) as r:
        for line in r.iter_lines():
            if line.startswith('data: '):
                try:
                    events.append(json.loads(line[6:]))
                except Exception:
                    pass
    duration = time.perf_counter() - start_t

    chunks = [e['content'] for e in events if e.get('type') in ('token', 'chunk') and e.get('content')]
    answer = ''.join(chunks).strip()
    meta_ev = next((e for e in events if e.get('type') == 'meta'), {})
    done_ev = next((e for e in events if e.get('type') == 'done'), {})
    err_ev = next((e for e in events if e.get('type') == 'error'), {})
    
    session_id = meta_ev.get('session_id')
    rid = (meta_ev.get('meta') or {}).get('request_id') or meta_ev.get('request_id')
    table = meta_ev.get('table') or {}
    rows = table.get('rows', [])
    row_count = len(rows) if rows else (table.get('row_count') or (meta_ev.get('meta') or {}).get('row_count') or 0)
    status_code = done_ev.get('status') or (meta_ev.get('meta') or {}).get('status') or ('error' if err_ev else 'unknown')

    trace_events = get_trace_events(rid)
    executed_models = [ev.get('executed_model') or ev.get('model') for ev in trace_events if ev.get('event') in ('provider_chain_attempt', 'provider_chain_success') and (ev.get('executed_model') or ev.get('model'))]
    unique_executed = list(dict.fromkeys(executed_models))

    print(f"Status: {status_code} | Duration: {duration:.2f}s | Rows: {row_count} | RID: {rid}")
    print(f"Executed Models: {unique_executed}")
    print(f"Answer snippet: {answer[:180]}")

    return {
        'question': question,
        'profile': profile['model'],
        'duration': duration,
        'status': status_code,
        'row_count': row_count,
        'session_id': session_id,
        'request_id': rid,
        'answer': answer,
        'table_summary': {'row_count': row_count, 'columns': [c if isinstance(c, str) else c.get('name') for c in table.get('columns', [])]},
        'executed_models': unique_executed
    }

prof_gemini = {'id': 'prof-794900fbf254', 'provider': 'gemini', 'model': 'gemini-3.5-flash-lite'}
prof_local = {'id': 'local:qwen2.5:14B', 'provider': 'local', 'model': 'qwen2.5:14B'}

print("\n================== 1. TEST WITH GEMINI 3.5 FLASH LITE ==================")
res_gemini = ask("تیکتای باز", prof_gemini)

print("\n================== 2. TEST WITH LOCAL QWEN2.5:14B ==================")
res_local = ask("تیکتای باز", prof_local)

# Budget remaining check
budget_data = json.loads(pathlib.Path(OUT / 'acceptance-budget.json').read_text(encoding='utf-8'))
remaining = {
    'native_sql': budget_data['limits']['native_sql'] - budget_data['native_sql'],
    'provider': budget_data['limits']['provider'] - budget_data['provider'],
    'live_cycles': budget_data['limits']['live_cycles'] - budget_data['live_cycles'],
}
print("\n================== BUDGET REMAINING ==================")
print("Limits:", budget_data['limits'])
print("Consumed:", {'native_sql': budget_data['native_sql'], 'provider': budget_data['provider'], 'live_cycles': budget_data['live_cycles']})
print("Remaining:", remaining)

out_summary = {
    'gemini_test': res_gemini,
    'local_test': res_local,
    'budget_remaining': remaining,
    'budget_consumed': {'native_sql': budget_data['native_sql'], 'provider': budget_data['provider'], 'live_cycles': budget_data['live_cycles']},
    'budget_limits': budget_data['limits']
}
(OUT / 'live_test_summary_tickets.json').write_text(json.dumps(out_summary, ensure_ascii=False, indent=2), encoding='utf-8')
print("\nSummary saved to live_test_summary_tickets.json")
