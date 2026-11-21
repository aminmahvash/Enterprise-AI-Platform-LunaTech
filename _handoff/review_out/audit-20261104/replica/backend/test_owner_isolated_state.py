"""Path and cumulative-budget invariants across relaunches; no SQL/provider."""
import unittest,tempfile,json,os
from pathlib import Path
from unittest.mock import patch
from app.sql_agent.owner_runtime import config_path
from app.sql_agent.catalog import installation_path
from app.sql_agent.acceptance_budget import reserve,activate_runtime
from app.sql_agent import acceptance_budget

class Isolation(unittest.TestCase):
 def test_document_table_select_still_checks_identity_and_rejects_write(self):
  from unittest.mock import MagicMock
  from types import SimpleNamespace
  from app.sql.client import verify_execution_connection
  document={'tables':{'invoice':dict(schema='dbo',physical_name='InvoiceBase',columns=['InvoiceId','TotalAmount'])},'owner_decisions':{'sales_read_v1':True}}
  for permissions,denied in [([('SELECT','')],False),([('SELECT',''),('UPDATE','')],True)]:
   connection=MagicMock();cursor=connection.cursor.return_value
   cursor.fetchone.side_effect=[('LunaGroup_MSCRM','lunatech_local_reader',0),(0,)]
   cursor.fetchall.side_effect=[[('CONNECT SQL',)],[('CONNECT',)],permissions]
   with patch('app.sql_agent.catalog.load_catalog',return_value=document):
    if denied:
     with self.assertRaises(PermissionError):verify_execution_connection(connection,SimpleNamespace(sql_agent_timeout=15))
    else:verify_execution_connection(connection,SimpleNamespace(sql_agent_timeout=15))
 def test_default_path_stays_unchanged_and_isolated_catalog_uses_selected_path(self):
  with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'LOCALAPPDATA':folder},clear=False):
   with patch.dict(os.environ,{'LUNATECH_OWNER_STATE_DIR':str(Path(folder)/'experiment')}):
    self.assertEqual(config_path(),Path(folder)/'experiment/owner.bin')
    self.assertEqual(installation_path(Path('schema_catalog.json')),Path(folder)/'experiment/schema_catalog.json')
   self.assertEqual(config_path(),Path(folder)/'LunaTech/sql-agent-owner-pilot/owner.bin')
 def test_cumulative_pointer_survives_missing_env_and_rejects_alternative_budget(self):
  with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'LOCALAPPDATA':folder},clear=False),patch.object(acceptance_budget,'_active_path',None):
   f=Path(folder);(f/'LunaTech').mkdir();p=f/'budget.json'
   p.write_text(json.dumps(dict(limits=dict(native_sql=360,provider=160,live_cycles=2),native_sql=8,provider=0,entries=[])))
   (f/'LunaTech/sql-agent-acceptance-active.json').write_text(json.dumps({'budget_path':str(p),'status':'active','allowed_ports':[18004],'allowed_roots':[str(Path.cwd())]}))
   before=p.read_bytes();reserve('native_sql','offline-mock');reserve('provider','offline-mock');self.assertEqual(p.read_bytes(),before)
   activate_runtime(18004,Path.cwd())
   reserve('native_sql','preflight');reserve('provider','relaunch')
   state=json.loads(p.read_text());self.assertEqual((state['native_sql'],state['provider']),(9,1))
   with patch.dict(os.environ,{'LUNATECH_ACCEPTANCE_BUDGET':str(f/'different.json')}):
    with self.assertRaises(PermissionError):reserve('native_sql','bypass')
   state['provider']=160;p.write_text(json.dumps(state))
   with self.assertRaises(PermissionError):reserve('provider','exhausted')

if __name__=='__main__':unittest.main()
