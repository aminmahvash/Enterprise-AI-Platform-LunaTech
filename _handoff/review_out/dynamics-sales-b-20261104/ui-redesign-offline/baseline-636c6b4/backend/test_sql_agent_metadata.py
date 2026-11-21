"""Pure metadata merge contracts; no settings, driver, connection or CRM rows."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('metadata_refresh', ROOT/'scripts/refresh_sql_agent_catalog.py')
refresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)


class MetadataContract(unittest.TestCase):
    def test_option_labels_must_be_observed_unambiguous_and_current(self):
        sys.path.insert(0,str(ROOT/'scripts'))
        from discover_sql_pilot_metadata import observed_options
        value=dict(entity='lead',attribute='statecode',ComponentState=0,LanguageId=1033,
                   Label='Open',Value=0,State_Status_Value=1)
        actual=observed_options([value],'lead','StateCode')
        self.assertEqual(actual['values'][0]['label'],'Open')
        self.assertIsNone(observed_options([value,dict(value,Label='Different')],'lead','StateCode'))
        self.assertIsNone(observed_options([dict(value,ComponentState=2)],'lead','StateCode'))
        self.assertIsNone(observed_options([value],'incident','StateCode'))

    def test_structured_log_excludes_user_sql_rows_and_driver_content(self):
        from types import SimpleNamespace
        from app.sql_agent.log import write_run_log
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/'synthetic.jsonl'
            write_run_log({'question':'PRIVATE','final_answer':'PRIVATE','clarify':'PRIVATE',
                'status':'execution_failed','attempts':[{'sql':'PRIVATE','error':'PRIVATE','rows':2,'ok':False}]},
                SimpleNamespace(sql_agent_log_path=str(target)))
            actual=target.read_text(encoding='utf-8')
            self.assertNotIn('PRIVATE',actual)
            self.assertEqual(json.loads(actual)['attempts'][0]['rows'],2)

    def setUp(self):
        self.base = {'database':'LunaGroup_MSCRM','tables':{'account':{
            'physical_name':'Account','columns':['AccountId','Name'],'id_column':'AccountId'}},
            'relationships':[{'name':'unverified','pilot_enabled':False}]}
        self.columns = [dict(schema_name='dbo',object_name='Account',object_kind='VIEW',
            column_name=c,data_type=t,max_length=n,precision=0,scale=0,is_nullable=False)
            for c,t,n in [('AccountId','uniqueidentifier',16),('Name','nvarchar',320),('Secret','nvarchar',100)]]

    def test_metadata_does_not_expand_or_approve(self):
        before = deepcopy(self.base)
        out = refresh.verified_catalog(self.base,self.columns,[],[],'2026-10-17T00:00:00+00:00')
        spec = out['tables']['account']
        self.assertEqual(self.base,before)
        self.assertEqual(spec['columns'],['AccountId','Name'])
        self.assertNotIn('Secret',spec['column_metadata'])
        self.assertEqual(spec['schema'],'dbo')
        self.assertEqual(spec['primary_key']['status'],'unconfirmed')
        self.assertEqual(spec['crm_semantics']['record_permissions'],'unconfirmed')
        self.assertFalse(out['relationships'][0]['pilot_enabled'])
        self.assertTrue(out['catalog_version'].startswith('sha256:'))

    def test_missing_ambiguous_and_duplicate_metadata_fail(self):
        other = dict(self.columns[0],schema_name='other')
        for rows in [[],self.columns[:1],self.columns+[other],self.columns+[self.columns[0]]]:
            with self.subTest(rows=len(rows)),self.assertRaises(ValueError):
                refresh.verified_catalog(self.base,rows,[],[],'fixed')

    def test_primary_key_comes_from_constraint_not_guid(self):
        pk = [dict(schema_name='dbo',object_name='Account',column_name='AccountId',key_ordinal=1)]
        out = refresh.verified_catalog(self.base,self.columns,pk,[],'fixed')
        self.assertEqual(out['tables']['account']['primary_key'],
                         {'status':'verified_sql_constraint','columns':['AccountId']})

    def test_atomic_save_preserves_existing_temporary_and_concurrent_change(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'catalog.json'
            path.write_bytes(b'original')
            temporary = path.with_name(path.name+'.refresh.tmp')
            temporary.write_bytes(b'owned elsewhere')
            with self.assertRaises(FileExistsError):
                refresh.save_catalog(path,b'original',{})
            self.assertEqual(temporary.read_bytes(),b'owned elsewhere')
            self.assertEqual(path.read_bytes(),b'original')
            temporary.unlink()
            with self.assertRaises(ValueError):
                refresh.save_catalog(path,b'different',{})
            refresh.save_catalog(path,b'original',{'verified':True})
            self.assertEqual(json.loads(path.read_text()),{'verified':True})


if __name__ == '__main__':
    unittest.main()
