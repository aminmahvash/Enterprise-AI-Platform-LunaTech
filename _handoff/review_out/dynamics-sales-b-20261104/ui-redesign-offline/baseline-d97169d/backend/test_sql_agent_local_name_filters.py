"""Existing self-name semantics use bound local SQL, never provider literals."""
import json,sqlite3,unittest
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import test_sql_agent_local_public_prompt as old
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult


class LocalNames(old.support.OfflineFixture,unittest.TestCase):
    def setUp(self):
        super().setUp();snapshot=catalog.get_active_sources()
        grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
            datetime.now(timezone.utc)+timedelta(minutes=15))
        self.principal=SimpleNamespace(user_id='fixture',organization_id='fixture',sql_grant=grant,
            auth_source='local_owner_session',catalog_questions=True,week_start=5,pair_key=lambda:'fixture:fixture')
        self.app.dependency_overrides[old.get_authorized_principal]=lambda:self.principal
        self.name="شرکت نمونه O'Brien%_[x]"
        self.calls=[];self.executor.execute.side_effect=self.database

    def database(self,sql,params=None):
        import sqlglot
        self.calls.append((sql,list(params or [])))
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            for key,idcol,namecol in (('account','AccountId','Name'),('contact','ContactId','FullName')):
                spec=catalog.get_active_sources().sources[key];cols=spec['columns']
                db.execute('CREATE TABLE dbo.'+spec['physical_name']+' ('+','.join('['+c+']' for c in cols)+')')
                db.executemany('INSERT INTO dbo.'+spec['physical_name']+' ('+idcol+','+namecol+',StateCode) VALUES (?,?,?)',
                    [('id-1',self.name,0),('id-2',self.name,1),('id-3','نمونه دیگر',0)])
            cur=db.execute(sqlglot.parse_one(sql,read='tsql').sql(dialect='sqlite'),params or [])
            columns=[c[0] for c in cur.description]
            return ExecutionResult(True,columns,[dict(zip(columns,row)) for row in cur.fetchall()],False,'',1)

    def test_exact_unicode_quotes_and_wildcards_are_bound_without_model(self):
        for name in (self.name,'نمونه كيان','نمونه\u200cیاس'):
            self.name=name
            for stream in (False,True):
                self.calls.clear();self.provider.generate.reset_mock()
                result,answer,events=self.visible('فهرست مشتریان فعال با نام «'+name+'»',stream)
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertEqual(len(result['table']['rows']),1)
                self.assertEqual(result['table']['rows'][0]['Name'],name)
                self.assertEqual(len(self.calls),1)
                self.assertIn(name,self.calls[0][1]);self.assertNotIn(name,self.calls[0][0])
                self.provider.generate.assert_not_called()
                self.assertEqual(len(self.service._sessions.get(result['session_id'])),2)

    def test_contact_self_name_is_local_not_a_provider_disclosure(self):
        self.name='مخاطب نمونه'
        for stream in (False,True):
            result,answer,events=self.visible('فهرست اشخاص فعال با نام «مخاطب نمونه»',stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(result['table']['rows'][0]['FullName'],self.name)
            self.provider.generate.assert_not_called()

    def test_wrong_driver_projection_is_failure_not_empty_or_success(self):
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['n'],[{'n':7}],False,'',1)
        for stream in (False,True):
            result,answer,events=self.visible('فهرست مشتریان با نام «شرکت نمونه»',stream)
            self.assertEqual(result['meta']['status'],'execution_failed',result)
            self.assertIsNone(result['table'])
            self.provider.generate.assert_not_called()

    def test_self_name_prefix_count_and_list_keep_state_and_output_type(self):
        for count in (False,True):
            for stream in (False,True):
                self.calls.clear();self.provider.generate.reset_mock()
                q=('تعداد' if count else 'فهرست')+' مشتریان فعال که نامشان با ن شروع می شود'
                result,answer,events=self.visible(q,stream)
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertEqual(result['meta']['answer_type'],'count' if count else 'list')
                if count:self.assertEqual(result['table']['rows'],[{'total_count':1}])
                else:self.assertEqual(result['table']['rows'][0]['Name'],'نمونه دیگر')
                self.assertIn('ن%',self.calls[0][1]);self.assertIn(0,self.calls[0][1])
                self.provider.generate.assert_not_called()


if __name__=='__main__':unittest.main()
