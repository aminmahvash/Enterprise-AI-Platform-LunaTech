import json

with open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_cycle1_results.json', encoding='utf-8') as f:
    d = json.load(f)

print(f"Cycle: {d.get('cycle')} | Total: {d.get('cases_total')} | Passed: {d.get('cases_passed')} | Failed: {d.get('cases_failed')} | Blocked: {d.get('cases_blocked')}")
print("=" * 70)

for r in d.get('results', []):
    ev = r.get('evaluation', {})
    status = ev.get('status')
    if status != 'PASS':
        print(f"FAIL: {r.get('id')} - {r.get('name')}")
        print(f"   Reason: {ev.get('reason')}")
        for t in r.get('turns', []):
            st = t.get('status')
            err = t.get('error_code')
            ans = (t.get('answer') or '')[:80].replace('\n', ' ')
            print(f"   Turn {t.get('turn_index')}: st={st}, err={err}, ans={ans}")
        print("-" * 50)
