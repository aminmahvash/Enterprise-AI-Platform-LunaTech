"""Bounded metadata/existence reads for already approved Dynamics sources."""
from datetime import datetime,timezone
from app.sql_agent.catalog import CatalogConfigError,require_pilot_data_access
from app.sql_agent.semantic_catalog import seed,plain,entity_policy,MetadataReadBlocked
from app.sql_agent.validator import validate_and_bound

class CatalogMetadataReader:
    def __init__(self,snapshot,native,settings):
        self.snapshot,self.native,self.settings=snapshot,native,settings

    def check(self):require_pilot_data_access(self.snapshot)

    def rows(self,sql,params,limit,*,existence=False):
        self.check()
        bounded=validate_and_bound(sql,snapshot=self.snapshot,max_rows=limit,max_length=self.settings.sql_agent_max_sql_length)
        try:
            from app.sql_agent.sql_budget import sql_category
            with sql_category('metadata'):
                result=self.native.exec_readonly(bounded,params=params,max_rows=limit,timeout=self.settings.sql_agent_timeout)
        except Exception:raise MetadataReadBlocked('Metadata read stopped; no retry.') from None
        self.check()
        if result.get('truncated') and not existence:raise CatalogConfigError('metadata ناقص است؛ منتشر نشد.')
        return result['rows']

    def has_data(self,key):
        spec=self.snapshot.sources[key];identifier=spec['id_column']
        if identifier not in spec['columns']:raise CatalogConfigError('شناسه مجاز منبع موجود نیست.')
        sql='SELECT TOP 1 ['+identifier+'] FROM ['+spec['schema']+'].['+spec['physical_name']+']'
        return bool(self.rows(sql,[],1,existence=True)) # TOP1 presence is intentionally bounded.

    def column_metadata(self,key):
        self.check();spec=self.snapshot.sources[key]
        # Metadata path of the existing permission-verified connection. The
        # object AND approved column names are bound; no object enumeration,
        # MetadataSchema grants, source rows or arbitrary client SQL.
        sql=('SELECT c.name,t.name,c.max_length,c.precision,c.scale,c.is_nullable '
            'FROM sys.columns c JOIN sys.types t ON c.user_type_id=t.user_type_id '
            'WHERE c.object_id=OBJECT_ID(?) AND c.name IN ('+','.join('?' for _ in spec['columns'])+') ORDER BY c.column_id')
        connection=cursor=None
        try:
            connection=self.native._connect();connection.timeout=self.settings.sql_agent_timeout
            cursor=connection.cursor()
            from app.sql_agent.sql_budget import sql_category
            with sql_category('metadata'):
                cursor.execute(sql,[spec['schema']+'.'+spec['physical_name'],*spec['columns']])
            data=cursor.fetchmany(len(spec['columns'])+1)
            if len(data)!=len(spec['columns']):raise CatalogConfigError('ستون‌های خواندنی فعلی با کاتالوگ برابر نیستند.')
            return {r[0]:dict(data_type=r[1],max_length=r[2],precision=r[3],scale=r[4],is_nullable=bool(r[5])) for r in data}
        except CatalogConfigError:raise
        except Exception:raise MetadataReadBlocked('Metadata read stopped; no retry.') from None
        finally:
            for resource in (cursor,connection):
                if resource is not None:
                    try:resource.close()
                    except Exception:
                        import logging
                        logging.getLogger(__name__).warning('Catalog metadata resource cleanup failed')
            self.check()

    def extract(self,key):
        if key not in self.snapshot.sources or key=='stringmap':raise CatalogConfigError('موجودیت خارج از کشف مجاز است.')
        spec=self.snapshot.sources[key];metadata=self.column_metadata(key)
        doc=seed(self.snapshot)
        doc.update(entity=key,source=dict(schema=spec['schema'],physical_name=spec['physical_name']),
            columns=list(spec['columns']),column_metadata=metadata,option_values=plain(spec.get('option_values',{})),
            relationships=[r['name'] for r in self.snapshot.relationships if r['from']==key],
            relationship_metadata=[plain(r) for r in self.snapshot.relationships if r['from']==key])
        if key!='incident':
            policy=entity_policy(self.snapshot,key)
            doc.update(policy=policy,list_fields=policy['list_fields'],detail_fields=policy['detail_fields'],enabled=False)
        else:
            mapping=self.snapshot.sources.get('stringmap',{})
            needed={'StringMapId','ObjectTypeCode','AttributeName','AttributeValue','Value','LangId'}
            code=self.snapshot.entity_codes.get(key)
            if type(code) is not int or not needed<=set(mapping.get('columns',())):
                raise CatalogConfigError('منبع موجود برچسب‌ها کامل نیست؛ دسترسی تازه ایجاد نشد.')
            for column in ('StateCode','StatusCode','PriorityCode'):
                if column not in doc['columns']:continue
                language=spec.get('option_values',{}).get('StateCode',{}).get('language_id')
                if type(language) is not int:raise CatalogConfigError('زبان معتبر metadata معلوم نیست.')
                bound=self.settings.sql_agent_max_rows
                sql=('SELECT TOP '+str(bound)+' [AttributeValue] AS [code], [Value] AS [label], '
                    'COUNT_BIG([StringMapId]) OVER () AS [mapping_rows] FROM ['+mapping['schema']+'].['+mapping['physical_name']+'] '
                    'WHERE [ObjectTypeCode] = ? AND [AttributeName] = ? AND [LangId] = ? ORDER BY [AttributeValue], [Value]')
                rows=self.rows(sql,[code,column.lower(),language],bound)
                if not rows or any(r.get('mapping_rows')!=len(rows) for r in rows):
                    raise CatalogConfigError('خواندن کامل و محدود برچسب‌های همین موجودیت احراز نشد.')
                values={}
                for row in rows:
                    value,label=row.get('code'),row.get('label')
                    if type(value) is not int or not isinstance(label,str) or not label.strip():raise CatalogConfigError('برچسب معتبر نیست.')
                    if value in values and values[value]!=label:raise CatalogConfigError('برچسب متعارض است.')
                    values[value]=label
                doc['option_values'][column]=dict(status='observed_metadata_unambiguous',source='approved StringMap, entity/attribute/language bound',
                    language_id=language,values=[dict(value=v,label=label) for v,label in sorted(values.items())])
        doc['provenance']=dict(source='permission_verified sys.columns/sys.types and approved StringMap only',
            checked_at=datetime.now(timezone.utc).isoformat(),primary_key=plain(spec.get('primary_key',{})),timezone='unconfirmed')
        return doc
