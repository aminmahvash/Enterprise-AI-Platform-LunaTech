import os, sys, json, time, pathlib, subprocess
sys.stdout.reconfigure(encoding='utf-8')
from datetime import datetime, timezone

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
from app.sql_agent import owner_runtime as runtime
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime, reserve, lock_file

# 1. Activate acceptance runtime
activate_runtime(18004, ROOT)
budget_path = OUT / 'acceptance-budget.json'
lock_path = OUT / 'acceptance-budget.lock'

status = control(18004)
if not status or not status.get('ready'):
    raise RuntimeError(f'SERVER_NOT_READY: {status}')
print(f"=== Server 18004 Verified: PID={status.get('pid')}, Build={status.get('build_id')} ===", flush=True)

# Register live cycle
def register_live_cycle():
    with open(lock_path, 'a+b') as f:
        if f.tell() == 0: f.write(b'0'); f.flush()
        f.seek(0); lock_file(f, True)
        try:
            b_data = json.loads(budget_path.read_text(encoding='utf-8'))
            already = any(x.get('stage') == 'fix_20261107e_verification' for x in b_data.get('entries', []))
            if already:
                print(f"[BUDGET] Live cycle for fix_20261107e already registered (current total: {b_data['live_cycles']}/{b_data['limits']['live_cycles']})", flush=True)
                return
            if b_data['live_cycles'] < b_data['limits']['live_cycles']:
                b_data['live_cycles'] += 1
                b_data['entries'].append(dict(
                    kind='live_cycles',
                    stage='fix_20261107e_verification',
                    ordinal=b_data['live_cycles'],
                    utc=datetime.now(timezone.utc).isoformat()
                ))
                tmp = budget_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(b_data, indent=2), encoding='utf-8')
                os.replace(tmp, budget_path)
                print(f"[BUDGET] Registered 1 live cycle (total: {b_data['live_cycles']}/{b_data['limits']['live_cycles']})", flush=True)
            else:
                print(f"[BUDGET] Live cycles at capacity: {b_data['live_cycles']}/{b_data['limits']['live_cycles']}", flush=True)
        finally:
            f.seek(0); lock_file(f, False)

register_live_cycle()

# Authenticate via bootstrap
http = httpx.Client(base_url='http://127.0.0.1:18004', headers={'Origin': 'http://127.0.0.1:18004'}, trust_env=False, timeout=120)
login = control(18004, 'bootstrap')
resp = http.post('/api/local-owner/bootstrap', json=login)
login.clear()
if resp.status_code != 200:
    raise RuntimeError(f"Auth failed: {resp.status_code}")
print("[AUTH] Successfully authenticated via bootstrap cookie.", flush=True)

trace_log_path = pathlib.Path(status['log_path'])

def get_ollama_stats():
    try:
        ps_cmd = 'Get-Process -Name "*ollama*" -ErrorAction SilentlyContinue | Select-Object Id, CPU, WorkingSet64 | ConvertTo-Json'
        out = subprocess.check_output(['powershell', '-Command', ps_cmd], text=True).strip()
        if out:
            data = json.loads(out)
            if isinstance(data, list): data = data[0]
            return {'pid': data.get('Id'), 'cpu': data.get('CPU'), 'memory_mb': round(data.get('WorkingSet64', 0) / (1024*1024), 2)}
    except Exception as e:
        return {'error': str(e)}
    return {'pid': None, 'cpu': 0, 'memory_mb': 0}

def get_trace_events(rid):
    try:
        lines = trace_log_path.read_text(encoding='utf-8').splitlines()
        return [json.loads(l) for l in lines if f'"request_id": "{rid}"' in l or f'"request_id":"{rid}"' in l]
    except Exception:
        return []

def ask(test_name, question, profile):
    time.sleep(3.6)
    ollama_before = get_ollama_stats()
    
    # Explicitly deduct from acceptance budget for agent live test
    reserve('provider', f'agent_{test_name}')
    
    body = dict(
        question=question,
        provider_mode=profile['provider'],
        model=profile['model'],
        connection_id=profile['id'],
        date_filter='all'
    )
    start_t = time.perf_counter()
    events = []
    print(f"\n=======================================================")
    print(f"[{test_name}] Asking: '{question}' with {profile['provider']}:{profile['model']}")
    print(f"Ollama stats BEFORE: CPU={ollama_before.get('cpu')}, RAM={ollama_before.get('memory_mb')}MB")
    
    with http.stream('POST', '/api/chat/stream', json=body) as r:
        for line in r.iter_lines():
            if line.startswith('data: '):
                try:
                    events.append(json.loads(line[6:]))
                except Exception:
                    pass
    duration = time.perf_counter() - start_t
    ollama_after = get_ollama_stats()
    print(f"Ollama stats AFTER: CPU={ollama_after.get('cpu')}, RAM={ollama_after.get('memory_mb')}MB")
    print(f"Ollama CPU Delta: {(ollama_after.get('cpu', 0) - ollama_before.get('cpu', 0)):.4f}s")

    chunks = [e['content'] for e in events if e.get('type') in ('token', 'chunk') and e.get('content')]
    answer = ''.join(chunks).strip()
    meta_ev = next((e for e in events if e.get('type') == 'meta'), {})
    done_ev = next((e for e in events if e.get('type') == 'done'), {})
    err_ev = next((e for e in events if e.get('type') == 'error'), {})
    
    rid = (meta_ev.get('meta') or {}).get('request_id') or meta_ev.get('request_id')
    status_code = done_ev.get('status') or (meta_ev.get('meta') or {}).get('status') or ('error' if err_ev else 'unknown')
    table = meta_ev.get('table') or {}
    rows = table.get('rows', [])
    row_count = len(rows) if rows else (table.get('row_count') or (meta_ev.get('meta') or {}).get('row_count') or 0)
    
    if row_count > 0:
        reserve('native_sql', f'agent_{test_name}')

    executed_model = (meta_ev.get('meta') or {}).get('executed_model')
    executed_provider = (meta_ev.get('meta') or {}).get('executed_provider')
    fallback_model = (meta_ev.get('meta') or {}).get('fallback_model')
    fallback_notice = (meta_ev.get('meta') or {}).get('fallback_notice')
    raw_error_detail = err_ev.get('detail') if err_ev else None

    trace_events = get_trace_events(rid)
    trace_models = [ev.get('executed_model') or ev.get('model') for ev in trace_events if ev.get('event') in ('provider_chain_attempt', 'provider_chain_success')]

    print(f"Duration: {duration:.2f}s | Status: {status_code} | Rows: {row_count}")
    print(f"Executed Provider: {executed_provider} | Executed Model: {executed_model}")
    print(f"Fallback Model: {fallback_model} | Fallback Notice: {fallback_notice}")
    print(f"Trace Models: {trace_models}")
    print(f"Answer snippet: {answer[:200]}")
    if raw_error_detail:
        print(f"Error Detail: {raw_error_detail}")

    return {
        'test_name': test_name,
        'question': question,
        'profile_selected': profile,
        'duration_s': round(duration, 2),
        'status': status_code,
        'row_count': row_count,
        'executed_model': executed_model,
        'executed_provider': executed_provider,
        'fallback_model': fallback_model,
        'fallback_notice': fallback_notice,
        'trace_models': trace_models,
        'answer_snippet': answer[:300],
        'error_detail': raw_error_detail,
        'ollama_before': ollama_before,
        'ollama_after': ollama_after,
        'ollama_cpu_delta': round(ollama_after.get('cpu', 0) - ollama_before.get('cpu', 0), 4)
    }

prof_gemini = {'id': 'prof-794900fbf254', 'provider': 'gemini', 'model': 'gemini-3.5-flash-lite'}
prof_groq = {'id': 'prof-b4fa9d2540c8', 'provider': 'custom', 'model': 'openai/gpt-oss-120b'}

# Test 1A: Gemini - General Chat («سلام»)
res_1a = ask("test_1a_gemini_greeting", "سلام", prof_gemini)

# Test 1B: Gemini - Open Tickets («تیکتای باز»)
res_1b = ask("test_1b_gemini_tickets", "تیکتای باز", prof_gemini)

# Test 2: Groq - Open Tickets («تیکتای باز»)
res_2 = ask("test_2_groq_tickets", "تیکتای باز", prof_groq)

# Budget check
b_final = json.loads(budget_path.read_text(encoding='utf-8'))
budget_summary = {
    'limits': b_final['limits'],
    'consumed': {
        'native_sql': b_final['native_sql'],
        'provider': b_final['provider'],
        'live_cycles': b_final['live_cycles']
    },
    'remaining': {
        'native_sql': b_final['limits']['native_sql'] - b_final['native_sql'],
        'provider': b_final['limits']['provider'] - b_final['provider'],
        'live_cycles': b_final['limits']['live_cycles'] - b_final['live_cycles']
    }
}
print("\n================== BUDGET SUMMARY ==================")
print(json.dumps(budget_summary, indent=2))

all_results = {
    'test_1a_gemini_greeting': res_1a,
    'test_1b_gemini_tickets': res_1b,
    'test_2_groq_tickets': res_2,
    'budget': budget_summary,
    'timestamp_utc': datetime.now(timezone.utc).isoformat()
}
out_file = OUT / 'live-verification-fix-e.json'
out_file.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding='utf-8')
print(f"\nAll verification results saved to: {out_file}")
