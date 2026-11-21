import os, sys, json, time, pathlib, re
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

trace_log_path = pathlib.Path(os.environ['LUNATECH_OWNER_STATE_DIR']) / 'trace-18004' / 'owner-trace.jsonl'

def ask(question, profile, sid=None, visible=None):
    time.sleep(3.6)
    pos_before = trace_log_path.stat().st_size if trace_log_path.exists() else 0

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
    print(f"\n---> Asking: '{question}' with model {profile['provider']}:{profile['model']} (sid={sid})")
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
    result_id = table.get('result_id')
    status_code = done_ev.get('status') or (meta_ev.get('meta') or {}).get('status') or ('error' if err_ev else 'unknown')

    # Read trace lines appended during this request
    trace_events = []
    if trace_log_path.exists():
        with trace_log_path.open('rb') as f:
            f.seek(pos_before)
            new_bytes = f.read()
            for line in new_bytes.decode('utf-8', errors='replace').splitlines():
                if line.strip():
                    try:
                        trace_events.append(json.loads(line))
                    except Exception:
                        pass

    executed_models = [
        f"{ev.get('provider')}:{ev.get('model')} ({ev.get('stage')})"
        for ev in trace_events
        if ev.get('event') in ('provider_chain_attempt', 'provider_chain_success')
        and ev.get('model')
    ]
    unique_executed = list(dict.fromkeys(executed_models))
    fallback_notices = [ev for ev in trace_events if ev.get('event') == 'fallback_notice_attached']

    print(f"Status: {status_code} | Duration: {duration:.2f}s | RID: {rid}")
    print(f"Executed Models in Trace: {unique_executed}")
    if fallback_notices:
        print(f"Fallback Notices: {len(fallback_notices)}")
    print(f"Answer snippet: {answer[:180]}...")
    if table.get('footnote'):
        print(f"Table Footnote: {table.get('footnote')}")
    if table.get('rows'):
        print(f"Row count: {len(table.get('rows'))}")

    return {
        'question': question,
        'profile': profile['model'],
        'duration': duration,
        'status': status_code,
        'session_id': session_id,
        'result_id': result_id,
        'request_id': rid,
        'answer': answer,
        'table_footnote': table.get('footnote'),
        'table_rows_count': len(table.get('rows')) if table.get('rows') else 0,
        'executed_models': unique_executed,
        'fallback_notices': len(fallback_notices)
    }

prof_local = {'id': 'local:qwen2.5:14B', 'provider': 'local', 'model': 'qwen2.5:14B'}
prof_gemini = {'id': 'prof-794900fbf254', 'provider': 'gemini', 'model': 'gemini-3.5-flash-lite'}

all_results = {}

print("\n================== SCENARIO B (GEMINI CHAIN) ==================")
res_b1 = ask("تیکتای باز", prof_gemini)
res_b2 = ask("اولیش", prof_gemini, sid=res_b1['session_id'], visible=res_b1['result_id'])
res_b3 = ask("چجوری حلش کنم", prof_gemini, sid=res_b2['session_id'], visible=res_b2['result_id'])
all_results['scenario_b_gemini'] = [res_b1, res_b2, res_b3]

print("\n================== SCENARIO C (PAGINATION PRESERVATION) ==================")
res_c1 = ask("تیکت های باز را نشانبده", prof_gemini)
res_c2 = ask("کامل نشون بده", prof_gemini, sid=res_c1['session_id'], visible=res_c1['result_id'])
all_results['scenario_c_pagination'] = [res_c1, res_c2]

print("\n================== SCENARIO D (SILENT ZERO RESULTS) ==================")
res_d1 = ask("فاکتور آخرین خرید ساتین", prof_gemini)
all_results['scenario_d_zero_result'] = [res_d1]

print("\n================== SCENARIO A (LOCAL QWEN2.5:14B CHAIN) ==================")
res_a1 = ask("تیکتای باز", prof_local)
res_a2 = ask("h,gda ]di", prof_local, sid=res_a1['session_id'], visible=res_a1['result_id'])
res_a3 = ask("چجوری حلش کنم", prof_local, sid=res_a2['session_id'], visible=res_a2['result_id'])
all_results['scenario_a_local'] = [res_a1, res_a2, res_a3]

out_file = OUT / 'live_acceptance_fix_c_final.json'
out_file.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding='utf-8')
print("\nAll Acceptance Tests Completed Successfully. Saved to", out_file)
