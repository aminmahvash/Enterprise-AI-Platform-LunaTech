"""Bounded SELECT verification through official owner setup; no launcher.

Never serializes CRM records, names, IDs, DSN, model payloads or credentials.
The owner instruction is actual consent, not a claimed interactive response.
"""
raise RuntimeError('DISABLED_OWNER_REQUIRES_INTERACTIVE_REVIEW')
import hashlib,json,logging,pathlib,re,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
DECISION='دسترسی من به دیتابیس به صورت کامل هست \nاما نباید کوعری غیر مجاز بزنی\nاما کوعری های رید اونلی مجاز هست به صورت کامل'
from app.sql_agent import owner_runtime,owner_enrollment,catalog
from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
from app.sql_agent.sql_budget import sql_category
from app.sql_agent.validator import validate_and_bound
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.semantic_request import parse_request
from app.sql_agent.owner_tools import sales_read
from app.sql_agent.owner_scope import bounded_sales_count
from app.sql.safety import validate_select

TARGETS=['dbo.'+name for name in catalog.MVP_TARGETS.values()]
METADATA=('SELECT x.n AS source, o.type_desc, COUNT_BIG(c.column_id) AS visible_columns, '
    "HAS_PERMS_BY_NAME(x.n,'OBJECT','SELECT') AS object_select, "
    "SUM(CASE WHEN HAS_PERMS_BY_NAME(x.n,'OBJECT','SELECT',c.name,'COLUMN')=1 THEN 1 ELSE 0 END) AS readable_columns "
    'FROM (VALUES '+','.join('(?)' for _ in TARGETS)+') AS x(n) '
    'LEFT JOIN sys.objects o ON o.object_id=OBJECT_ID(x.n) '
    'LEFT JOIN sys.columns c ON c.object_id=o.object_id '
    "GROUP BY x.n,o.type_desc,HAS_PERMS_BY_NAME(x.n,'OBJECT','SELECT') ORDER BY x.n")
validate_select(METADATA)
evidence=json.loads((out/'owner-instruction-gate/evidence.json').read_text())
assert evidence['source_unchanged'] and all(hashlib.sha256((root/p).read_bytes()).hexdigest()==sha for p,sha in evidence['source_hashes'].items())
current,_,_=owner_enrollment.review_document()
review=json.loads((out/'enrollment-review.json').read_text(encoding='utf-8'))
assert current==review['review'] and owner_enrollment.digest(current)==review['review_hash']
plan=dict(preflight_estimate=4+len(catalog.load_catalog()['tables']),metadata=2,product=5,reference=2,
          automatic_estimate=22,automatic_ceiling=50,owner_reserve=10,timeout_seconds=15,
          no_launcher=True,no_model_calls=True)
(out/'readonly-plan.json').write_text(json.dumps(plan,indent=2))
report=dict(start_utc=datetime.now(timezone.utc).isoformat(),status='running',registered=False,
            model_calls=0,launcher_started=False,cases=[],native_sends=[])
import pyodbc
native_connect=pyodbc.connect
class Cursor:
    def __init__(self,raw):self.raw=raw
    def execute(self,sql,*params):
        from app.sql_agent.sql_budget import _CATEGORY
        values=params[0] if len(params)==1 and isinstance(params[0],(tuple,list)) else params
        # All statements in this verifier are static SELECTs. Never save values.
        shape=re.sub(r"N?'(?:''|[^'])*'","'MASKED'",sql)
        item=dict(sql=shape,params=['MASKED']*len(values),category=_CATEGORY.get(),failed=False)
        report['native_sends'].append(item)
        try:self.raw.execute(sql,*params)
        except Exception:item['failed']=True;raise
        return self
    def __getattr__(self,n):return getattr(self.raw,n)
class Connection:
    def __init__(self,raw):self.raw=raw
    @property
    def timeout(self):return self.raw.timeout
    @timeout.setter
    def timeout(self,v):self.raw.timeout=v
    def cursor(self):return Cursor(self.raw.cursor())
    def __getattr__(self,n):return getattr(self.raw,n)
pyodbc.connect=lambda *a,**k:Connection(native_connect(*a,**k))
client=None
def save():
    if client:report['budget']=client.metrics()
    (out/'readonly-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
try:
    config,client=owner_runtime.setup_config(review=out/'enrollment-review.json',confirmation=DECISION,
        consent_source='owner_instruction',keep_client=True)
    client.actor='automatic';client._cached_connection.actor='automatic'
    report.update(registered=True,authorized_from=config['authorized_from'],authorized_until=config['authorized_until'],
        scope_hash=config['scope_hash'],consent_source=config['owner_consent']['source'])
    save()
    with sql_category('metadata'):
        result=client.exec_readonly(METADATA,TARGETS,max_rows=20,timeout=15)
    if result['truncated']:raise RuntimeError('METADATA_TRUNCATED')
    report['source_access']=result['rows'];save()
    base=owner_enrollment.restricted_snapshot()
    grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',base.catalog_version,
        tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in base.sources.values()),
        datetime.fromisoformat(config['authorized_until']),approved_contracts=owner_enrollment.CONTRACTS)
    base=catalog.with_approved_contracts(__import__('dataclasses').replace(base,access_grant=grant))
    store=SemanticCatalogStore(owner_runtime.config_path().parent/'semantic-catalog',base)
    snapshot=store.apply(base);executor=SqlExecutor(client._settings,client=client)
    def reference(sql,params=()):
        bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
        with sql_category('reference'):r=execute_authorized(executor,snapshot,bounded,list(params))
        if not r.ok or r.truncated:raise RuntimeError('REFERENCE_FAILED_OR_TRUNCATED')
        return r.rows
    cols=[('incident','StateCode'),('incident','PriorityCode'),('opportunity','StatusCode'),('lead','StateCode')]
    predicates=[];params=[1065]
    for entity,column in cols:
        predicates.append('([ObjectTypeCode]=? AND [AttributeName]=?)');params += [snapshot.entity_codes[entity],column.lower()]
    query=('SELECT TOP 20 [ObjectTypeCode],[AttributeName],[AttributeValue],[Value] FROM dbo.StringMapBase '
        'WHERE [LangId]=? AND ('+' OR '.join(predicates)+') ORDER BY [ObjectTypeCode],[AttributeName],[AttributeValue],[StringMapId]')
    with sql_category('metadata'):labels=client.exec_readonly(query,params,max_rows=20,timeout=15)
    if labels['truncated']:raise RuntimeError('LABEL_METADATA_TRUNCATED')
    for entity,column in cols:
        seen={r['AttributeValue']:r['Value'] for r in labels['rows'] if r['ObjectTypeCode']==snapshot.entity_codes[entity] and r['AttributeName'].lower()==column.lower()}
        expected=snapshot.sources[entity]['option_values'][column]
        if expected.get('status')!='observed_metadata_unambiguous' or any(seen.get(v['value'])!=v['label'] for v in expected['values']):
            raise RuntimeError('TENANT_OPTION_LABEL_MISMATCH')
    report['option_labels']='matched_same_tenant_metadata';save()
    references={}
    for entity,column in (('opportunity','StatusCode'),('lead','StateCode')):
        name=snapshot.sources[entity]['physical_name']
        references[entity]=reference('SELECT ['+column+'], COUNT_BIG(*) AS [n] FROM dbo.['+name+'] GROUP BY ['+column+']')
    for question in ('تعداد کل فرصتهای فروش','تعداد فرصتهای برنده','تعداد فرصتهای در جریان','تعداد کل سرنخها','تعداد سرنخهای باز'):
        request=parse_request(question,snapshot)
        if not bounded_sales_count(request,snapshot):raise RuntimeError('SCOPED_COUNT_NOT_ADMITTED')
        expected=sum(r['n'] for r in references[request.entity] if all(r[p.column] in p.values for p in request.predicates))
        result=sales_read(request,snapshot,client._settings,executor,'readonly-verification')
        match=result['table']['rows']==[{'total_count':expected}]
        report['cases'].append(dict(entity=request.entity,operation='count',filtered=bool(request.predicates),
            match=match,validation='passed',count=expected))
        save()
        if not match:raise RuntimeError('COUNT_REFERENCE_MISMATCH')
    report['status']='readonly_counts_verified'
except Exception as exc:
    code=str(exc);report.update(status='stopped',stop_code=code if re.fullmatch('[A-Z_]{1,100}',code) else type(exc).__name__)
finally:
    report['end_utc']=datetime.now(timezone.utc).isoformat();save()
    if client:client.close()
    pyodbc.connect=native_connect
print(json.dumps({k:report.get(k) for k in ('status','stop_code','registered','authorized_from','authorized_until','budget','cases')}))
