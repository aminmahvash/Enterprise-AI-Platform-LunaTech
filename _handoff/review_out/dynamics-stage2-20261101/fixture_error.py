import test_golden_offline as g
from app.services.incident_sql import IncidentSqlService
from app.sql_agent import catalog
from unittest.mock import patch
from app.core.config import get_settings
with g._offline_stubs():
 s=IncidentSqlService(get_settings())
 try:s.count_by('incident','owner',g.INCIDENTS[0]['owner'])
 except Exception as e:
  print('ERROR_TYPE',type(e).__name__,'CAUSE',type(e.__cause__).__name__,str(e.__cause__))
