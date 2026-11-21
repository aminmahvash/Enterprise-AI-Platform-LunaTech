from test_stage2_owner_tools import OwnerTools
from unittest.mock import patch
import app.sql_agent.incident_natural as natural
x=OwnerTools('test_note_uses_the_current_sales_entity_type');x.setUp()
orig=natural.result_reference
def observe(result,snapshot,turn):
 print('REFERENCE_INPUT',result.meta.get('entity'),snapshot.sources[result.meta.get('entity','incident')].get('id_column'),result.table)
 print('REFERENCE_RESULT',orig(result,snapshot,turn))
 return orig(result,snapshot,turn)
try:
 with patch.object(natural,'result_reference',observe):x.request('فرصتها را لیست کن')
finally:x.doCleanups()
