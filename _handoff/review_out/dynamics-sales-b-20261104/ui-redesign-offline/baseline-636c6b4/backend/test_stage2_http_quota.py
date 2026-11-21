"""Normal/SSE ASGI share the real durable quota at a synthetic native cursor."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile
import unittest
import sqlglot
from test_stage2_owner_tools import OwnerTools,NAME
from app.sql_agent.sql_budget import BudgetStore,SqlBudget,BudgetConnection
from app.sql_agent.executor import ExecutionResult


class SharedQuota(OwnerTools):
    def test_normal_sse_quota_handoff_and_successful_context_survive_rejection(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        store=BudgetStore(Path(folder.name)/'quota.synthetic.json',codec=lambda value,**kw:value)
        now=datetime.now(timezone.utc)
        budget=SqlBudget(store,'b'*32,'synthetic-scope')
        budget.initialize(now,now+timedelta(hours=1),create=True);budget.activate()
        submissions=[];case=self
        class NativeCursor:
            def execute(self,sql,params=()):
                submissions.append((sql,list(params)))
                self.cursor=case.db.execute(sqlglot.parse_one(sql,read='tsql').sql(dialect='sqlite'),params)
                return self
            @property
            def description(self):return self.cursor.description
            def fetchall(self):return self.cursor.fetchall()
        class Native:
            timeout=0
            def cursor(self):return NativeCursor()
        connection=BudgetConnection(Native(),budget)
        def execute(sql,params=None):
            cursor=connection.cursor().execute(sql,params or [])
            columns=[c[0] for c in cursor.description]
            return ExecutionResult(True,columns,[dict(zip(columns,row)) for row in cursor.fetchall()],False,'',1)
        self.executor.execute.side_effect=execute
        sid=self.start_customer(False)
        sse=self.request('تعداد تیکتهای شرکت «'+NAME+'»',True)
        self.assertEqual(sse['meta']['status'],'done',sse['meta'])
        self.assertEqual(budget.inspect()['automatic'],4)
        for _ in range(46):connection.cursor().execute('SELECT 1')
        rejected=self.request('فقط بازها',False,sid)
        self.assertNotEqual(rejected['meta']['status'],'done');self.assertEqual(len(submissions),50)
        context=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
        self.assertEqual(len(context['row_reference']['row_ids']),4)
        recovered=SqlBudget(BudgetStore(store.path,codec=lambda value,**kw:value),'b'*32,'synthetic-scope')
        self.assertEqual(recovered.inspect()['automatic'],50)
        recovered.claim_owner()
        accepted=self.request('فقط بازها',True,sid)
        self.assertEqual(accepted['meta']['status'],'done',accepted['meta'])
        self.assertEqual(len(accepted['table']['rows']),2)
        state=recovered.inspect()
        self.assertEqual((state['automatic'],state['owner']),(50,2))
        self.assertEqual(len(submissions),52)
        self.assertEqual(state['attempts']['lookup'],3)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(SharedQuota(name) for name in SharedQuota.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
