import json

with open('C:/Lunatech/review_out/dynamics-sales-b-20261104/suite34_cycle1_results.json', encoding='utf-8') as f:
    d = json.load(f)

r0 = d['results'][0]
print("ID:", r0['id'])
print("Name:", r0['name'])
t0 = r0['turns'][0]
print("Turn keys:", list(t0.keys()))
print("Answer:", t0.get('answer'))
print("Meta:", t0.get('meta'))
