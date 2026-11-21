import os,pathlib,json
from app.sql_agent.sql_budget import BudgetStore,SqlBudget,SqlBudgetDenied
path=pathlib.Path(os.environ['TEMP'])/'quota.synthetic.json'
budget=SqlBudget(BudgetStore(path,codec=lambda value,**kw:value),'c'*32,'synthetic-scope')
accepted=0
for _ in range(20):
    try:budget.reserve(actor='automatic');accepted+=1
    except SqlBudgetDenied:pass
print('ATOMIC_WORKER_ACCEPTED',accepted)
