import json

with open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_cycle2_results.json', encoding='utf-8') as f:
    d = json.load(f)

for r in d['results']:
    if r['id'] in ('B22', 'E32', 'C25', 'C27'):
        print(f"=== {r['id']}: {r['name']} ===")
        for idx, t in enumerate(r['turns']):
            print(f" Turn {idx+1}: st={t['status']}, cd={t['code']}, ans={repr(t['answer'][:100])}")
