import os,pathlib
from app.sql_agent.sql_budget import BudgetStore,SqlBudget
path=pathlib.Path(os.environ['TEMP'])/'quota.synthetic.json'
budget=SqlBudget(BudgetStore(path,codec=lambda value,**kw:value),'c'*32,'synthetic-scope')
assert budget.inspect()['automatic']==3
for _ in range(4):budget.reserve(actor='automatic')
assert budget.inspect()['automatic']==7
print('PHASE2_FRESH_PROCESS_RECOVERED',7)
