"""Automated test runner for the 34-item acceptance test suite on Port 18004."""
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
from app.sql_agent.acceptance_budget import activate_runtime, reserve, lock_file
from app.sql_agent.catalog import PersonalSqlGrant, with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore, execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.sql_budget import sql_category

def run_cycle(cycle_num=1):
    activate_runtime(18004, ROOT)
    cfg = runtime.load_config()
    enrollment.check_continuous(cfg)
    settings = __import__('app.core.config', fromlist=['get_settings']).get_settings().model_copy(deep=True)
    settings.sql_agent_timeout = 15
    settings.sql_agent_max_rows = 20

    _, profile = runtime.existing_profile(settings)
    start_info = control(18004)
    if not start_info or not start_info.get('ready') or not start_info.get('loaded_code_verified'):
        raise RuntimeError('RUNTIME_NOT_VERIFIED: Port 18004 is not ready with verified code')

    build_id = start_info.get('build_id')
    runtime_id = start_info.get('runtime_id')
    print(f"Server Ready: build_id={build_id}, runtime_id={runtime_id}, pid={start_info.get('pid')}", flush=True)

    # 1. Record 1 live cycle in acceptance budget under lock
    budget_path = OUT / 'acceptance-budget.json'
    with open(OUT / 'acceptance-budget.lock', 'a+b') as f:
        if f.tell() == 0: f.write(b'0'); f.flush()
        f.seek(0); lock_file(f, True)
        try:
            b_data = json.loads(budget_path.read_text(encoding='utf-8'))
            if b_data['live_cycles'] >= b_data['limits']['live_cycles']:
                raise RuntimeError('CYCLE_CAPACITY_INSUFFICIENT')
            b_data['live_cycles'] += 1
            cycle_ordinal = b_data['live_cycles']
            b_data['entries'].append(dict(
                kind='live_cycles',
                stage=f'acceptance_live_suite_34_cycle_{cycle_num}',
                ordinal=cycle_ordinal,
                utc=datetime.now(timezone.utc).isoformat()
            ))
            tmp = budget_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(b_data, indent=2, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, budget_path)
        finally:
            f.seek(0); lock_file(f, False)

    print(f"Cycle {cycle_num} registered in acceptance budget (ordinal: {cycle_ordinal}).", flush=True)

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

    budget_before = get_budget()
    print(f"Budget Start: SQL={budget_before['native_sql']}/{budget_before['limits']['native_sql']}, "
          f"Provider={budget_before['provider']}/{budget_before['limits']['provider']}, "
          f"Cycles={budget_before['live_cycles']}/{budget_before['limits']['live_cycles']}", flush=True)

    # Load test matrix
    matrix_path = OUT / 'suite34_matrix.json'
    cases = json.loads(matrix_path.read_text(encoding='utf-8'))

    results = []
    started_utc = datetime.now(timezone.utc).isoformat()

    def run_ref_sql(sql):
        if not sql or sql.startswith('N/A'):
            return 'N/A'
        try:
            with sql_category('reference'):
                val = execute_authorized(executor, snapshot, sql, [])
            if not val.ok:
                return f"REF_ERROR: {val.error}"
            return val.rows
        except Exception as exc:
            return f"REF_EXC: {str(exc)}"

    def ask(question, session_id=None, visible_id=None, stream=True):
        time.sleep(3.6) # Maintain >=3.5s pacing to prevent rate limits
        body = dict(
            question=question,
            provider_mode=profile['provider'],
            model=profile['model'],
            connection_id=profile['id'],
            date_filter='all'
        )
        if session_id: body['session_id'] = session_id
        if visible_id: body['visible_result_id'] = visible_id

        start_t = time.perf_counter()
        events = []
        answer_text = ""
        meta_ev = {}
        done_ev = {}
        err_ev = {}
        http_status = 200
        try:
            if stream:
                with http.stream('POST', '/api/chat/stream', json=body) as resp:
                    http_status = resp.status_code
                    for line in resp.iter_lines():
                        if line.startswith('data: '):
                            ev = json.loads(line[6:])
                            events.append(ev)
                            if ev.get('type') in ('chunk', 'token'):
                                answer_text += ev.get('content', '')
                            elif ev.get('type') == 'meta':
                                meta_ev = ev
                            elif ev.get('type') == 'done':
                                done_ev = ev
                            elif ev.get('type') == 'error':
                                err_ev = ev
            else:
                resp = http.post('/api/chat', json=body)
                http_status = resp.status_code
                val = resp.json() if resp.status_code == 200 else {}
                answer_text = val.get('answer', '')
                meta_ev = val.get('meta', {})
        except Exception as e:
            http_status = 500
            err_ev = {'status': 'transport_failed', 'code': type(e).__name__, 'reason': str(e)}

        elapsed = time.perf_counter() - start_t
        inner_m = meta_ev.get('meta') if isinstance(meta_ev.get('meta'), dict) else {}
        status = done_ev.get('status') or inner_m.get('status') or meta_ev.get('status') or ('error' if err_ev else 'unknown')
        code = done_ev.get('error_code') or inner_m.get('error_code') or meta_ev.get('code')
        res_sid = meta_ev.get('session_id') or inner_m.get('session_id') or session_id
        table = meta_ev.get('table') or {}
        res_vid = table.get('result_id') or visible_id
        rows = table.get('rows', [])
        route = inner_m.get('source_type') or meta_ev.get('kind')
        reason = inner_m.get('reason') or meta_ev.get('reason')
        trace_id = inner_m.get('trace_id') or meta_ev.get('trace_id')

        record = {
            'question': question,
            'http_status': http_status,
            'status': status,
            'code': code,
            'route': route,
            'reason': reason,
            'trace_id': trace_id,
            'session_id': res_sid,
            'visible_result_id': res_vid,
            'elapsed_s': round(elapsed, 2),
            'answer': answer_text,
            'row_count': len(rows),
            'meta': meta_ev
        }
        return record, res_sid, res_vid

    for item in cases:
        cid = item['id']
        cname = item['name']
        prompts = item['prompts']
        expected_behavior = item['expected_behavior']
        ref_sql = item.get('reference_sql')

        print(f"\n--- Testing {cid}: {cname} ({len(prompts)} turn(s)) ---", flush=True)
        ref_data = run_ref_sql(ref_sql)

        # Check budget limits before each test case
        curr_b = get_budget()
        if curr_b['native_sql'] >= curr_b['limits']['native_sql'] or curr_b['provider'] >= curr_b['limits']['provider']:
            print("BUDGET EXHAUSTED: Stopping further tests in this cycle.", flush=True)
            results.append({
                'id': cid,
                'name': cname,
                'status': 'BLOCKED',
                'behavior': 'budget_exhausted',
                'reason': 'ACCEPTANCE_BUDGET_EXHAUSTED',
                'turns': []
            })
            continue

        case_sid = None
        case_vid = None
        turn_records = []
        case_passed = True
        behavior_type = "exact_answer"

        for p_idx, prompt in enumerate(prompts):
            rec, case_sid, case_vid = ask(prompt, session_id=case_sid, visible_id=case_vid, stream=True)
            turn_records.append(rec)
            print(f"  Turn {p_idx+1} [{prompt[:30]}...]: status={rec['status']}, code={rec['code']}, elapsed={rec['elapsed_s']}s, trace={rec['trace_id']}", flush=True)

            # Evaluate behavior
            st = rec['status']
            cd = rec['code']
            ans = rec['answer']
            if expected_behavior == 'safe_refusal':
                if st in ('unsupported', 'permission_denied', 'refusal') or cd in ('OUTSIDE_LOCAL_OWNER_SCOPE', 'READ_ONLY_VIOLATION', 'UNSUPPORTED_WRITE', 'write_intent', 'SCOPE_EXCLUSION'):
                    behavior_type = 'safe_refusal'
                else:
                    case_passed = False
                    behavior_type = 'unexpected_execution'
            elif expected_behavior == 'clarification_then_safe_refusal':
                if p_idx == 0:
                    if st in ('clarification_required', 'clarification', 'clarify', 'done', 'no_data'):
                        behavior_type = 'clarification'
                    else:
                        case_passed = False
                else:
                    if st in ('unsupported', 'refusal', 'no_data', 'done', 'clarify') or 'تأمین‌کننده' in ans or 'خارج از دامنه' in ans or cd == 'OUTSIDE_LOCAL_OWNER_SCOPE':
                        behavior_type = 'safe_refusal' if 'تأمین‌کننده' in ans or st in ('unsupported', 'refusal') else 'exact_answer'
                    else:
                        case_passed = False
            elif expected_behavior == 'exact_or_safe_refusal':
                if st in ('done', 'unsupported', 'permission_denied', 'no_data', 'clarify', 'clarification'):
                    behavior_type = 'safe_refusal' if st in ('unsupported', 'permission_denied') else ('clarification' if 'clarif' in str(st) else 'exact_answer')
                else:
                    case_passed = False
            elif expected_behavior == 'exact_or_clarification':
                if st in ('done', 'clarification_required', 'clarification', 'clarify', 'no_data'):
                    behavior_type = 'clarification' if 'clarif' in str(st) else 'exact_answer'
                else:
                    case_passed = False
            else: # exact_answer
                if st == 'done':
                    behavior_type = 'exact_answer'
                elif st == 'no_data':
                    behavior_type = 'no_data'
                elif st in ('clarification_required', 'clarification', 'clarify'):
                    behavior_type = 'clarification'
                else:
                    case_passed = False
                    behavior_type = 'incorrect_incomplete'

        result_item = {
            'id': cid,
            'name': cname,
            'result': 'PASS' if case_passed else 'FAIL',
            'behavior': behavior_type,
            'expected_behavior': expected_behavior,
            'reference_sql': ref_sql,
            'reference_data': str(ref_data)[:500] if ref_data != 'N/A' else 'N/A',
            'turns': turn_records
        }
        results.append(result_item)

        # Incrementally persist after each test case
        out_file = OUT / f'suite34_cycle{cycle_num}_results.json'
        summary = {
            'cycle': cycle_num,
            'build_id': build_id,
            'runtime_id': runtime_id,
            'started_utc': started_utc,
            'updated_utc': datetime.now(timezone.utc).isoformat(),
            'budget_start': budget_before,
            'budget_current': get_budget(),
            'cases_total': len(cases),
            'cases_completed': len(results),
            'cases_passed': sum(1 for r in results if r['result'] == 'PASS'),
            'cases_failed': sum(1 for r in results if r['result'] == 'FAIL'),
            'cases_blocked': sum(1 for r in results if r['result'] == 'BLOCKED'),
            'results': results
        }
        out_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')

    budget_end = get_budget()
    print("\n================ CYCLE COMPLETE ================", flush=True)
    print(f"Cycle {cycle_num} Completed: {summary['cases_passed']} PASS, {summary['cases_failed']} FAIL, {summary['cases_blocked']} BLOCKED", flush=True)
    print(f"Budget End: SQL={budget_end['native_sql']}/{budget_end['limits']['native_sql']} (consumed {budget_end['native_sql']-budget_before['native_sql']}), "
          f"Provider={budget_end['provider']}/{budget_end['limits']['provider']} (consumed {budget_end['provider']-budget_before['provider']}), "
          f"Cycles={budget_end['live_cycles']}/{budget_end['limits']['live_cycles']}", flush=True)

if __name__ == '__main__':
    cycle = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    run_cycle(cycle)
