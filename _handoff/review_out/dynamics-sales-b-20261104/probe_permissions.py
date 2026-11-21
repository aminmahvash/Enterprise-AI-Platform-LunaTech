"""SELECT metadata/permissions only; use only explicit configured reader DSN."""
import sys,pathlib,json,re,logging
logging.disable(logging.CRITICAL)
CANON=pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech')
sys.path.insert(0,str(CANON/'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
import pyodbc
from budget_guard import reserve
out=pathlib.Path(__file__).parent;result={'status':'NOT_RUN','identity':{},'sources':{},'native_sql':0}
conn=None
try:
 values=dotenv_values(CANON/'.env');dsn=values.get('SQL_AGENT_READONLY_DSN')
 if not dsn:raise PermissionError('READER_DSN_MISSING')
 conn=pyodbc.connect(dsn,readonly=True,autocommit=False,timeout=15);conn.timeout=15
 def query(sql,params=()):
  reserve('native_sql','permission_probe');result['native_sql']+=1
  cur=conn.cursor()
  try:cur.execute(sql,*params);cols=[x[0] for x in cur.description];return [dict(zip(cols,row)) for row in cur.fetchall()]
  finally:cur.close()
 identity=query("SELECT ORIGINAL_LOGIN() AS original_login,SUSER_SNAME() AS login_name,USER_NAME() AS user_name,DB_NAME() AS database_name,IS_SRVROLEMEMBER('sysadmin') AS is_admin")[0]
 if any(str(identity[k]).casefold()!='lunatech_local_reader' for k in ('original_login','login_name','user_name')) or identity['database_name']!='LunaGroup_MSCRM' or identity['is_admin']!=0:raise PermissionError('READER_IDENTITY_MISMATCH')
 result['identity']=identity
 for label,sql in [('server',"SELECT permission_name FROM sys.fn_my_permissions(NULL,'SERVER')"),('database',"SELECT permission_name FROM sys.fn_my_permissions(NULL,'DATABASE')"),('roles','SELECT COUNT(*) AS role_count FROM sys.database_role_members WHERE member_principal_id=USER_ID()')]:result[label]=query(sql)
 names=['QuoteBase','QuoteDetailBase','SalesOrderBase','SalesOrderDetailBase','InvoiceBase','InvoiceDetailBase','ProductBase','TransactionCurrencyBase','LeadBase','OpportunityBase','OpportunityProductBase','UoMBase','AnnotationBase','Annotation','Incident','IncidentBase','Account','AccountBase','Contact','ContactBase','SystemUser','SystemUserBase','Email','EmailBase','ActivityPointer','ActivityPointerBase','ActivityParty','ActivityPartyBase']
 marks=','.join('?' for _ in names)
 rows=query("SELECT o.name AS object_name,o.type_desc,c.name AS column_name,t.name AS data_type,c.is_nullable,HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(o.name),'OBJECT','SELECT',c.name,'COLUMN') AS can_select FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id JOIN sys.columns c ON c.object_id=o.object_id JOIN sys.types t ON t.user_type_id=c.user_type_id WHERE s.name='dbo' AND o.name IN ("+marks+") ORDER BY o.name,c.column_id",names)
 for row in rows:result['sources'].setdefault(row.pop('object_name'),[]).append(row)
 result['relationships']=query("SELECT fk.name AS relationship,OBJECT_NAME(fkc.parent_object_id) AS from_table,COL_NAME(fkc.parent_object_id,fkc.parent_column_id) AS from_column,OBJECT_NAME(fkc.referenced_object_id) AS to_table,COL_NAME(fkc.referenced_object_id,fkc.referenced_column_id) AS to_column FROM sys.foreign_key_columns fkc JOIN sys.foreign_keys fk ON fk.object_id=fkc.constraint_object_id WHERE OBJECT_NAME(fkc.parent_object_id) IN ("+marks+")",names)
 result['metadata_source_columns']=query("SELECT s.name AS schema_name,o.name AS object_name,c.name AS column_name FROM sys.objects o JOIN sys.schemas s ON o.schema_id=s.schema_id JOIN sys.columns c ON o.object_id=c.object_id WHERE s.name='MetadataSchema' AND o.name IN ('Entity','Attribute','Relationship','OptionSet','LocalizedLabel') ORDER BY o.name,c.column_id")
 result['write_surface']=query("SELECT TOP (1) o.name AS object_name,p.permission_name FROM sys.objects o CROSS APPLY sys.fn_my_permissions(QUOTENAME(SCHEMA_NAME(o.schema_id))+'.'+QUOTENAME(o.name),'OBJECT') p WHERE o.is_ms_shipped=0 AND p.permission_name IN ('INSERT','UPDATE','DELETE','ALTER','CONTROL','EXECUTE','TAKE OWNERSHIP','IMPERSONATE')")
 result['status']='PASS' if not result['write_surface'] else 'BLOCKED_WRITE_SURFACE'
except Exception as exc:
 result['status']='BLOCKED';result['error_type']=type(exc).__name__;text=str(exc)
 result['code']=text if re.fullmatch('[A-Z_]{3,80}',text) else 'READER_PROBE_FAILED';result['sqlstate']=next((x for x in getattr(exc,'args',()) if isinstance(x,str) and re.fullmatch('[0-9A-Z]{5}',x)),None)
finally:
 if conn is not None:conn.rollback();conn.close()
 (out/'permission-probe.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 print(json.dumps({'status':result['status'],'native_sql':result['native_sql'],'code':result.get('code'),'sqlstate':result.get('sqlstate'),'visible_sources':list(result['sources']),'select_columns':{k:sum(r['can_select']==1 for r in v) for k,v in result['sources'].items()}},ensure_ascii=False))
