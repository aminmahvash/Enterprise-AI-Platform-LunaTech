"""Bounded read-only metadata investigation with the existing reader/ledger.

No private rows, raw definitions, identifiers or credentials are persisted.
No SQL permissions, catalog, authorization or runtime files are changed.
"""
import sys,json,logging,hashlib
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent
CANON=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
sys.path.insert(0,str(CANON/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
from app.sql_agent import owner_runtime as runtime,owner_enrollment as enrollment
from app.sql_agent.sql_budget import sql_category
cfg=runtime.load_config();enrollment.check_continuous(cfg)
budget=enrollment.registered_budget(cfg);before=budget.inspect()
client=runtime.OwnerReadOnlyClient(get_settings(),None,budget=budget)
path=OUT/'blocker-metadata-20261104.json'
assert not path.exists(),'PRESERVE_EXISTING_EVIDENCE'
report=dict(utc=datetime.now(timezone.utc).isoformat(),database='LunaGroup_MSCRM',reader='lunatech_local_reader',plan=dict(max_metadata_queries=6,preflight=16,max_native_delta=22,timeout_seconds=15),metadata=[],database_mutations=0,provider_requests=0)
def query(label,sql,params):
 enrollment.check_continuous(cfg)
 assert len(report['metadata'])<6 and budget.inspect()['automatic']-before['automatic']<22
 with sql_category('metadata'):result=client.exec_readonly(sql,params=params,max_rows=20,timeout=15)
 rows=result['rows'];report['metadata'].append(dict(label=label,rows=rows))
 return rows
try:
 # Definition remains RAM-only. A missing definition is not raw-view proof.
 rows=query('incident_definition_visibility','SELECT TOP 1 OBJECT_DEFINITION(OBJECT_ID(?)) AS definition,HAS_PERMS_BY_NAME(?, ?, ?) AS can_view_definition,HAS_PERMS_BY_NAME(?, ?, ?) AS can_read_base',['dbo.Incident','dbo.Incident','OBJECT','VIEW DEFINITION','dbo.IncidentBase','OBJECT','SELECT'])
 for row in rows:
  definition=row.pop('definition',None)
  row['definition_available']=bool(definition)
  row['definition_sha256']=hashlib.sha256(definition.encode()).hexdigest() if definition else None
 rows=query('incident_createdon_dependencies','SELECT TOP 12 TABLE_SCHEMA,TABLE_NAME,COLUMN_NAME FROM INFORMATION_SCHEMA.VIEW_COLUMN_USAGE WHERE VIEW_SCHEMA=? AND VIEW_NAME=? AND COLUMN_NAME=? ORDER BY TABLE_SCHEMA,TABLE_NAME',['dbo','Incident','CreatedOn'])
 query('lead_owner_columns','SELECT TOP 12 o.name AS object_name,c.name AS column_name,t.name AS data_type,c.is_computed,HAS_PERMS_BY_NAME(?, ?, ?,c.name,?) AS can_select_column FROM sys.columns AS c INNER JOIN sys.objects AS o ON c.object_id=o.object_id INNER JOIN sys.types AS t ON c.user_type_id=t.user_type_id WHERE c.object_id=OBJECT_ID(?) AND c.name IN (?,?,?,?,?) ORDER BY c.column_id',['dbo.LeadBase','OBJECT','SELECT','COLUMN','dbo.LeadBase','OwnerId','OwnerIdName','OwnerIdType','OwningUser','OwningTeam'])
 query('lead_owner_foreign_keys','SELECT TOP 12 fk.name AS relationship_name,pc.name AS source_column,rs.name AS target_object,rc.name AS target_column,fk.is_disabled,fk.is_not_trusted FROM sys.foreign_key_columns AS fkc INNER JOIN sys.foreign_keys AS fk ON fkc.constraint_object_id=fk.object_id INNER JOIN sys.columns AS pc ON fkc.parent_object_id=pc.object_id AND fkc.parent_column_id=pc.column_id INNER JOIN sys.objects AS rs ON fkc.referenced_object_id=rs.object_id INNER JOIN sys.columns AS rc ON fkc.referenced_object_id=rc.object_id AND fkc.referenced_column_id=rc.column_id WHERE pc.object_id=OBJECT_ID(?) AND pc.name IN (?,?,?) ORDER BY fk.name',['dbo.LeadBase','OwnerId','OwningUser','OwningTeam'])
 query('attribute_datetime_metadata_surface','SELECT TOP 16 s.name AS schema_name,o.name AS object_name,c.name AS column_name,t.name AS data_type FROM sys.columns AS c INNER JOIN sys.objects AS o ON c.object_id=o.object_id INNER JOIN sys.schemas AS s ON o.schema_id=s.schema_id INNER JOIN sys.types AS t ON c.user_type_id=t.user_type_id WHERE s.name=? AND o.name=? AND (LOWER(c.name) LIKE ? OR LOWER(c.name) LIKE ?) ORDER BY c.column_id',['MetadataSchema','Attribute','%time%','%behavior%'])
 query('owner_source_metadata_only','SELECT TOP 16 s.name AS schema_name,o.name AS object_name,c.name AS column_name,t.name AS data_type,HAS_PERMS_BY_NAME(s.name+?+o.name,?,?,c.name,?) AS can_select_column FROM sys.columns AS c INNER JOIN sys.objects AS o ON c.object_id=o.object_id INNER JOIN sys.schemas AS s ON o.schema_id=s.schema_id INNER JOIN sys.types AS t ON c.user_type_id=t.user_type_id WHERE s.name=? AND o.name IN (?,?) AND c.name IN (?,?,?,?) ORDER BY o.name,c.column_id',['.','OBJECT','SELECT','COLUMN','dbo','OwnerBase','SystemUser','OwnerId','OwnerType','SystemUserId','FullName'])
 report['result']='READ_ONLY_METADATA_COMPLETE'
except Exception as exc:
 report.update(result='STOPPED',error_type=type(exc).__name__,code=getattr(exc,'code',None))
finally:
 client.close();after=budget.inspect()
 report.update(sql_start=before['automatic'],sql_end=after['automatic'],native_delta=after['automatic']-before['automatic'],categories_delta={k:after['attempts'][k]-before['attempts'][k] for k in before['attempts']},failed_native_subset=len(after['failed_ids'])-len(before['failed_ids']))
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 print(json.dumps(report,ensure_ascii=True,default=str))
