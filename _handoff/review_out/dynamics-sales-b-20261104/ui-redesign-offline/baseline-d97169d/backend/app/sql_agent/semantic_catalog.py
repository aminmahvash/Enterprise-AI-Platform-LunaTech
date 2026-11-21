"""Versioned semantic policy overlays the immutable SQL access ceiling.

No credentials, SQL expressions or record values belong in a document. The
local owner store is independent of Git; the immutable repository file is its
seed only. Publication cannot create a SQL source, column, join or grant.
"""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime,timezone
from hashlib import sha256
import copy,json,os,secrets,threading
from pathlib import Path
from app.sql_agent.catalog import CatalogConfigError,SqlAccessDenied,_freeze
from app.core.text_normalization import normalize_text

SEED=Path(__file__).with_name('incident_semantic_catalog.v1.json')
_LOCKS={};_LOCK=threading.Lock()

class MetadataReadBlocked(RuntimeError):
    """Global I/O/security stop, without connection details or record data."""

def plain(value):
    from collections.abc import Mapping
    if isinstance(value,Mapping):return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [plain(v) for v in value]
    return value

def digest(value):return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()

def entity_policy(snapshot,key):
    policy=json.loads(SEED.read_text(encoding='utf-8'))
    if key=='incident':return policy
    spec=snapshot.sources[key];semantic=spec.get('semantic',{})
    fields=[c for c in (spec.get('id_column'),semantic.get('name_column')) if c in spec['columns']]
    return dict(policy,entity=key,label_fa=semantic.get('label_fa') or key,key_column=spec.get('id_column'),
        title_column=semantic.get('name_column'),created_column=semantic.get('created_column'),
        list_fields=fields,detail_fields=fields,open_label=None,priority_order_labels=[],default_sort=[],
        provenance='Existing authorized source metadata only; draft, no business meanings inferred.')

def seed(snapshot):
    policy=json.loads(SEED.read_text(encoding='utf-8'))
    spec=snapshot.sources.get('incident',{})
    cols=list(spec.get('columns',()))
    return dict(schema_version=1,entity='incident',enabled=bool(cols),source_version=snapshot.catalog_version,
        source=dict(schema=spec.get('schema'),physical_name=spec.get('physical_name')),
        columns=cols,list_fields=[c for c in policy['list_fields'] if c in cols],
        detail_fields=[c for c in policy['detail_fields'] if c in cols],
        relationships=[r['name'] for r in snapshot.relationships if r['from']=='incident'],
        relationship_metadata=[plain(r) for r in snapshot.relationships if r['from']=='incident'],
        policy=policy,option_values=plain(spec.get('option_values',{})),
        column_metadata=plain(spec.get('column_metadata',{})),
        provenance=dict(source='approved_repository_catalog',checked_at=spec.get('metadata_verified_at'),
            primary_key=plain(spec.get('primary_key',{})),timezone='unconfirmed'))

def semantic_values(document):
    options=document.get('option_values',{});policy=document['policy']
    def resolve(column,labels):
        info=options.get(column,{})
        if info.get('status')!='observed_metadata_unambiguous':return ()
        result=[]
        for label in labels:
            matches=[v['value'] for v in info.get('values',()) if normalize_text(v['label'])==normalize_text(label)]
            if len(matches)!=1 or type(matches[0]) is not int:return ()
            result.extend(matches)
        return tuple(result) if len(set(result))==len(result) else ()
    return resolve('StateCode',[policy['open_label']]),resolve('PriorityCode',policy['priority_order_labels'])

def validate(document,snapshot,*,publish=True):
    if not isinstance(document,dict) or set(document)!=set(seed(snapshot)):
        raise CatalogConfigError('ساختار نسخه کاتالوگ معتبر نیست.')
    key=document.get('entity');spec=snapshot.sources.get(key,{})
    if publish and key!='incident':raise CatalogConfigError('در این دور فقط انتشار تیکت و وابستگی‌های مجاز آن امکان دارد.')
    if document.get('schema_version')!=1 or document.get('source_version')!=snapshot.catalog_version:
        raise CatalogConfigError('نسخه منابع با پیش‌نویس سازگار نیست؛ استخراج دوباره لازم است.')
    if document.get('source')!=dict(schema=spec.get('schema'),physical_name=spec.get('physical_name')):
        raise CatalogConfigError('منبع اجرایی را نمی‌توان در پنل تغییر داد.')
    if type(document.get('enabled')) is not bool:raise CatalogConfigError('وضعیت منبع معتبر نیست.')
    for field,ceiling in [('columns',spec.get('columns',())),('list_fields',document.get('columns',())),
                          ('detail_fields',document.get('columns',()))]:
        values=document.get(field)
        if (not isinstance(values,list) or len(values)!=len(set(values)) or not set(values)<=set(ceiling)):
            raise CatalogConfigError('فیلد خارج از مجوز یا انتخاب نامعتبر است.')
    required={spec.get('id_column'),'CreatedOn','StateCode'} if key=='incident' else {spec.get('id_column')}
    if document['enabled'] and (not required<=set(document['columns']) or spec.get('id_column') not in document['list_fields']):
        raise CatalogConfigError('شناسه، تاریخ ایجاد و وضعیت برای این قرارداد لازم‌اند.')
    if document['enabled'] and document['column_metadata'].get(spec.get('id_column'),{}).get('is_nullable') is not False:
        raise CatalogConfigError('قرارداد شناسه غیرnull تأیید نشده است.')
    allowed={r['name'] for r in snapshot.relationships if r['from']==key}
    if not isinstance(document.get('relationships'),list) or not set(document['relationships'])<=allowed:
        raise CatalogConfigError('رابطه خارج از مجوز فعال نمی‌شود.')
    for rel in snapshot.relationships:
        if rel['name'] in document['relationships'] and rel['from_column'] not in document['columns']:
            raise CatalogConfigError('ستون لازم رابطه انتخاب نشده است.')
    expected_relations=[plain(r) for r in snapshot.relationships if r['from']==key]
    if document['relationship_metadata']!=expected_relations:raise CatalogConfigError('منشأ رابطه قابل تغییر نیست.')
    if (not isinstance(document['column_metadata'],dict) or
            any(c not in spec['columns'] or not isinstance(m,dict) or not isinstance(m.get('data_type'),str)
                or type(m.get('is_nullable')) is not bool for c,m in document['column_metadata'].items())
            or not set(document['columns'])<=set(document['column_metadata'])):
        raise CatalogConfigError('تعریف نوع یا nullable فیلدها معتبر نیست.')
    if document['policy']!=entity_policy(snapshot,key):
        raise CatalogConfigError('پنل مجوز SQL، expression یا تغییر قرارداد کسب‌وکار را نمی‌پذیرد.')
    for column,info in document['option_values'].items():
        if column not in spec['columns'] or not isinstance(info,dict):raise CatalogConfigError('گزینه نامعتبر است.')
        if info.get('status')=='observed_metadata_unambiguous':
            values=info.get('values',[])
            if (type(info.get('language_id')) is not int or not values or
                    any(type(v.get('value')) is not int or not isinstance(v.get('label'),str) or not v['label'].strip() or len(v['label'])>500 for v in values)
                    or len({v['value'] for v in values})!=len(values)):
                raise CatalogConfigError('برچسب متعارض یا ناقص معتبر نیست.')
    opened,_=semantic_values(document) if key=='incident' else ((),())
    if document['enabled'] and key=='incident' and len(opened)!=1:
        raise CatalogConfigError('معنای باز از نگاشت رسمی همین تیکت تأیید نشده است.')
    return document

class SemanticCatalogStore:
    def __init__(self,folder,snapshot,*,reader=None):
        self.folder=Path(folder);self.base=snapshot;self.reader=reader
        with _LOCK:self.lock=_LOCKS.setdefault(str(self.folder.resolve()),threading.RLock())
        self._existence={}
        with self.transaction():
            if not self.path.exists():
                doc=validate(seed(snapshot),snapshot);version=digest(doc)
                self._write(dict(schema_version=1,generation=0,epoch=0,active=version,versions={version:doc},drafts={},audit=[]))
            self._read()

    @property
    def path(self):return self.folder/'semantic-catalog.json'

    @contextmanager
    def transaction(self):
        self.folder.mkdir(parents=True,exist_ok=True)
        with self.lock:
            # Cross-process publication CAS: the owner server and a QA process
            # cannot silently overwrite each other. Existing SQL timeouts stay.
            with (self.folder/'catalog.lock').open('a+b') as f:
                if f.tell()==0:f.write(b'0');f.flush()
                f.seek(0)
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(),msvcrt.LK_LOCK,1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(),fcntl.LOCK_EX)
                try:yield
                finally:
                    f.seek(0)
                    if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(f.fileno(),fcntl.LOCK_UN)

    def _read(self):
        try:
            state=json.loads(self.path.read_text(encoding='utf-8'))
            if set(state)!={'schema_version','generation','epoch','active','versions','drafts','audit'} or state['schema_version']!=1 or type(state['generation']) is not int or type(state['epoch']) is not int:raise ValueError()
            doc=state['versions'][state['active']]
            if digest(doc)!=state['active']:raise ValueError()
            validate(doc,self.base)
            return state
        except (OSError,ValueError,TypeError,KeyError):
            raise CatalogConfigError('نسخه فعال کاتالوگ خراب یا ناسازگار است؛ خواندن داده متوقف شد و نسخه پیش‌فرض جایگزین نشد.') from None

    def _write(self,state):
        temp=self.folder/('catalog-'+secrets.token_hex(8)+'.tmp')
        try:
            with temp.open('x',encoding='utf-8') as f:
                json.dump(state,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(temp,self.path)
        finally:
            if temp.exists():temp.unlink() # Only the freshly-created private temp.

    def current(self):
        with self.transaction():return copy.deepcopy(self._read())

    def apply(self,snapshot):
        state=self.current();doc=state['versions'][state['active']]
        validate(doc,self.base)
        if snapshot.catalog_version!=self.base.catalog_version:
            raise CatalogConfigError('سقف دسترسی منابع عوض شده است؛ snapshot تازه لازم است.')
        if doc['enabled'] and not set(doc['columns'])<=set(snapshot.sources.get('incident',{}).get('columns',())):
            raise CatalogConfigError('نسخه جدید نمی‌تواند دسترسی snapshot قبلی را افزایش دهد؛ درخواست تازه لازم است.')
        sources=plain(snapshot.sources)
        if not doc['enabled']:sources.pop('incident',None)
        elif 'incident' in sources:
            spec=sources['incident'];spec['columns']=doc['columns']
            spec['column_metadata']={c:doc['column_metadata'][c] for c in doc['columns']}
            spec['option_values']={c:v for c,v in doc['option_values'].items() if c in doc['columns']}
            spec['semantic_catalog']=plain(doc['policy'])
            spec['semantic_catalog'].update(priority_values=list(semantic_values(doc)[1]),
                list_fields=doc['list_fields'],detail_fields=doc['detail_fields'],open_values=list(semantic_values(doc)[0]))
        relations=tuple(r for r in snapshot.relationships if r['from']!='incident' or r['name'] in doc['relationships'])
        # Stage 2 owner scope: existing sales sources and record-bound notes.
        # No pending source or unrelated activity data becomes executable.
        dependencies={'incident','stringmap','account','contact','systemuser','opportunity','lead','annotation',
                      'quote','quotedetail','salesorder','salesorderdetail','invoice','invoicedetail','product','transactioncurrency','opportunityproduct'}
        if snapshot.owner_decisions.get('bound_activity_read_v1'):dependencies.add('activitypointer')
        sources={k:v for k,v in sources.items() if k in dependencies}
        # Metadata discovery in 497a82f is not approval to activate new JOINs.
        # Current-record notes use typed predicates; sales list/count tools need no new JOIN.
        metadata_only_edges={'opportunity_lead','lead_qualifying_opportunity',
                             'annotation_object_opportunity','annotation_object_lead'}
        relations=tuple(r for r in relations if r['from'] in sources and r['to'] in sources
                         and (r['name'] not in metadata_only_edges or snapshot.owner_decisions.get('sales_read_v1')))
        chat=('incident','opportunity','lead','account','contact','systemuser','quote','salesorder','invoice','product','transactioncurrency','opportunityproduct') if self.base.catalog_llm else ('incident','opportunity','lead')
        return replace(snapshot,sources=sources,relationships=relations,semantic_version=state['active']+':'+str(state['epoch']),
                       execution_policy=self,chat_entities=tuple(k for k in chat if k in sources),catalog_llm=self.base.catalog_llm)

    def assert_execution(self,snapshot,sql):
        from sqlglot import parse_one,exp
        state=self.current()
        # Even a previously snapped request must not start or publish results
        # after a new version/disable. A running driver call retains its normal
        # cancellation/timeout, but its late result is discarded.
        if state['active']+':'+str(state['epoch'])!=snapshot.semantic_version:raise SqlAccessDenied('نسخه منابع تغییر کرده است؛ درخواست را دوباره ارسال کنید.')
        current=self.apply(self.base)
        tables={s['physical_name'].lower() for s in current.sources.values()}
        for t in parse_one(sql,read='tsql').find_all(exp.Table):
            if t.name.lower() not in tables:raise SqlAccessDenied('این منبع غیرفعال یا خارج از دامنه است.')

    @contextmanager
    def admission(self,snapshot,sql):
        # Publication waits for an already-admitted bounded driver call.
        # Once disable is acknowledged, even old snapshots cannot start.
        with self.transaction():
            state=self._read()
            if state['active']+':'+str(state['epoch'])!=snapshot.semantic_version:
                raise SqlAccessDenied('نسخه منابع تغییر کرده است؛ درخواست را دوباره ارسال کنید.')
            yield

    def discover(self,offset=0,limit=5,*,check_data=False):
        if type(offset) is not int or type(limit) is not int or offset<0 or not 1<=limit<=5:raise CatalogConfigError('صفحه منابع معتبر نیست.')
        state=self.current();doc=state['versions'][state['active']];items=[]
        names=[k for k in self.base.sources if k!='stringmap']
        global_stop=False
        for key in names[offset:offset+limit]:
            spec=self.base.sources[key];data=self._existence.get(key)
            if check_data and key in ('activitypointer','annotation'):
                # No unrelated activity/note row is probed from the admin panel.
                data=dict(status='record_scope_required',checked_at=None)
            elif check_data and self.reader and not global_stop:
                if not data or (datetime.now(timezone.utc)-datetime.fromisoformat(data['checked_at'])).total_seconds()>60:
                    try:data=dict(status='has_data' if self.reader.has_data(key) else 'no_visible_data_observed',checked_at=now())
                    except (MetadataReadBlocked,SqlAccessDenied,PermissionError):
                        data=dict(status='blocked',checked_at=now());global_stop=True
                    except Exception:data=dict(status='blocked',checked_at=now())
                    self._existence[key]=data
            if global_stop and not data:data=dict(status='blocked',checked_at=now())
            items.append(dict(id=key,logical_name=key,label=spec.get('semantic',{}).get('label_fa') or key,
                source=spec['physical_name'],query_authorized=True,activation_allowed=key=='incident',
                catalog_status=('active' if doc['enabled'] else 'disabled') if key=='incident' else 'draft_only',
                data=data or dict(status='unknown',checked_at=None),count=None))
        return dict(items=items,total=len(names),offset=offset,limit=limit,generation=state['generation'],active_version=state['active'])

    def extract(self,keys,actor,expected_generation):
        if not isinstance(keys,list) or not 1<=len(keys)<=5 or len(keys)!=len(set(keys)) or any(k not in self.base.sources or k=='stringmap' for k in keys):
            raise CatalogConfigError('فقط شناسه منابع مجاز فهرست‌شده پذیرفته می‌شود.')
        with self.transaction():
            if type(expected_generation) is not int or self._read()['generation']!=expected_generation:
                raise CatalogConfigError('نسخه پنل تغییر کرده است؛ پیش از خواندن metadata دوباره بارگذاری کنید.')
        results=[]
        for key in keys:
            try:
                if self.reader is None:raise CatalogConfigError('مسیر metadata زنده فراهم نیست.')
                doc=self.reader.extract(key)
                with self.transaction():
                    state=self._read()
                    if state['generation']!=expected_generation:raise CatalogConfigError('نسخه پنل تغییر کرده است؛ دوباره بارگذاری کنید.')
                    if len(state['drafts'])>=20:raise CatalogConfigError('سقف پیش‌نویس محلی پر شده است.')
                    ident=secrets.token_hex(16)
                    state['drafts'][ident]=dict(id=ident,revision=0,entity=key,status='extracted',document=doc,
                        reviewed=False,created_at=now(),created_by=actor)
                    state['generation']+=1;expected_generation=state['generation'];self._write(state)
                results.append(dict(entity=key,status='success',draft_id=ident))
            except (MetadataReadBlocked,SqlAccessDenied,PermissionError):
                results.append(dict(entity=key,status='blocked',message='خواندن metadata به علت مهلت، دسترسی یا خطای اتصال متوقف شد.'))
                break
            except Exception:
                results.append(dict(entity=key,status='error',message='استخراج انجام نشد؛ مجوز، مهلت یا نسخه منابع را بررسی کنید.'))
        return dict(results=results,generation=self.current()['generation'])

    def review(self,ident,changes,actor,revision):
        allowed={'columns','list_fields','detail_fields','relationships'}
        if not isinstance(changes,dict) or set(changes)-allowed:raise CatalogConfigError('ویرایش فقط انتخاب ساختاری فیلدها و روابط است.')
        with self.transaction():
            state=self._read();draft=state['drafts'].get(ident)
            if not draft or draft['revision']!=revision:raise CatalogConfigError('پیش‌نویس تغییر کرده یا موجود نیست.')
            if draft.get('kind')=='application_metadata':raise CatalogConfigError('این پیش‌نویس فقط metadata است؛ نگاشت connector و مجوز داده پیش از انتشار لازم است.')
            doc=copy.deepcopy(draft['document']);doc.update(changes)
            validate(doc,self.base,publish=draft['entity']=='incident')
            draft.update(document=doc,reviewed=True,revision=revision+1,reviewed_by=actor,status='reviewed')
            state['generation']+=1;self._write(state);return copy.deepcopy(draft)

    def publish(self,actor,expected_generation,*,draft_id=None,enabled=None,rollback=None):
        with self.transaction():
            state=self._read()
            if type(expected_generation) is not int or state['generation']!=expected_generation:raise CatalogConfigError('نسخه فعال تغییر کرده است؛ دوباره بارگذاری کنید.')
            previous=state['active'];doc=copy.deepcopy(state['versions'][previous]);action='publish'
            if draft_id is not None:
                draft=state['drafts'].get(draft_id)
                if draft and draft.get('kind')=='application_metadata':raise CatalogConfigError('استخراج metadata مجوز فعال‌سازی داده نیست؛ نگاشت و مجوز منابع هنوز تأیید نشده است.')
                if not draft or not draft['reviewed']:raise CatalogConfigError('پیش‌نویس باید بازبینی و تأیید شود.')
                doc=copy.deepcopy(draft['document'])
            elif rollback is not None:
                if rollback not in state['versions']:raise CatalogConfigError('نسخه بازگشت معتبر نیست.')
                doc=copy.deepcopy(state['versions'][rollback]);action='rollback'
            elif type(enabled) is bool:doc['enabled']=enabled;action='enable' if enabled else 'disable'
            else:raise CatalogConfigError('عملیات انتشار معتبر نیست.')
            validate(doc,self.base);version=digest(doc)
            if version not in state['versions'] and len(state['versions'])>=32:raise CatalogConfigError('سقف نسخه‌های محلی پر شده است.')
            state['versions'][version]=doc;state['active']=version;state['generation']+=1;state['epoch']+=1
            state['audit']=(state['audit']+[dict(actor=actor,at=now(),previous=previous,version=version,action=action)])[-100:]
            self._write(state)
            return dict(active_version=version,generation=state['generation'],action=action)

    def extract_application_metadata(self,keys,reader,actor,expected_generation):
        """Extend the same draft/version store, without touching its access ceiling."""
        from app.sql_agent.dynamics_metadata import refresh_document
        if not isinstance(keys,list) or not 1<=len(keys)<=6 or len(set(keys))!=len(keys):
            raise CatalogConfigError('یک تا شش موجودیت منتخب لازم است.')
        results=[]
        for key in keys:
            with self.transaction():
                state=self._read()
                if type(expected_generation) is not int or state['generation']!=expected_generation:
                    raise CatalogConfigError('نسخه کاتالوگ تغییر کرده است؛ درخواست تازه لازم است.')
                if len(state['drafts'])>=20:raise CatalogConfigError('سقف پیش‌نویس محلی پر شده است.')
                previous=next((d['document'] for d in reversed(list(state['drafts'].values()))
                    if d.get('kind')=='application_metadata' and d['entity']==key),None)
            try:
                document=refresh_document(previous,reader.extract(key))
            except (MetadataReadBlocked,PermissionError):
                results.append(dict(entity=key,status='blocked'));continue
            with self.transaction():
                state=self._read()
                if state['generation']!=expected_generation:raise CatalogConfigError('نسخه کاتالوگ حین استخراج تغییر کرد؛ منتشر نشد.')
                if len(state['drafts'])>=20:raise CatalogConfigError('سقف پیش‌نویس محلی پر شده است.')
                ident=secrets.token_hex(16)
                state['drafts'][ident]=dict(id=ident,kind='application_metadata',entity=key,revision=0,
                    document=document,reviewed=False,status='metadata_only',created_at=now(),created_by=actor)
                state['generation']+=1;expected_generation=state['generation'];self._write(state)
            results.append(dict(entity=key,status='metadata_only',draft_id=ident))
        return dict(results=results,generation=self.current()['generation'])

    def review_application_semantics(self,ident,definitions,actor,revision):
        allowed={'sale_basis','confirmed_sale','status_definitions','receipt_definition',
            'paid_definition','report_date','currency_basis','monetary_fields'}
        if (not isinstance(definitions,dict) or set(definitions)-allowed or
                any(not isinstance(v,dict) or set(v)!={'definition','source'} or
                    any(not isinstance(t,str) or not t.strip() or len(t)>2000 for t in v.values()) for v in definitions.values())):
            raise CatalogConfigError('تعریف سازمانی باید متن محدود و منشأ صریح داشته باشد.')
        with self.transaction():
            state=self._read();draft=state['drafts'].get(ident)
            if not draft or draft.get('kind')!='application_metadata' or type(revision) is not int or draft['revision']!=revision:
                raise CatalogConfigError('پیش‌نویس metadata تغییر کرده یا موجود نیست.')
            draft['document']['organizational_semantics'].update(copy.deepcopy(definitions))
            draft.update(revision=revision+1,reviewed=False,semantics_reviewed_by=actor,semantics_reviewed_at=now())
            state['generation']+=1;self._write(state)
            return copy.deepcopy(draft)

def check_execution(snapshot,sql):
    policy=getattr(snapshot,'execution_policy',None)
    if policy is not None:policy.assert_execution(snapshot,sql)

def execute_authorized(executor,snapshot,sql,params=None,*,on_admit=None):
    from contextlib import nullcontext
    policy=getattr(snapshot,'execution_policy',None)
    with policy.admission(snapshot,sql) if policy is not None else nullcontext():
        if on_admit is not None:on_admit()
        return executor.execute(sql,params) if params is not None else executor.execute(sql)
