import sys,pathlib,json,logging
logging.disable(logging.CRITICAL)
sys.path.insert(0,'C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Lib/site-packages')
from dotenv import dotenv_values
import pyodbc
from budget_guard import reserve
c=None;r={}
try:
 dsn=dotenv_values('C:/Lunatech/Enterprise-AI-Platform-LunaTech/.env').get('SQL_AGENT_READONLY_DSN')
 if not dsn:raise PermissionError('READER_DSN_MISSING')
 c=pyodbc.connect(dsn,readonly=True,autocommit=False,timeout=15);c.timeout=15;cur=c.cursor()
 reserve('native_sql','typecode_identity');cur.execute("SELECT ORIGINAL_LOGIN(),SUSER_SNAME(),USER_NAME(),DB_NAME()")
 row=cur.fetchone()
 if any(str(row[i]).casefold()!='lunatech_local_reader' for i in range(3)) or row[3]!='LunaGroup_MSCRM':raise PermissionError('READER_IDENTITY_MISMATCH')
 reserve('native_sql','typecode_metadata');cur.execute("SELECT DISTINCT LogicalName,ObjectTypeCode FROM MetadataSchema.Entity WHERE LogicalName IN ('systemuser','account','contact')")
 r={'status':'PASS','codes':{row[0]:row[1] for row in cur.fetchall()}}
except Exception as e:r={'status':'BLOCKED','error_type':type(e).__name__}
finally:
 if c:c.rollback();c.close()
 pathlib.Path(__file__).with_name('typecodes.json').write_text(json.dumps(r,indent=2),encoding='utf-8');print(json.dumps(r))
