import os,pathlib
from datetime import datetime,timezone,timedelta
from app.sql_agent.sql_budget import BudgetStore,SqlBudget
path=pathlib.Path(os.environ['TEMP'])/'quota.synthetic.json'
budget=SqlBudget(BudgetStore(path,codec=lambda value,**kw:value),'c'*32,'synthetic-scope')
now=datetime.now(timezone.utc);budget.initialize(now,now+timedelta(hours=1),create=True);budget.activate()
for _ in range(3):budget.reserve(actor='automatic')
assert budget.inspect()['automatic']==3
print('PHASE1_PERSISTED',3)
