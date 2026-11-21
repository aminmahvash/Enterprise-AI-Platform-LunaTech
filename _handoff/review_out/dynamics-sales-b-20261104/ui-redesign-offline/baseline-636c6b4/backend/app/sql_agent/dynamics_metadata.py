"""Official Dynamics Web API metadata adapter for the existing catalog store.

The injected transport uses an already authenticated identity. No credentials,
record endpoints, SQL execution, grant creation or automatic renewal live here.
Application relationships and connector join approval are separate evidence.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import copy
import json
import re
import time
from contextvars import ContextVar
from functools import wraps
from urllib.parse import urljoin, urlsplit, unquote
from app.sql_agent.catalog import CatalogConfigError
from app.sql_agent.semantic_catalog import MetadataReadBlocked, digest, plain

IDENTIFIER=re.compile(r'[a-zA-Z_][a-zA-Z0-9_]{0,127}\Z')
SALES_CORE=('quote','quotedetail','salesorder','salesorderdetail','invoice','invoicedetail')
SALES_DEPENDENCIES=('lead','opportunity','opportunityproduct','account','contact','product',
    'pricelevel','productpricelevel','uom','uomschedule','transactioncurrency','systemuser','team')
_BUDGET=ContextVar('dynamics_metadata_budget',default=None)


def bounded_operation(fn):
    @wraps(fn)
    def run(self,*args,**kwargs):
        token=_BUDGET.set(dict(end=time.monotonic()+30,calls=0))
        try:return fn(self,*args,**kwargs)
        finally:_BUDGET.reset(token)
    return run


class MetadataHttpTransport:
    """Use a pre-authenticated HTTP client; redirects and retry are forbidden."""
    def __init__(self,client):self.client=client

    def __call__(self,url,*,timeout,max_bytes):
        with self.client.stream('GET',url,headers={'Accept':'application/json'},
                timeout=timeout,follow_redirects=False) as response:
            if response.status_code!=200:raise MetadataReadBlocked('Metadata HTTP read rejected.')
            chunks=[];size=0
            for chunk in response.iter_bytes():
                size+=len(chunk)
                if size>max_bytes:raise MetadataReadBlocked('Metadata response exceeds byte bound.')
                chunks.append(chunk)
            return json.loads(b''.join(chunks))


@dataclass(frozen=True)
class MetadataScope:
    tenant: str
    identity: str
    expires_at: datetime
    entities: tuple[str,...]
    allow_inventory: bool = False

    def check(self, entity=None):
        if (not self.tenant or not self.identity or self.expires_at.tzinfo is None or
                datetime.now(timezone.utc)>=self.expires_at or
                entity is not None and entity not in self.entities):
            raise MetadataReadBlocked('Metadata authorization unavailable or expired.')


def labels(value):
    return {str(v['LanguageCode']):v['Label'] for v in (value or {}).get('LocalizedLabels',[])
        if isinstance(v.get('Label'),str) and type(v.get('LanguageCode')) is int}


class DynamicsMetadataReader:
    """Bounded GET-only v8.2/v9.x metadata; works with supported CE On-Prem Web API.

    get_json(url, timeout=..., max_bytes=...) MUST reject redirects and enforce
    the response byte limit before parsing. It must not log response bodies.
    A transport's inability to meet this contract is a deployment blocker.
    """
    def __init__(self, base_url, scope, get_json, *, timeout=15, max_pages=30,
                 max_items=15000, max_bytes=4_000_000, sql_bindings=None,
                 deployment='unconfirmed'):
        url=urlsplit(base_url)
        if (url.scheme!='https' or not url.netloc or url.username or url.password or url.query or url.fragment
                or not re.fullmatch(r'.*/api/data/v(?:8\.2|9\.[012])/?',url.path)):
            raise CatalogConfigError('Official metadata endpoint must be explicitly configured.')
        if not 1<=timeout<=30 or not 1<=max_pages<=50 or not 1<=max_items<=20000 or not 1024<=max_bytes<=8_000_000:
            raise CatalogConfigError('Invalid metadata resource bounds.')
        self.base=base_url.rstrip('/')+'/'
        self.scope,self.get_json=scope,get_json
        self.timeout,self.max_pages,self.max_items,self.max_bytes=timeout,max_pages,max_items,max_bytes
        self.bindings=copy.deepcopy(sql_bindings or {})
        self.deployment=deployment

    def _url(self, relative):
        url=urljoin(self.base,relative);parts=urlsplit(url);base=urlsplit(self.base)
        path=unquote(parts.path)
        if (parts.scheme!=base.scheme or parts.netloc!=base.netloc or parts.fragment or
                not path.startswith(base.path) or '..' in path.split('/')):
            raise MetadataReadBlocked('Metadata pagination endpoint rejected.')
        tail=path[len(base.path):]
        if not (tail=='RetrieveVersion()' or re.fullmatch(
                r"EntityDefinitions(?:\(LogicalName='[a-zA-Z_][a-zA-Z0-9_]{0,127}'\))?(?:/(?:Attributes|ManyToOneRelationships|OneToManyRelationships|ManyToManyRelationships)(?:/Microsoft\.Dynamics\.CRM\.[a-zA-Z]+AttributeMetadata)?)?",tail)):
            raise MetadataReadBlocked('Non-metadata endpoint rejected.')
        return url

    def _read(self,relative,entity=None):
        self.scope.check(entity)
        budget=_BUDGET.get()
        remaining=budget['end']-time.monotonic() if budget else self.timeout
        if remaining<=0 or budget and budget['calls']>=100:raise MetadataReadBlocked('Metadata operation budget exhausted.')
        if budget:budget['calls']+=1
        url=self._url(relative)
        try:data=self.get_json(url,timeout=min(self.timeout,remaining),max_bytes=self.max_bytes)
        except Exception:raise MetadataReadBlocked('Metadata transport stopped; no retry.') from None
        self.scope.check(entity)
        if budget and time.monotonic()>=budget['end']:raise MetadataReadBlocked('Late metadata response discarded.')
        if not isinstance(data,dict):raise CatalogConfigError('Invalid metadata response.')
        return data

    def _collection(self,relative,entity=None):
        result=[];seen=set();collection_path=urlsplit(self._url(relative)).path
        for _ in range(self.max_pages):
            url=self._url(relative)
            if urlsplit(url).path!=collection_path:raise MetadataReadBlocked('Metadata pagination changed collection.')
            if url in seen:raise CatalogConfigError('Metadata pagination cycle.')
            seen.add(url);doc=self._read(url,entity)
            values=doc.get('value')
            if not isinstance(values,list) or any(not isinstance(v,dict) for v in values):
                raise CatalogConfigError('Invalid metadata collection.')
            result.extend(values)
            if len(result)>self.max_items:raise CatalogConfigError('Incomplete metadata exceeds item bound.')
            relative=doc.get('@odata.nextLink')
            if not relative:return result
            if not isinstance(relative,str):raise CatalogConfigError('Invalid metadata next link.')
        raise CatalogConfigError('Incomplete metadata exceeds page bound.')

    @bounded_operation
    def discover(self):
        self.scope.check()
        if not self.scope.allow_inventory:raise MetadataReadBlocked('Metadata inventory is not authorized.')
        items=self._collection('EntityDefinitions?$select=MetadataId,LogicalName,EntitySetName,DisplayName,IsCustomEntity'+
            (',DataProviderId,DataSourceId' if '/v9.' in self.base else ''))
        names=[i.get('LogicalName') for i in items]
        if any(not isinstance(n,str) or not IDENTIFIER.fullmatch(n) for n in names) or len(set(names))!=len(names):
            raise CatalogConfigError('Invalid or duplicate logical entity metadata.')
        return [dict(logical_name=i['LogicalName'],endpoint=i.get('EntitySetName'),labels=labels(i.get('DisplayName')),
            custom=i.get('IsCustomEntity'),virtual=(bool(i.get('DataProviderId')) if 'DataProviderId' in i else 'unconfirmed'),data_authorized=False,
            metadata_selected=i['LogicalName'] in self.scope.entities) for i in items]

    @bounded_operation
    def extract(self,entity):
        if not isinstance(entity,str) or not IDENTIFIER.fullmatch(entity):raise CatalogConfigError('Invalid logical entity.')
        self.scope.check(entity)
        path="EntityDefinitions(LogicalName='"+entity+"')"
        doc=self._read(path+'?$select=MetadataId,LogicalName,SchemaName,EntitySetName,DisplayName,PrimaryIdAttribute,PrimaryNameAttribute,ObjectTypeCode,IsCustomEntity,OwnershipType'+
            (',DataProviderId,DataSourceId' if '/v9.' in self.base else ''),entity)
        if doc.get('LogicalName')!=entity or not doc.get('MetadataId'):raise CatalogConfigError('Entity metadata identity mismatch.')
        attrs=self._collection(path+'/Attributes?$select=MetadataId,LogicalName,SchemaName,AttributeType,DisplayName,IsValidForRead,RequiredLevel,IsSecured,SourceType,AttributeOf',entity)
        names=[a.get('LogicalName') for a in attrs]
        if any(not isinstance(n,str) or not IDENTIFIER.fullmatch(n) for n in names) or len(set(names))!=len(names):
            raise CatalogConfigError('Invalid or duplicate attribute metadata.')
        # Derived properties must be retrieved through their metadata types.
        casts={
            'LookupAttributeMetadata':('Lookup','Customer','Owner'),
            'PicklistAttributeMetadata':('Picklist',),
            'StateAttributeMetadata':('State',),'StatusAttributeMetadata':('Status',),
            'DateTimeAttributeMetadata':('DateTime',),'MoneyAttributeMetadata':('Money',),
        }
        extras={}
        for cast,types in casts.items():
            if not any(a.get('AttributeType') in types for a in attrs):continue
            query=('$select=LogicalName,Targets' if cast=='LookupAttributeMetadata' else
                '$select=LogicalName,DateTimeBehavior,Format' if cast=='DateTimeAttributeMetadata' else
                '$select=LogicalName,Precision,PrecisionSource,IsBaseCurrency' if cast=='MoneyAttributeMetadata' else
                '$select=LogicalName&$expand=OptionSet')
            for item in self._collection(path+'/Attributes/Microsoft.Dynamics.CRM.'+cast+'?'+query,entity):
                if item.get('LogicalName') not in names:raise CatalogConfigError('Derived attribute not present in base metadata.')
                extras[item['LogicalName']]=item
        relations=[]
        for direction in ('ManyToOneRelationships','OneToManyRelationships','ManyToManyRelationships'):
            for relation in self._collection(path+'/'+direction,entity):
                relations.append(self._relation(relation,direction))
        binding=self.bindings.get(entity,{})
        mapped=binding.get('status')=='verified_connector_metadata' and bool(binding.get('evidence'))
        columns={}
        for a in attrs:
            name=a['LogicalName'];extra=extras.get(name,{})
            physical=(binding.get('columns',{}).get(name) or {}) if mapped else {}
            columns[name]=dict(logical_name=name,schema_name=a.get('SchemaName'),labels=labels(a.get('DisplayName')),
                metadata_id=a.get('MetadataId'),type=a.get('AttributeType'),readable=a.get('IsValidForRead'),
                nullable=physical.get('nullable','unconfirmed'),required_level=a.get('RequiredLevel'),
                connector_column=physical.get('name'),sql_type=physical.get('type'),
                targets=extra.get('Targets',[]),options=plain((extra.get('OptionSet') or {}).get('Options',[])),
                date_behavior=extra.get('DateTimeBehavior'),date_format=extra.get('Format'),
                money_precision=extra.get('Precision'),money_precision_source=extra.get('PrecisionSource'),
                is_base_currency=extra.get('IsBaseCurrency','unconfirmed'),
                currency_relationship='unconfirmed',source_type=a.get('SourceType'),attribute_of=a.get('AttributeOf'),
                freshness='recheck_at_execution' if a.get('SourceType') in (1,2) else 'source_read_time',
                field_secured=a.get('IsSecured'),sensitivity='unclassified',
                capabilities=physical.get('capabilities',[]),access='not_granted_by_metadata')
        version=self._read('RetrieveVersion()',entity).get('Version')
        result=dict(schema_version=1,kind='application_metadata',entity=entity,enabled=False,
            endpoint=doc.get('EntitySetName'),schema_name=doc.get('SchemaName'),labels=labels(doc.get('DisplayName')),
            primary_key=doc.get('PrimaryIdAttribute'),display_field=doc.get('PrimaryNameAttribute'),
            object_type_code=doc.get('ObjectTypeCode'),virtual=(bool(doc.get('DataProviderId')) if 'DataProviderId' in doc else 'unconfirmed'),
            connector=plain(binding) if mapped else dict(status='unconfirmed'),columns=columns,
            relationships=relations,organizational_semantics={},data_authorized=False,
            provenance=dict(source='official_dynamics_web_api',metadata_id=doc['MetadataId'],
                server_version=version,deployment=self.deployment,extracted_at=datetime.now(timezone.utc).isoformat()))
        result['metadata_version']=digest({k:v for k,v in result.items() if k!='provenance'})
        return result

    def _relation(self,r,direction):
        if not r.get('MetadataId') or not r.get('SchemaName'):raise CatalogConfigError('Relationship evidence missing.')
        many=direction=='ManyToManyRelationships'
        left=r.get('Entity1LogicalName') if many else r.get('ReferencingEntity')
        right=r.get('Entity2LogicalName') if many else r.get('ReferencedEntity')
        lc=r.get('Entity1IntersectAttribute') if many else r.get('ReferencingAttribute')
        rc=r.get('Entity2IntersectAttribute') if many else r.get('ReferencedAttribute')
        if any(not isinstance(n,str) or not IDENTIFIER.fullmatch(n) for n in (left,right,lc,rc)):
            raise CatalogConfigError('Relationship endpoints incomplete.')
        # No FK, casing or column-name resemblance supplies SQL join approval.
        return dict(name=r['SchemaName'],source=left,target=right,source_column=lc,target_column=rc,
            cardinality='many_to_many' if many else 'many_to_one',
            intersect_entity=r.get('IntersectEntityName') if many else None,
            evidence=dict(source='official_dynamics_relationship_metadata',metadata_id=r['MetadataId']),
            application_status='confirmed',sql_join_status='unconfirmed',
            type_discriminator='unconfirmed',fanout_risk=True,
            counting_rule='distinct_document_or_exists',join_path_status='requires_connector_mapping')


def refresh_document(previous,current):
    """Organizational definitions survive refresh; missing fields become review items."""
    result=copy.deepcopy(current)
    result['organizational_semantics']=copy.deepcopy((previous or {}).get('organizational_semantics',{}))
    before=(previous or {}).get('columns',{});after=current['columns']
    result['changes']=dict(added=sorted(set(after)-set(before)),removed=sorted(set(before)-set(after)),
        changed=sorted(k for k in set(before)&set(after) if before[k]!=after[k]),
        relationships_changed=(previous or {}).get('relationships',[])!=current['relationships'])
    result['enabled']=False
    return result


def payment_candidates(inventory):
    """Discovery hints only; neither an invoice relationship nor payment proof."""
    return [dict(item,verification='candidate_only',invoice_relationship='unconfirmed',
        amount_meaning='unconfirmed',paid_status='unconfirmed') for item in inventory
        if re.search(r'payment|receipt|رسید|پرداخت',item['logical_name']+' '+
            ' '.join(item.get('labels',{}).values()),re.I)]
