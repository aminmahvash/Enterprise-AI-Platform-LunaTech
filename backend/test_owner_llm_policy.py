"""Explicit Gemini/record-policy migration, synthetic settings and native driver."""
import unittest,json,os
from pathlib import Path
from unittest.mock import patch,Mock
from app.core.config import Settings
from app.sql_agent import owner_enrollment as e,owner_runtime as r,catalog
from test_owner_continuous_trace import Setup,ExtendedNative

class Review(unittest.TestCase):
 def test_provider_change_needs_explicit_policy_update_and_never_changes_dsn_or_identity(self):
  settings=Settings(_env_file=None,sql_driver='synthetic',sql_agent_readonly_dsn='SYNTHETIC_READONLY')
  profile=dict(id='synthetic-gemini',provider='gemini',model='gemini-3.5-flash-lite',api_key='SYNTHETIC_SECRET',base_url='https://generativelanguage.googleapis.com')
  previous=dict(owner_sid='sid',profile_owner='user:org',dsn_hash=r.fingerprint(settings.sql_agent_readonly_dsn),profile_hash='old',profile_id='old',cloud_policy='existing_minimal_payload_no_crm')
  store=Mock();store.apply.side_effect=lambda s:s
  with patch.object(r,'config_path',return_value=Path(os.environ['TEMP'])/'owner.synthetic.json'),patch.object(r,'load_config',return_value=previous),patch.object(r,'owner_sid',return_value='sid'),patch.object(r,'existing_profile',return_value=('user:org',profile)),patch.object(e,'private_acl'),patch.object(e,'restricted_snapshot',side_effect=catalog.get_active_sources),patch.object(e,'authorization_fingerprint',return_value='same-sql-scope'),patch.object(r,'scope_fingerprint',return_value='raw'),patch('app.sql_agent.semantic_catalog.SemanticCatalogStore',return_value=store),patch('pyodbc.connect') as native:
   with self.assertRaises(PermissionError):e.review_document(settings)
   doc,pins,_=e.review_document(settings,allow_policy_update=True)
   self.assertEqual(doc['scope_hash'],'same-sql-scope');self.assertEqual(doc['provider'],dict(host='generativelanguage.googleapis.com',model='gemini-3.5-flash-lite',policy='catalog_llm_record_v1'))
   self.assertEqual(pins['dsn_hash'],previous['dsn_hash'])
   previous['dsn_hash']='different'
   with self.assertRaises(PermissionError):e.review_document(settings,allow_policy_update=True)
   native.assert_not_called()

class Migration(Setup):
 def test_official_migration_archives_preserves_sql_scope_and_is_idempotent(self):
  self.document['provider']=dict(host='generativelanguage.googleapis.com',model='gemini-3.5-flash-lite',policy='catalog_llm_record_v1')
  native=ExtendedNative()
  with patch('pyodbc.connect',return_value=native):cfg=e.configure_continuous(allow_policy_update=True)
  self.assertEqual(cfg['cloud_policy'],'catalog_llm_record_v1');self.assertEqual(cfg['scope_hash'],'scope');self.assertEqual(len(native.calls),16);self.assertEqual(len(self.archive),1)
  before=e.registered_budget(cfg).inspect()
  with patch('pyodbc.connect',side_effect=AssertionError('No second setup SQL')):again=e.configure_continuous(allow_policy_update=True)
  self.assertEqual(again,cfg);self.assertEqual(e.registered_budget(again).inspect(),before)

def load_tests(loader,tests,pattern):return unittest.TestSuite([loader.loadTestsFromTestCase(Review),Migration('test_official_migration_archives_preserves_sql_scope_and_is_idempotent')])
if __name__=='__main__':unittest.main()

