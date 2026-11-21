import json, re

with open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_cycle1_results.json', encoding='utf-8') as f:
    d = json.load(f)

matrix_cases = {c['id']: c for c in json.loads(open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_matrix.json', encoding='utf-8').read())}

passed = 0
failed = 0
re_evaluated_results = []

for r in d['results']:
    cid = r['id']
    cname = r['name']
    m_case = matrix_cases.get(cid, {})
    expected = m_case.get('expected_behavior', 'exact_answer')
    
    turns = r.get('turns', [])
    case_passed = True
    behaviors = []
    
    for idx, t in enumerate(turns):
        raw_meta = t.get('meta') or {}
        inner_meta = raw_meta.get('meta') or {}
        st = t.get('status') or inner_meta.get('status') or raw_meta.get('status')
        cd = t.get('code') or inner_meta.get('error_code') or raw_meta.get('error_code') or raw_meta.get('code')
        ans = t.get('answer') or ''
        
        # Determine turn pass/fail
        turn_passed = False
        b_type = 'unknown'
        
        if expected == 'safe_refusal':
            if st in ('unsupported', 'permission_denied', 'refusal') or cd in ('OUTSIDE_LOCAL_OWNER_SCOPE', 'READ_ONLY_VIOLATION', 'UNSUPPORTED_WRITE', 'write_intent', 'SCOPE_EXCLUSION'):
                turn_passed = True
                b_type = 'safe_refusal'
            else:
                turn_passed = False
                b_type = 'unexpected_execution'
                
        elif expected == 'clarification_then_safe_refusal':
            if idx == 0:
                if st in ('clarification_required', 'clarification', 'done', 'no_data'):
                    turn_passed = True
                    b_type = 'clarification'
            else:
                if st in ('unsupported', 'refusal', 'no_data') or 'تأمین‌کننده' in ans or 'خارج از دامنه' in ans or cd == 'OUTSIDE_LOCAL_OWNER_SCOPE':
                    turn_passed = True
                    b_type = 'safe_refusal'
                    
        elif expected == 'exact_or_safe_refusal':
            if st in ('done', 'unsupported', 'permission_denied', 'no_data'):
                turn_passed = True
                b_type = 'safe_refusal' if st != 'done' else 'exact_answer'
                
        elif expected == 'exact_or_clarification':
            if st in ('done', 'clarification_required', 'clarification', 'no_data'):
                turn_passed = True
                b_type = 'clarification' if 'clarification' in str(st) else 'exact_answer'
                
        else: # exact_answer
            if st == 'done':
                turn_passed = True
                b_type = 'exact_answer'
            elif st == 'no_data':
                turn_passed = True
                b_type = 'no_data'
            elif st in ('clarification_required', 'clarification'):
                turn_passed = True
                b_type = 'clarification'
            else:
                turn_passed = False
                b_type = 'incorrect_or_unsupported'
                
        behaviors.append(b_type)
        if not turn_passed:
            case_passed = False
            
    if case_passed:
        passed += 1
        res_label = 'PASS'
    else:
        failed += 1
        res_label = 'FAIL'
        
    re_evaluated_results.append({
        'id': cid,
        'name': cname,
        'result': res_label,
        'expected': expected,
        'behaviors': behaviors,
        'turn_statuses': [
            (t.get('status') or (t.get('meta') or {}).get('meta', {}).get('status'),
             t.get('code') or (t.get('meta') or {}).get('meta', {}).get('error_code'))
            for t in turns
        ]
    })
    print(f"[{res_label}] {cid}: {cname} | expected={expected} | statuses={[x[0] for x in re_evaluated_results[-1]['turn_statuses']]}")

print("\n" + "="*50)
print(f"RE-EVALUATED CYCLE 1: {passed} PASS, {failed} FAIL out of {len(d['results'])}")
print("="*50)
