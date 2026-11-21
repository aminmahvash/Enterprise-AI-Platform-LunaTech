import json,pathlib,uuid
from unittest.mock import patch
import test_golden_offline as g
from app.services.filter_coverage import extract_question_conditions
from app.services.chat_service import _coverage_guard
from app.sql_agent.catalog import get_active_sources
from app.sql_agent.semantic_catalog import SemanticCatalogStore
root=pathlib.Path.cwd()
cases=json.loads((root/'backend/golden_dataset.json').read_text(encoding='utf-8'))
records=[]
with g._offline_stubs():
 service=g.build_chat_service()
 for number in (28,29):
  case=next(c for c in cases if c['id']==number);sid='review-'+str(number)
  for idx,turn in enumerate(case.get('session') or [case]):
   if idx==2 and number==29:sid='review-independent'
   from test_offline_guard import CALL_SPY
   CALL_SPY.clear()
   result=service.ask(turn['question'],session_id=sid)
   rec={'case':number,'turn':idx+1,'route':(result.meta or {}).get('route'),'kind':result.kind,'reason':(result.meta or {}).get('reason'),'sql_calls':[dict(x) for x in CALL_SPY],'context_customer_bound':bool((service._sessions.get_conversation_context(sid) or {}).get('customer'))}
   records.append(rec)
 # Controlled resolver failures: no app/source code changes.
 for fault,ret in [('none',None),('exception',RuntimeError('synthetic-resolve-fault'))]:
  with patch.object(g.Company360Service,'resolve_account_canonical',side_effect=ret if fault=='exception' else None,return_value=ret if fault=='none' else None):
   CALL_SPY.clear();result=service.ask('تعداد تیکتهای شرکت مشتری ناموجود نمونه',session_id='fail-'+fault)
   records.append({'probe':'failed_resolver_'+fault,'kind':result.kind,'reason':(result.meta or {}).get('reason'),'sql_calls':[dict(x) for x in CALL_SPY]})
for question in ['تیکتهای باز','تیکتهای بسته','تیکتهای لغوشده','تیکتهای با وضعیت 6']:
 conditions=extract_question_conditions(question,route='INCIDENT_DATE_LIST_SQL')
 guarded=_coverage_guard(question=question,route='INCIDENT_DATE_LIST_SQL',session_id='guard-review')
 records.append({'probe':'incident_coverage_without_status_plan','question':question,'requested_statuses':sorted(conditions.status),'guard_rejected':guarded is not None})
path=pathlib.Path(__import__('os').environ['TEMP'])/'sql-scope-probes.json'
path.write_text(json.dumps(records,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('SCOPE_PROBE_RESULT',[(x.get('case',x.get('probe')),x.get('turn'),x.get('kind'),len(x.get('sql_calls',[])),x.get('guard_rejected')) for x in records])
print('SCOPE_PROBE_OUTPUT',path)

