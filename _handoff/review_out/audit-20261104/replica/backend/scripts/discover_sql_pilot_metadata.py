"""Owner-approved sales/email discovery. Reads metadata, never CRM records.

New entities remain outside the executable tables allowlist. Email variants
belong to one logical entity; no Base/Filtered access path is selected here.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT/'backend'), str(ROOT/'backend/.venv/Lib/site-packages')]
from refresh_sql_agent_catalog import connection_settings, save_catalog, verified_catalog

ENTITIES = {
    'account':'مشتری سازمانی', 'contact':'شخص', 'lead':'سرنخ', 'opportunity':'فرصت فروش',
    'opportunityproduct':'قلم فرصت', 'quote':'پیش‌فاکتور', 'quotedetail':'قلم پیش‌فاکتور',
    'salesorder':'سفارش فروش', 'salesorderdetail':'قلم سفارش', 'invoice':'فاکتور',
    'invoicedetail':'قلم فاکتور', 'product':'محصول', 'uom':'واحد', 'uomschedule':'گروه واحد',
    'pricelevel':'لیست قیمت', 'productpricelevel':'قلم لیست قیمت', 'transactioncurrency':'ارز',
    'email':'ایمیل', 'activityparty':'طرف فعالیت', 'incident':'تیکت',
    'annotation':'یادداشت', 'activitypointer':'فعالیت',
}


def observed_options(options, entity, attribute):
    """Only consistent observed labels, never infer business classes or layers."""
    matching = [r for r in options if r['entity']==entity and r['attribute']==attribute.lower()]
    if not matching or any(r['ComponentState'] != 0 for r in matching):
        return None
    for language in (1065,1033):
        selected=[r for r in matching if r['LanguageId']==language and r['Label']]
        values={}
        for row in selected:
            value=(row['Label'],row['State_Status_Value'])
            if row['Value'] in values and values[row['Value']]!=value:
                return None
            values[row['Value']]=value
        if values:
            return {'status':'observed_metadata_unambiguous','source':'MetadataSchema.Attribute/AttributePicklistValue/LocalizedLabel',
                    'language_id':language,'values':[{'value':k,'label':v[0],'state_value':v[1]} for k,v in sorted(values.items())]}
    return None


def run():
    logging.disable(logging.CRITICAL)
    import pyodbc
    from app.sql.client import SqlClient, _build_connection_string
    path = ROOT/'backend/app/schema_catalog.json'
    original = path.read_bytes()
    base = json.loads(original)
    conn = cursor = None
    cleanup_failed = False
    try:
        parts = SqlClient(connection_settings())._build_conn_kwargs()
        conn = pyodbc.connect(_build_connection_string(parts), timeout=10, readonly=True)
        conn.timeout = 30
        if conn.timeout != 30:
            raise ValueError('query_timeout_unconfirmed')
        cursor = conn.cursor()
        def rows(sql, params=(), cap=10000):
            cursor.execute(sql, params)
            names = [c[0] for c in cursor.description]
            result = [dict(zip(names, tuple(r))) for r in cursor.fetchmany(cap+1)]
            if len(result) > cap:
                if 'AttributePicklistValue' in sql: stage='options'
                elif 'RelationshipExtraCondition' in sql: stage='conditions'
                elif 'MetadataSchema.Relationship r' in sql: stage='relationships'
                elif 'MetadataSchema.Attribute a' in sql: stage='attributes'
                else: stage='objects'
                raise ValueError('metadata_cap_exceeded_'+stage)
            return result
        if rows('SELECT DB_NAME() AS db')[0]['db'] != 'LunaGroup_MSCRM':
            raise ValueError('database_mismatch')
        marks = ','.join('?' for _ in ENTITIES)
        entities = rows('SELECT e.EntityId,e.LogicalName,e.Name,e.PhysicalName,e.BaseTableName,'
            'e.ExtensionTableName,e.ReportViewName,e.ObjectTypeCode,e.OwnershipTypeMask,e.ComponentState '
            f'FROM MetadataSchema.Entity e WHERE e.LogicalName IN ({marks})', tuple(ENTITIES), 500)
        object_names = set(s['physical_name'] for s in base['tables'].values())
        for e in entities:
            object_names.update(str(e[k]) for k in ('Name','PhysicalName','BaseTableName','ExtensionTableName','ReportViewName') if e[k])
            object_names.add('Filtered'+e['LogicalName'])  # candidate only; sys.objects proves existence
        names = tuple(sorted(object_names))
        objmarks = ','.join('?' for _ in names)
        columns = []
        expected = None
        for page in range(10):
            batch = rows('SELECT s.name AS schema_name,o.name AS object_name,o.type_desc AS object_kind,'
                'c.column_id,c.name AS column_name,t.name AS data_type,c.max_length,c.precision,c.scale,'
                'c.is_nullable,COUNT_BIG(*) OVER() AS total_columns FROM sys.objects o '
                'JOIN sys.schemas s ON s.schema_id=o.schema_id JOIN sys.columns c ON c.object_id=o.object_id '
                'JOIN sys.types t ON t.user_type_id=c.user_type_id '
                f"WHERE o.type IN ('U','V') AND o.name IN ({objmarks}) "
                'ORDER BY s.name,o.name,c.column_id OFFSET ? ROWS FETCH NEXT 1000 ROWS ONLY', (*names,page*1000),1000)
            totals = {r['total_columns'] for r in batch}
            if batch and (len(totals)!=1 or (expected is not None and totals != {expected})):
                raise ValueError('metadata_changed')
            if batch and expected is None:
                expected = batch[0]['total_columns']
            columns.extend(batch)
            if len(batch)<1000:
                break
        if len(columns)!=expected or len({(r['schema_name'],r['object_name'],r['column_id']) for r in columns})!=expected:
            raise ValueError('metadata_incomplete')
        # Exact, observed metadata fields only. No Email.Subject/Description or operational rows.
        needed_attributes = {c.lower() for s in base['tables'].values() for c in s['columns']}
        needed_attributes.update(('statuscode','statecode','prioritycode','directioncode','createdon',
            'modifiedon','scheduledstart','scheduledend','actualend','senton','regardingobjectid',
            'partyid','participationtypemask','qualifyingopportunityid','firstresponsesent'))
        attr_names = tuple(sorted(needed_attributes))
        attrmarks = ','.join('?' for _ in attr_names)
        attributes = rows('SELECT DISTINCT e.LogicalName AS entity,a.LogicalName,a.PhysicalName,a.TableColumnName,'
            'a.IsPKAttribute,a.IsSecured,a.IsDataSourceSecret,a.IsEncrypted,a.ValidForReadAPI,'
            'a.Behavior,a.AttributeLogicalTypeId,a.OptionSetId,a.ComponentState '
            'FROM MetadataSchema.Attribute a JOIN MetadataSchema.Entity e ON e.EntityId=a.EntityId '
            f'WHERE e.LogicalName IN ({marks}) AND a.LogicalName IN ({attrmarks})',(*ENTITIES,*attr_names),10000)
        options = rows('SELECT DISTINCT e.LogicalName AS entity,a.LogicalName AS attribute,p.Value,'
            'p.State_Status_Value,p.InvariantName,l.LanguageId,l.Label,p.ComponentState '
            'FROM MetadataSchema.Attribute a JOIN MetadataSchema.Entity e ON e.EntityId=a.EntityId '
            'JOIN MetadataSchema.AttributePicklistValue p ON p.OptionSetId=a.OptionSetId '
            'LEFT JOIN MetadataSchema.LocalizedLabel l ON l.ObjectId=p.AttributePicklistValueId '
            f"WHERE e.LogicalName IN ({marks}) AND a.LogicalName IN ('statecode','statuscode','prioritycode','directioncode') "
            "AND (l.LanguageId IN (1033,1065) OR l.LanguageId IS NULL)",
            tuple(ENTITIES),5000)
        relationships = rows('SELECT DISTINCT e.LogicalName AS source,a.LogicalName AS source_column,'
            't.LogicalName AS target,b.LogicalName AS target_column,r.Name,r.RelationshipId,'
            'r.IsLogical,r.ComponentState FROM MetadataSchema.Relationship r '
            'JOIN MetadataSchema.Entity e ON e.EntityId=r.ReferencingEntityId '
            'JOIN MetadataSchema.Attribute a ON a.AttributeId=r.ReferencingAttributeId '
            'JOIN MetadataSchema.Entity t ON t.EntityId=r.ReferencedEntityId '
            'JOIN MetadataSchema.Attribute b ON b.AttributeId=r.ReferencedAttributeId '
            f'WHERE e.LogicalName IN ({marks})',tuple(ENTITIES),5000)
        conditions = rows('SELECT DISTINCT r.Name,e.LogicalName AS source,a.LogicalName AS attribute,'
            'c.ConditionOp,c.Value,c.ComponentState FROM MetadataSchema.RelationshipExtraCondition c '
            'JOIN MetadataSchema.Relationship r ON r.RelationshipId=c.RelationshipId '
            'JOIN MetadataSchema.Entity e ON e.EntityId=r.ReferencingEntityId '
            'JOIN MetadataSchema.Attribute a ON a.AttributeId=c.AttributeId '
            f'WHERE e.LogicalName IN ({marks})',tuple(ENTITIES),5000)
        # Constraint metadata is separate from CRM relationship semantics.
        pk = rows('SELECT s.name AS schema_name,o.name AS object_name,c.name AS column_name,ic.key_ordinal '
            'FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id '
            'JOIN sys.indexes i ON i.object_id=o.object_id AND i.is_primary_key=1 '
            'JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id '
            'JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id '
            f'WHERE o.name IN ({objmarks}) ORDER BY s.name,o.name,ic.key_ordinal',names,1000)
    finally:
        for resource in (cursor,conn):
            if resource is not None:
                try: resource.close()
                except Exception: cleanup_failed=True
    if cleanup_failed:
        raise ValueError('cleanup_failed')
    checked = datetime.now(timezone.utc).isoformat()
    inventory = {}
    for logical,description in ENTITIES.items():
        found = [e for e in entities if e['LogicalName']==logical]
        if not found:
            inventory[logical]={'status':'unconfirmed_not_observed','enabled':False}
            continue
        candidates = {str(e[k]).casefold() for e in found for k in ('Name','PhysicalName','BaseTableName','ExtensionTableName','ReportViewName') if e[k]}
        candidates.add(('Filtered'+logical).casefold())
        variants = {}
        for col in columns:
            if col['object_name'].casefold() not in candidates: continue
            key = col['schema_name']+'.'+col['object_name']
            variant = variants.setdefault(key,{'schema':col['schema_name'],'physical_name':col['object_name'],
                'sql_object_kind':col['object_kind'],'columns':[],'primary_key':[],
                'storage_roles':sorted({role for e in found for role in ('BaseTableName','ExtensionTableName','ReportViewName','PhysicalName')
                    if e[role] and str(e[role]).casefold()==col['object_name'].casefold()})})
            variant['columns'].append({k:v for k,v in col.items() if k not in ('total_columns','schema_name','object_name','object_kind')})
            variant['primary_key']=[r['column_name'] for r in pk if r['schema_name']+'.'+r['object_name']==key]
        inventory[logical]={'description_fa':description,'description_source':'owner_requested_domain',
            'enabled':False,'approved_columns':[],'selected_access_path':None,
            'record_permissions':'unconfirmed','checked_at':checked,'entity_metadata':found,
            'variants':variants,'attributes':[r for r in attributes if r['entity']==logical],
            'options':[r for r in options if r['entity']==logical],
            'relationships':[r for r in relationships if r['source']==logical],
            'relationship_conditions':[r for r in conditions if r['source']==logical],
            'reply_semantics':'unconfirmed' if logical in ('email','incident','annotation','activitypointer') else None}
    # The owner explicitly requested these two existing ticket fields. Add only
    # after physical presence and non-secret/non-secured attribute checks.
    ticket = base['tables']['incident']
    added = []
    for requested in ('StatusCode','PriorityCode'):
        physical = [r for r in columns if r['object_name']==ticket['physical_name'] and r['schema_name']==ticket['schema'] and r['column_name']==requested]
        meta = [a for a in attributes if a['entity']=='incident' and a['LogicalName']==requested.lower()]
        if len(physical)!=1 or not meta or any(a['IsSecured'] or a['IsEncrypted'] or a['IsDataSourceSecret'] or not a['ValidForReadAPI'] for a in meta):
            raise ValueError('requested_ticket_column_not_approved_by_metadata')
        if requested not in ticket['columns']:
            ticket['columns'].append(requested);added.append(requested)
    # Rebuild observed physical metadata for existing allowlist, not new entities.
    refreshed = verified_catalog(base,columns,pk,[],checked)
    for key,spec in refreshed['tables'].items():
        spec['sql_foreign_keys']=base['tables'][key].get('sql_foreign_keys',[])
        spec['option_values']={}
        for col in spec['columns']:
            info=observed_options(options,key,col)
            if info:
                spec['option_values'][col]=info
    refreshed['metadata_only_entities']=inventory
    refreshed['metadata_discovery']={'checked_at':checked,'columns_observed':len(columns),
        'metadata_visibility':'current_sql_account','shared_snapshot':'not_established',
        'record_read_probes':False,'automatic_activation':False,
        'label_languages':[1033,1065],'attribute_metadata_scope':'existing_allowlist_and_named_business_fields',
        'solution_layers':'retained; effective layer not inferred'}
    refreshed['catalog_version']='sha256:'+hashlib.sha256(json.dumps(refreshed['tables'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    # Metadata UUIDs are identifiers, not operational CRM records.
    refreshed=json.loads(json.dumps(refreshed,default=str,ensure_ascii=False))
    save_catalog(path,original,refreshed)
    print(json.dumps({'success':True,'database':'LunaGroup_MSCRM','entities_observed':len(inventory),
        'physical_variants':sum(len(s.get('variants',{})) for s in inventory.values()),
        'metadata_columns':len(columns),'operational_record_queries':0,
        'new_sources_activated':0,'ticket_columns_added':added,
        'missing_entities':[k for k,v in inventory.items() if not v.get('variants')]}))


if __name__=='__main__':
    try: run()
    except Exception as exc:
        # Never emit raw SQL/ODBC text or connection details.
        codes = {'query_timeout_unconfirmed','database_mismatch',
                 'metadata_changed','metadata_incomplete','cleanup_failed',
                 'requested_ticket_column_not_approved_by_metadata',
                 'metadata_source_missing_or_ambiguous','metadata_duplicate_column','catalog_column_not_observed'}
        codes.update('metadata_cap_exceeded_'+s for s in ('options','conditions','relationships','attributes','objects'))
        print(json.dumps({'success':False,'error_type':type(exc).__name__,
                          'reason':str(exc) if str(exc) in codes else 'metadata_discovery_failed'}))
        raise SystemExit(1)
