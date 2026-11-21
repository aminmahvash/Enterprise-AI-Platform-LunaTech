"""Read only current-reader effective access; no grants/data reads/privileged credential."""
import sys,json,logging
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent;sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.sql_budget import sql_category
cfg=r.load_config();e.check_continuous(cfg);budget=e.registered_budget(cfg);before=budget.inspect()['automatic'];client=r.OwnerReadOnlyClient(get_settings(),None,budget=budget)
conn=cur=None;report=dict(utc=datetime.now(timezone.utc).isoformat(),readonly=True,grants_executed=0,items=[])
try:
 conn=client._connect();conn.timeout=15;cur=conn.cursor()
 for name in ('InvoiceBase','QuoteBase','SalesOrderBase','InvoiceDetailBase','QuoteDetailBase','SalesOrderDetailBase','OpportunityProductBase','ProductBase','TransactionCurrencyBase'):
  with sql_category('metadata'):cur.execute("SELECT permission_name,subentity_name FROM sys.fn_my_permissions(?, 'OBJECT')",['dbo.'+name])
  rows=cur.fetchall();selected=[r[1] for r in rows if r[0]=='SELECT'];report['items'].append(dict(object='dbo.'+name,effective_select=bool(selected),selected_column_count=sum(bool(c) for c in selected),whole_object_select=any(not c for c in selected)))
except Exception as exc:report['error_type']=type(exc).__name__
finally:
 if cur:cur.close()
 if conn:conn.close()
 client.close();report['native_sql_delta']=budget.inspect()['automatic']-before;(OUT/'reader-access.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
