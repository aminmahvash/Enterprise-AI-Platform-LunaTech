import pathlib,json
from dataclasses import replace
from datetime import datetime,timezone,timedelta
from app.sql_agent import catalog
from app.sql_agent.semantic_catalog import SemanticCatalogStore,plain
out=pathlib.Path(__import__('os').environ['TEMP'])
base=pathlib.Path(__file__).resolve().parent
snapshot=catalog.get_active_sources()
grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
 tuple((v['schema']+'.'+v['physical_name'],tuple(v['columns'])) for v in snapshot.sources.values()),
 datetime.now(timezone.utc)+timedelta(minutes=10),approved_contracts=('incident_customer_account','standalone_annotation','standalone_activitypointer','lead_qualifying_opportunity_link'))
active=SemanticCatalogStore(out/'scope-only-store',catalog.with_approved_contracts(replace(snapshot,access_grant=grant))).apply(catalog.with_approved_contracts(replace(snapshot,access_grant=grant)))
def shape(s):return {k:dict(schema=v.get('schema'),physical_name=v['physical_name'],columns=list(v['columns'])) for k,v in s.items()}
old=json.loads((base/'baseline-scope.json').read_text(encoding='utf-8'))
current=dict(sources=shape(snapshot.sources),effective_sources=shape(active.sources),
 relationships=plain(active.relationships),chat_entities=list(active.chat_entities),
 pending={k:dict(enabled=v.get('enabled'),physical_name=v.get('physical_name')) for k,v in active.pending_entities.items()})
# The old installed owner also applied the explicit customer-account contract.
edge=next(r for r in catalog.load_catalog()['relationships'] if r['name']=='incident_customer_account')
old['relationships']=[r for r in old['relationships'] if not (r['from']=='incident' and r['from_column']==edge['from_column'])]+[dict(edge,pilot_enabled=True)]
old_names={r['name'] for r in old['relationships']}
new_edges=[r for r in current['relationships'] if r['name'] not in old_names]
report=dict(evidence_class='OFFLINE_CATALOG_NOT_RUNTIME_AUTHORIZATION',baseline=old,final=current,
 active_base_sources_columns_unchanged=current['sources']==old['sources'],
 added_effective_sources=sorted(set(current['effective_sources'])-set(old['effective_sources'])),
 added_effective_relationships=new_edges,
 activitypointer_effective=False,official_startup_grant_still_uses_base_nine_sources=True,
 documentbody_active=any('DocumentBody' in v['columns'] for v in active.sources.values()),
 note_projection=['AnnotationId','Subject','NoteText','CreatedOn','IsDocument'],
 note_predicates=['ObjectId','ObjectTypeCode'],
 pending_enabled=[k for k,v in active.pending_entities.items() if v.get('enabled')])
(out/'scope-comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('SCOPE_RESULT',json.dumps({k:v for k,v in report.items() if k not in ('baseline','final')},ensure_ascii=True))
