"""Acceptance scenario follows the same owner API with synthetic SQL/LLM."""
import hashlib,json,os,pathlib,runpy,unittest
import test_panel_response_repairs as fixture

class Scenario(unittest.TestCase):
    def test_reference_comparisons_and_normal_sse_roles_use_one_bound_client(self):
        out=pathlib.Path(os.environ['TEMP'])
        ns=runpy.run_path(str(pathlib.Path(__file__).with_name('accept_panel.py')),run_name='accept_test')
        ns['exercise'].__globals__['OUT']=out
        stamp=json.loads(pathlib.Path(r'C:\Lunatech\review_out\dynamics-mvp-20261102\panel-final-v3\evidence.json').read_text())
        (out/'source-stamp.json').write_text(json.dumps(dict(source_unchanged=True,source_hashes=stamp['source_hashes'])))
        ns['OLD']['verify_source'].__globals__['SOURCE_STAMP']=out/'source-stamp.json'
        f=fixture.Panel('test_latest_ticket_keeps_creation_order_and_one_row');f.setUp();self.addCleanup(f.doCleanups)
        number=700
        for entity,column in (('account','StateCode'),('opportunity','StatusCode'),('lead','StateCode')):
            for value in f.snapshot.sources[entity]['option_values'][column]['values']:
                number+=1
                f.insert('stringmap',StringMapId=f.id(number),ObjectTypeCode=f.snapshot.entity_codes[entity],
                    AttributeName=column.lower(),AttributeValue=value['value'],Value=value['label'],LangId=1065)
        original=f.execute_sql
        def recorded(sql,params=None):
            ns['PRIVATE'].append((sql,tuple(params or [])))
            result=original(sql,params)
            # SQLite fixture uses TEXT here; SQL Server metadata declares int.
            for row in result.rows:
                if row.get('AttributeValue') is not None:row['AttributeValue']=int(row['AttributeValue'])
            return result
        f.executor.execute.side_effect=recorded
        class Boundary:
            _settings=f.agent._settings
            def inspect(self):return dict(automatic=len(f.calls),owner=0,attempts={'product':len(f.calls)})
            def metrics(self):return self.inspect()
            def exec_readonly(self,sql,params=None,**kw):
                r=recorded(sql,params);return dict(columns=r.columns,rows=r.rows,truncated=r.truncated)
        client=Boundary();client.budget=client
        a=object.__new__(ns['Acceptance']);a.client=client;a.http=f.owner_client;a.profile=f.profile;a.service=f.service
        a.snapshot=f.store.apply(f.snapshot);a.report=dict(cases=[])
        ns['exercise'](a,'نمونگی',fixture.OWNER)
        self.assertEqual(len(f.calls),20)
        self.assertEqual(len(a.report['cases']),12)
        self.assertTrue(all(c['match'] for c in a.report['cases']))
        self.assertEqual(a.report['cases'][0]['status'],'clarify')
        saved=(out/'live-results.json').read_text(encoding='utf-8')
        self.assertNotIn(fixture.OWNER,saved)
        self.assertNotIn(f.id(501),saved)

if __name__=='__main__':unittest.main()
