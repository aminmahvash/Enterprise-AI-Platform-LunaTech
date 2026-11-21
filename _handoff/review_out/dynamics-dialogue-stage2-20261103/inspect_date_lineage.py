"""Bounded trusted SELECT metadata, same reader and mandatory native ledger."""
import sys,json,logging
from pathlib import Path
from datetime import datetime,timezone
CANON=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');sys.path.insert(0,str(CANON/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.sql_budget import sql_category
cfg=r.load_config();e.check_continuous(cfg);budget=e.registered_budget(cfg);before=budget.inspect();client=r.OwnerReadOnlyClient(get_settings(),None,budget=budget)
report=dict(utc=datetime.now(timezone.utc).isoformat(),reader='lunatech_local_reader',database='LunaGroup_MSCRM',sources=[],database_mutations=0)
try:
 for source in ('Incident','OpportunityBase','LeadBase','Account','Contact','AnnotationBase'):
  sql='SELECT TOP 3 name,system_type_name,source_schema,source_table,source_column,is_hidden,is_computed_column,error_type FROM sys.dm_exec_describe_first_result_set(?,NULL,1) WHERE name=? AND is_hidden=0'
  with sql_category('metadata'):result=client.exec_readonly(sql,params=['SELECT CreatedOn FROM dbo.['+source+']','CreatedOn'],max_rows=4,timeout=15)
  item=dict(physical_source='dbo.'+source,rows=result['rows']);report['sources'].append(item)
 report['result']='METADATA_READ_COMPLETE'
except Exception as exc:report.update(result='BLOCKED',error_type=type(exc).__name__,code=getattr(exc,'code',None))
finally:
 client.close();after=budget.inspect();report.update(native_delta=after['automatic']-before['automatic'],categories={k:after['attempts'][k]-before['attempts'][k] for k in after['attempts']},failed_delta=len(after['failed_ids'])-len(before['failed_ids']))
 (Path(__file__).parent/'source-lineage.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8');print(json.dumps(report,default=str))
