import pathlib,os,json
from unittest.mock import patch
import test_golden_offline as g
from app.sql_agent.catalog import get_active_sources,PersonalSqlGrant,with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore
from app.sql_agent.language_interpreter import contract
from app.services.conversation_flow import plan_turn
from app.sql_agent.conversational_agent import prepare,response_schema
from dataclasses import replace
from datetime import datetime,timezone,timedelta
out=pathlib.Path(os.environ['TEMP']);snap=get_active_sources();grant=PersonalSqlGrant('LunaGroup_MSCRM',snap.catalog_version,tuple((v['schema']+'.'+v['physical_name'],tuple(v['columns'])) for v in snap.sources.values()),datetime.now(timezone.utc)+timedelta(hours=1),approved_contracts=('incident_customer_account','standalone_annotation','standalone_activitypointer','lead_qualifying_opportunity_link'))
snap=with_approved_contracts(replace(snap,access_grant=grant));store=SemanticCatalogStore(out/'synthetic-catalog',snap);active=store.apply(snap)
questions=[]
for q in ['فرصتهای باز را لیست کن','سرنخهای باز را لیست کن','آخرین یادداشتش چیست؟']:
 plan=plan_turn(q,{},[],'synthetic-probe',1);safe=contract(q,active,plan).document();request=prepare(q,active,plan,{})
 questions.append(dict(question=q,local_route=plan.route,schema_entities=list(safe['schema']),unknown_values=safe['unknown_values'],operations=response_schema(request)['schema']['properties']['operation']['enum']))
# Deliberately unsupported count column; the fake must not be trusted as a SQL validator.
invalid_count,_=g._fake_sql_execute(None,'SELECT COUNT_BIG([ColumnThatDoesNotExist]) AS [total_count] FROM [dbo].[Incident]',[],'Incident',1)
with patch.object(g,'INCIDENTS',[]):
 zero_count,_=g._fake_sql_execute(None,'SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident] WHERE [CustomerId]=?',[g.GUID_ACCT_NIROO],'Incident',1)
 non_count,_=g._fake_sql_execute(None,'SELECT [Title] FROM [dbo].[Incident]',[],'Incident',1)
data=dict(active_entities=list(active.sources),chat_entities=list(active.chat_entities),annotation_available='annotation' in active.sources,questions=questions,invalid_column_count_accepted=invalid_count,zero_fixture_count=zero_count,non_count_on_empty_fixture=non_count)
(out/'catalog-mock-probes.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');print('CATALOG_MOCK_PROBES',json.dumps(data,ensure_ascii=True))
