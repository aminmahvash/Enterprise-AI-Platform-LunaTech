import json

with open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_cycle3_results.json', encoding='utf-8') as f:
    d = json.load(f)

print(f"Cycle 3 Summary: {d['cases_passed']} PASS, {d['cases_failed']} FAIL, {d['cases_blocked']} BLOCKED out of {d['cases_total']}")
print("=" * 60)
for r in d['results']:
    res = r['result']
    cid = r['id']
    name = r['name']
    b = r['behavior']
    exp = r['expected_behavior']
    print(f"[{res}] {cid}: {name} (behavior: {b}, expected: {exp})")
