"""Natural Incident requests; synthetic data, actual HTTP/service/adapter boundary."""
import unittest
import sqlite3
from unittest.mock import patch
import test_owner_general_chat as base
from app.sql_agent.executor import ExecutionResult

ROW_ID='00000000-0000-0000-0000-000000000701'
MARKERS=('CRM_TITLE_SENTINEL','CRM_DESCRIPTION_SENTINEL','CRM_CUSTOMER_SENTINEL',ROW_ID,'RAW_DB_SENTINEL')


class NaturalIncident(base.GeneralChat):
    def synthetic_sql(self,sql,params=None):
        import sqlglot
        from app.sql_agent import catalog
        spec=catalog.get_active_sources().sources['incident']
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            db.execute('CREATE TABLE dbo.Incident ('+','.join('"'+c+'"' for c in spec['columns'])+')')
            self.data=[]
            for i,(state,priority) in enumerate(((0,2),(0,1),(0,3),(1,1)),1):
                row=dict(IncidentId='00000000-0000-0000-0000-'+str(700+i).zfill(12),
                    Title='CRM_TITLE_SENTINEL_'+str(i),Description='CRM_DESCRIPTION_SENTINEL_'+str(i),
                    TicketNumber='SYNTHETIC-'+str(i),StateCode=state,StatusCode=1,
                    PriorityCode=priority,CreatedOn='2026-01-0'+str(i)+'T01:00:00')
                self.data.append(row)
                db.execute('INSERT INTO dbo.Incident ('+','.join(row)+') VALUES ('+','.join('?' for _ in row)+')',tuple(row.values()))
            if 'stringmap' in sql.lower():return ExecutionResult(True,[],[],False,'',1)
            tree=sqlglot.parse_one(sql,read='tsql')
            cursor=db.execute(tree.sql(dialect='sqlite'),params or [])
            cols=[c[0] for c in cursor.description]
            return ExecutionResult(True,cols,[dict(zip(cols,r)) for r in cursor.fetchall()],False,'',1)

    def ids(self,result):
        rows=result.get('table',{}).get('rows',[])
        return [next((v for k,v in row.items() if k.lower() in ('incidentid','incident_id')),None) for row in rows]

    def natural_turn(self,q,stream=False,sid=None):
        self.executor.execute.side_effect=self.synthetic_sql
        result,events=self.turn(q,stream,sid)
        if stream:result={**result,'answer':''.join(e.get('content','') for e in events if e.get('type') in ('token','chunk'))}
        return result,events

    def fixture_rows(self):
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,
            ['incident_id','title','description','customer','state','status','created'],
            [dict(incident_id=ROW_ID,title=MARKERS[0],description=MARKERS[1],customer=MARKERS[2],
                  state=0,status=1,created='2026-01-01T01:00:00')],False,'',1)

    def test_current_ordinal_route_never_automatically_egresses_crm(self):
        """Historical wire unknown. This test observes the current wire only."""
        for stream in (False,True):
            self.fixture_rows();first,_=self.turn('تیکتهای باز',stream)
            self.assertEqual(first['meta']['status'],'done',first)
            sid=first['session_id']
            self.service.session_store.append(sid,'assistant',MARKERS[4])
            self.post.reset_mock()
            self.turn('اولیش چطور را توضیح بده',stream,sid)
            for call in self.post.call_args_list:
                wire=repr(call.args[2])
                for marker in MARKERS:self.assertNotIn(marker,wire)
                self.assertEqual(len(call.args[2]['messages']),2)

    def test_natural_which_open_is_not_a_name(self):
        for stream in (False,True):
            r,_=self.natural_turn('کدام تیکت ها باز هستند',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(set(self.ids(r)),{ROW_ID,'00000000-0000-0000-0000-000000000702','00000000-0000-0000-0000-000000000703'})
            self.post.assert_not_called()

    def test_natural_relative_clause_open(self):
        for stream in (False,True):
            r,_=self.natural_turn('تیکت هایی که باز هستند را نشان بده',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(len(self.ids(r)),3)

    def test_natural_priority_sort_is_not_grouping(self):
        for stream in (False,True):
            r,_=self.natural_turn('تیکت های باز را بر اساس اولویت مرتب کن',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(self.ids(r),['00000000-0000-0000-0000-000000000702',ROW_ID,'00000000-0000-0000-0000-000000000703'])

    def test_natural_latest_open_singular(self):
        for stream in (False,True):
            r,_=self.natural_turn('اخرین تیکت باز',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(self.ids(r),['00000000-0000-0000-0000-000000000703'])
            self.assertIn('ایجاد',r['answer'])

    def test_natural_important_confirmation_keeps_open(self):
        for stream in (False,True):
            self.executor.execute.reset_mock();self.post.reset_mock()
            r,_=self.natural_turn('تیکت های باز که مهم هستند را نشان بده',stream)
            self.assertEqual(r['meta']['status'],'clarify',r)
            self.assertIn('اولویت بالا',r['answer']);self.executor.execute.assert_not_called();self.post.assert_not_called()
            answer,_=self.natural_turn('بله',stream,r['session_id'])
            self.assertEqual(answer['meta']['status'],'done',answer)
            self.assertEqual(self.ids(answer),['00000000-0000-0000-0000-000000000702'])

    def test_natural_first_is_same_displayed_record_and_local(self):
        for stream in (False,True):
            r,_=self.natural_turn('تیکتهای باز',stream)
            first=self.ids(r)[0];self.post.reset_mock();self.executor.execute.reset_mock()
            detail,_=self.natural_turn('اولیش چطور را توضیح بده',stream,r['session_id'])
            self.assertEqual(detail['meta']['status'],'done',detail)
            self.post.assert_not_called()
            self.assertEqual(self.ids(detail),[first])
            self.assertTrue(any(first in (call.kwargs.get('params') or (call.args[1] if len(call.args)>1 else [])) for call in self.executor.execute.call_args_list))

    def test_natural_forms_unicode_and_important_without_hidden_open_filter(self):
        for q in ('کدام تيكت ها باز هستند؟','تیکت‌هایی که باز هستند را نمایش بده','فهرست تیکتهای باز',
                  'تیکت های باز را براساس اولویت مرتب کنید'):
            with self.subTest(q=q):
                r,_=self.natural_turn(q);self.assertEqual(r['meta']['status'],'done',r)
                self.assertEqual(len(self.ids(r)),3)
        for stream in (False,True):
            first,_=self.natural_turn('تیکت هایی که مهم هستند را نشان بده',stream)
            self.assertEqual(first['meta']['reason'],'priority_confirmation')
            r,_=self.natural_turn('بله',stream,first['session_id'])
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(set(self.ids(r)),{'00000000-0000-0000-0000-000000000702','00000000-0000-0000-0000-000000000704'})

    def test_natural_ordinal_foreign_conversation_expired_out_of_range_and_new_topic(self):
        for stream in (False,True):
            first,_=self.natural_turn('اخرین تیکت باز',stream);sid=first['session_id']
            for q,session in [('دومیش را توضیح بده',sid),('اولیش چطور را توضیح بده',None)]:
                self.executor.execute.reset_mock();self.post.reset_mock()
                r,_=self.natural_turn(q,stream,session)
                self.assertEqual(r['meta']['status'],'clarify',r)
                self.executor.execute.assert_not_called();self.post.assert_not_called()
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            with patch('app.sql_agent.incident_natural.time.time',return_value=10**12):
                self.executor.execute.reset_mock();self.post.reset_mock()
                r,_=self.natural_turn('اولیش را توضیح بده',stream,sid)
                self.assertEqual(r['meta']['status'],'clarify');self.executor.execute.assert_not_called();self.post.assert_not_called()
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.turn('داینامیکس را توضیح بده',stream,sid)
            self.post.reset_mock();self.executor.execute.reset_mock()
            r,_=self.natural_turn('اولیش را توضیح بده',stream,sid)
            # Current owner contract: a public turn preserves the data list.
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(self.ids(r),[self.ids(first)[0]])
            self.post.assert_not_called();self.executor.execute.assert_called_once()

    def test_natural_visible_result_token_is_not_an_authorization(self):
        first,_=self.natural_turn('تیکتهای باز');self.executor.execute.reset_mock();self.post.reset_mock()
        for stream in (False,True):
            response=self.client.post('/api/chat/stream' if stream else '/api/chat',json=dict(
                question='اولیش را توضیح بده',session_id=first['session_id'],provider_mode='local',model='ModelA:1',
                visible_result_id='f'*32))
            self.assertEqual(response.status_code,200)
            if stream:
                import json
                events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                result=next(e for e in events if e['type']=='meta')
            else:result=response.json()
            self.assertEqual(result['meta']['status'],'clarify')
            self.executor.execute.assert_not_called();self.post.assert_not_called()

    def test_natural_unknown_constraints_do_not_become_unfiltered_lists(self):
        for q in ('تیکت هایی که حذف شده اند را نشان بده','تیکت های باز که بدون پاسخ هستند را نشان بده',
                  'تیکت های باز برای مشتری نمونه با اولویت بالا','تیکت های مهم دارای ستون_نامجاز'):
            self.executor.execute.reset_mock();self.post.reset_mock()
            r,_=self.natural_turn(q)
            self.assertNotEqual(r['meta']['status'],'done',r)
            self.executor.execute.assert_not_called()
            # New owner contract permits one value-free interpretation only;
            # an unknown condition still cannot authorize SQL or disappear.
            self.assertLessEqual(self.post.call_count,1)
            for call in self.post.call_args_list:
                text=call.args[2]['messages'][-1]['content']
                self.assertTrue(text.startswith('LANGUAGE_REQUEST='));self.assertNotIn(q,text)
                import json
                doc=json.loads(text.split('=',1)[1]);self.assertNotIn('question',doc)
                self.assertTrue(all(set(token)<= {'kind','value'} for token in doc['tokens']))

    def test_natural_deleted_record_is_reread_not_returned_from_cache(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream)
            self.executor.execute.reset_mock();self.post.reset_mock()
            self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,[],[],False,'',1)
            detail,_=self.turn('اولیش را توضیح بده',stream,first['session_id'])
            self.assertEqual(detail['meta']['status'],'done')
            self.assertEqual(detail['table']['rows'],[])
            self.executor.execute.assert_called_once();self.post.assert_not_called()

    def test_natural_expired_permission_cannot_read_an_old_row_reference(self):
        from dataclasses import replace
        from datetime import datetime,timezone,timedelta
        first,_=self.natural_turn('تیکتهای باز')
        self.principal=replace(self.principal,sql_grant=replace(self.principal.sql_grant,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
        self.executor.execute.reset_mock();self.post.reset_mock()
        result,_=self.turn('اولیش را توضیح بده',session=first['session_id'])
        self.assertEqual(result['meta']['reason'],'sql_authorization_expired')
        self.executor.execute.assert_not_called();self.post.assert_not_called()

    def test_natural_grouping_clarification_accepts_human_status_role(self):
        from dataclasses import replace
        from app.sql_agent import catalog
        from app.sql_agent.semantic_catalog import plain
        snapshot=catalog.get_active_sources();sources=plain(snapshot.sources)
        sources['incident']['crm_semantics']['grouping_columns']={}
        self.policy.profiles=(*self.policy.profiles,dict(id='synthetic-local',provider='local',model='ModelA:1'))
        self.policy.factory.create_from_profile=unittest.mock.Mock(return_value=self.provider)
        self.provider.generate.side_effect=self.generate
        self.queries=['SELECT StateCode,COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE StateCode=0 GROUP BY StateCode']
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['StateCode','n'],[{'StateCode':0,'n':3}],False,'',1)
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,sources=sources)):
            first,_=self.turn('تعداد تیکتهای باز به تفکیک وضعیت')
            self.assertEqual(first['meta']['status'],'clarify');self.executor.execute.assert_not_called()
            second,_=self.turn('وضعیت کلی',session=first['session_id'])
            self.assertEqual(second['meta']['status'],'done',second)
            self.executor.execute.assert_called_once()


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(NaturalIncident(name) for name in sorted(NaturalIncident.__dict__) if name.startswith('test_'))


if __name__=='__main__':unittest.main()
