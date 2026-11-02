"""Real quota/enrollment/driver-admission logic; all external I/O synthetic.

No .env, DPAPI file, real SQL, network or provider is needed. Production DPAPI
and ACL calls alone are replaced at their I/O boundaries in enrollment tests.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from app.core.config import Settings
from app.sql_agent import catalog, owner_runtime, owner_enrollment
from app.sql_agent.sql_budget import BudgetStore,SqlBudget,SqlBudgetDenied,BudgetConnection,sql_category


def synthetic_codec(value,*,decrypt=False):return value


class Native:
    def __init__(self):self.calls=[];self.timeout=0;self.closed=0;self.fail_data=False
    def close(self):self.closed+=1
    def cursor(self):return Cursor(self)


class Cursor:
    def __init__(self,native):self.native=native;self.rows=[];self.description=[('total_count',)]
    def execute(self,sql,params=()):
        self.native.calls.append((sql,params))
        if 'DB_NAME()' in sql:self.rows=[('LunaGroup_MSCRM','lunatech_local_reader',0)]
        elif "NULL, 'SERVER'" in sql:self.rows=[('CONNECT SQL',)]
        elif "NULL, 'DATABASE'" in sql:self.rows=[('CONNECT',)]
        elif 'sys.database_role_members' in sql:self.rows=[(0,)]
        elif "'OBJECT'" in sql:
            spec=next(v for v in catalog.load_catalog()['tables'].values() if v['schema']+'.'+v['physical_name']==params[0])
            self.rows=[('SELECT',c) for c in spec['columns']]
        else:
            if self.native.fail_data:raise RuntimeError('SYNTHETIC_NATIVE_FAILURE')
            self.rows=[(7,)]
        return self
    def fetchone(self):return self.rows.pop(0) if self.rows else None
    def fetchall(self):rows=self.rows;self.rows=[];return rows
    def fetchmany(self,n):rows=self.rows[:n];self.rows=self.rows[n:];return rows
    def close(self):pass


class Quota(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.now=datetime.now(timezone.utc);self.end=self.now+timedelta(hours=1)
        self.store=BudgetStore(Path(self.folder.name)/'quota.synthetic.json',codec=synthetic_codec)
        self.budget=SqlBudget(self.store,'a'*32,'scope',clock=lambda:self.now)
        self.budget.initialize(self.now,self.end,create=True)
        self.settings=Settings(_env_file=None,sql_driver='synthetic-driver',sql_agent_readonly_dsn='SYNTHETIC_NOT_A_DSN')

    def native(self,*,actor='runtime'):
        raw=Native();return raw,BudgetConnection(raw,self.budget,actor=actor)

    def test_preflight_is_only_allowed_category_and_failure_is_counted(self):
        raw,connection=self.native(actor='preflight')
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.assertEqual(raw.calls,[])
        raw.fail_data=True
        with sql_category('preflight'),self.assertRaises(RuntimeError):connection.cursor().execute('SELECT 1')
        self.assertEqual(len(raw.calls),1)
        state=self.budget.inspect();self.assertEqual(state['attempts']['preflight'],1)
        self.assertEqual(state['failed_ids'],[1]);self.budget.failed(1)
        self.assertEqual(self.budget.inspect()['failed_ids'],[1])

    def test_exact_automatic_owner_total_limits_and_parallel_connections(self):
        self.budget.activate();start=threading.Event();natives=[]
        def dispatch(i):
            other=SqlBudget(BudgetStore(self.store.path,codec=synthetic_codec),'a'*32,'scope',clock=lambda:self.now)
            native=Native();natives.append(native);start.wait()
            try:
                with sql_category(('preflight','metadata','lookup','product','reference')[i%5]):
                    BudgetConnection(native,other,actor='automatic').cursor().execute('SELECT 1')
                return True
            except SqlBudgetDenied:return False
        with ThreadPoolExecutor(8) as pool:
            futures=[pool.submit(dispatch,i) for i in range(64)];start.set()
            result=[f.result() for f in futures]
        self.assertEqual(sum(result),50);self.assertEqual(sum(len(n.calls) for n in natives),50)
        self.assertEqual(self.budget.inspect()['automatic'],50)
        self.budget.claim_owner()
        raw,connection=self.native()
        for _ in range(10):connection.cursor().execute('SELECT 1')
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        with self.assertRaises(SqlBudgetDenied):self.budget.reserve(actor='automatic')
        state=self.budget.inspect()
        self.assertEqual((state['automatic'],state['owner']),(50,10))
        self.assertEqual(sum(state['attempts'].values()),60);self.assertEqual(len(raw.calls),10)

    def test_missing_corrupt_or_changed_scope_never_sends_and_never_resets(self):
        self.budget.activate();raw,connection=self.native()
        connection.cursor().execute('SELECT 1')
        self.budget.initialize(self.now,self.end,create=True)
        self.assertEqual(self.budget.inspect()['automatic'],1)
        self.budget.scope_check=lambda:'changed'
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.budget.scope_check=lambda:'scope'
        self.store.path.write_text('SYNTHETIC_CORRUPT')
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.store.path.rename(self.store.path.with_suffix('.preserved'))
        with self.assertRaises(SqlBudgetDenied):self.budget.initialize(self.now,self.end)
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.assertEqual(len(raw.calls),1)

    def test_expiry_timeout_and_write_failure_stop_before_send(self):
        self.budget.activate();raw,connection=self.native()
        for timeout in (0,16,True):
            with self.assertRaises(SqlBudgetDenied):connection.timeout=timeout
        with patch.object(self.store,'write',side_effect=SqlBudgetDenied('SYNTHETIC_WRITE_FAILED')):
            with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.now=self.end
        with self.assertRaises(SqlBudgetDenied):connection.cursor().execute('SELECT 1')
        self.assertEqual(raw.calls,[])

    def test_native_permission_checks_pool_reuse_reconnect_and_counter_recovery(self):
        self.budget.activate();first=Native()
        client=owner_runtime.OwnerReadOnlyClient(self.settings,self.end,clock=lambda:self.now,budget=self.budget)
        with patch('pyodbc.connect',return_value=first) as opened:
            for _ in range(2):
                self.assertEqual(client.exec_readonly('SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident',timeout=15,max_rows=1)['rows'],[{'total_count':7}])
            self.assertEqual(opened.call_count,1)
        self.assertEqual(len(first.calls),15)  # 13 permission statements, 2 reads.
        self.assertEqual(self.budget.inspect()['attempts']['preflight'],13)
        client.close();self.assertEqual(first.closed,1)
        recovered=SqlBudget(BudgetStore(self.store.path,codec=synthetic_codec),'a'*32,'scope',clock=lambda:self.now)
        second=Native();client=owner_runtime.OwnerReadOnlyClient(self.settings,self.end,clock=lambda:self.now,budget=recovered)
        with patch('pyodbc.connect',return_value=second):
            client.exec_readonly('SELECT 1',timeout=15,max_rows=1)
        client.close()
        self.assertEqual(len(second.calls),14);self.assertEqual(recovered.inspect()['automatic'],29)

    def test_driver_error_then_retry_keeps_every_native_attempt(self):
        self.budget.activate();first=Native();first.fail_data=True;second=Native()
        client=owner_runtime.OwnerReadOnlyClient(self.settings,self.end,clock=lambda:self.now,budget=self.budget)
        with patch('pyodbc.connect',side_effect=[first,second]) as opened:
            with self.assertRaises(RuntimeError):client.exec_readonly('SELECT 1',timeout=15,max_rows=1)
            client.exec_readonly('SELECT 1',timeout=15,max_rows=1)
            self.assertEqual(opened.call_count,2)
        client.close();state=self.budget.inspect()
        self.assertEqual(sum(state['attempts'].values()),28)
        self.assertEqual(state['failed_ids'],[14]);self.assertEqual(first.closed,1)

    def test_fetch_failure_is_counted_once_without_a_second_submission(self):
        self.budget.activate();raw,connection=self.native()
        cursor=connection.cursor().execute('SELECT 1')
        with patch.object(Cursor,'fetchmany',side_effect=TimeoutError('SYNTHETIC_FETCH_TIMEOUT')):
            with self.assertRaises(TimeoutError):cursor.fetchmany(1)
        state=self.budget.inspect()
        self.assertEqual(state['automatic'],1);self.assertEqual(state['failed_ids'],[1])
        self.assertEqual(len(raw.calls),1);self.assertFalse(connection.healthy)


class Enrollment(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.owner=self.root/'owner.synthetic.json';self.review=self.root/'review.json'
        self.previous=dict(authorized_until=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat())
        self.owner.write_text(json.dumps(self.previous))
        self.document=dict(scope_hash='scope',raw_catalog_hash='raw',sources={})
        self.review.write_text(json.dumps(dict(review=self.document,review_hash=owner_enrollment.digest(self.document))))
        self.settings=Settings(_env_file=None,sql_driver='synthetic-driver',sql_agent_readonly_dsn='SYNTHETIC_NOT_A_DSN')
        class SyntheticStore(BudgetStore):
            def __init__(self,path):super().__init__(Path(path).with_suffix('.synthetic.json'),codec=synthetic_codec)
        # Only filesystem/DPAPI/ACL/native-driver boundaries are replaced.
        for p in (patch.object(owner_enrollment,'BudgetStore',SyntheticStore),
                  patch.object(owner_enrollment,'private_acl'),patch.object(owner_enrollment,'protect_folder'),
                  patch.object(owner_enrollment,'review_document',return_value=(self.document,{},self.settings)),
                  patch.object(owner_enrollment,'authorization_fingerprint',return_value='scope'),
                  patch.object(owner_runtime,'config_path',return_value=self.owner),
                  patch.object(owner_runtime,'load_config',side_effect=lambda:json.loads(self.owner.with_suffix('.synthetic.json').read_text()) if self.owner.with_suffix('.synthetic.json').exists() else self.previous)):
            p.start();self.addCleanup(p.stop)
        self.phrase=owner_enrollment.confirmation_for(owner_enrollment.digest(self.document))

    def test_missing_confirmation_invalid_time_and_changed_review_have_zero_sql(self):
        with patch('pyodbc.connect') as opened:
            for phrase in (None,'wrong'):
                with self.assertRaises(PermissionError):owner_runtime.setup_config(review=self.review,confirmation=phrase)
            for until in ((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),
                          (datetime.now(timezone.utc)+timedelta(hours=5)).isoformat()):
                with self.assertRaises(ValueError):owner_runtime.setup_config(until,review=self.review,confirmation=self.phrase)
            with patch.object(owner_enrollment,'review_document',return_value=({'scope_hash':'changed'},{},self.settings)):
                with self.assertRaises(PermissionError):owner_runtime.setup_config(review=self.review,confirmation=self.phrase)
            opened.assert_not_called()
        self.assertEqual(json.loads(self.owner.read_text()),self.previous)

    def test_explicit_owner_instruction_uses_formal_preflight_and_records_provenance(self):
        decision='SYNTHETIC_OWNER_READONLY_INSTRUCTION';native=Native()
        with patch('pyodbc.connect',return_value=native):
            config,client=owner_runtime.setup_config(review=self.review,confirmation=decision,
                consent_source='owner_instruction',keep_client=True)
        self.addCleanup(client.close)
        self.assertEqual(len(native.calls),4+len(catalog.load_catalog()['tables']))
        self.assertEqual(config['owner_consent']['source'],'owner_instruction')
        self.assertEqual(config['owner_consent']['decision_hash'],owner_enrollment.hashlib.sha256(decision.encode()).hexdigest())
        self.assertNotIn(decision,json.dumps(config))
        self.assertEqual(client.budget.inspect()['automatic'],len(native.calls))
        with self.assertRaisesRegex(PermissionError,'EXISTING_AUTHORIZATION_STILL_ACTIVE'):
            owner_runtime.setup_config(review=self.review,confirmation=decision,consent_source='owner_instruction')

    def test_owner_instruction_does_not_accept_missing_decision_changed_review_or_bad_source(self):
        with patch('pyodbc.connect') as opened:
            for decision,source in (('', 'owner_instruction'),(' ', 'owner_instruction'),
                                    ('SYNTHETIC','unrecognized'),(None,'owner_instruction')):
                with self.assertRaises(PermissionError):
                    owner_runtime.setup_config(review=self.review,confirmation=decision,consent_source=source)
            with patch.object(owner_enrollment,'review_document',return_value=({'scope_hash':'changed'},{},self.settings)):
                with self.assertRaisesRegex(PermissionError,'ENROLLMENT_REVIEW_CHANGED'):
                    owner_runtime.setup_config(review=self.review,confirmation='SYNTHETIC',consent_source='owner_instruction')
            opened.assert_not_called()
        self.assertEqual(json.loads(self.owner.read_text()),self.previous)

    def test_failed_preflight_keeps_old_authorization_retry_keeps_window_and_counter(self):
        bad=Native()
        def wrong(sql,params=()):bad.calls.append((sql,params));raise RuntimeError('SYNTHETIC_PREFLIGHT_FAILURE')
        with patch.object(Cursor,'execute',lambda c,sql,*params:wrong(sql,*params)),patch('pyodbc.connect',return_value=bad):
            with self.assertRaises(PermissionError):owner_runtime.setup_config(review=self.review,confirmation=self.phrase)
        self.assertEqual(json.loads(self.owner.read_text()),self.previous)
        pending_path=self.root/'enrollment-pending.synthetic.json'
        pending=json.loads(pending_path.read_text());native=Native()
        with patch('pyodbc.connect',return_value=native):
            cfg,client=owner_runtime.setup_config(review=self.review,confirmation=self.phrase,keep_client=True)
        state=client.budget.inspect()
        self.assertEqual(cfg['authorized_from'],pending['start']);self.assertEqual(cfg['authorized_until'],pending['end'])
        self.assertEqual(state['automatic'],14);self.assertEqual(len(state['failed_ids']),1)
        self.assertEqual(cfg['schema_version'],2)
        self.assertEqual(cfg['enrollment_id'],pending['enrollment_id'])
        client.close()

    def test_restricted_scope_excludes_activities_pending_and_new_columns(self):
        snapshot=owner_enrollment.restricted_snapshot()
        self.assertEqual(set(snapshot.sources),{'incident','account','contact','systemuser','stringmap','opportunity','lead','annotation'})
        self.assertTrue(all('DocumentBody' not in s['columns'] for s in snapshot.sources.values()))
        from dataclasses import replace
        sources=dict(snapshot.sources);sources['incident']={**sources['incident'],'columns':(*sources['incident']['columns'],'DocumentBody')}
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,sources=sources)):
            with self.assertRaises(catalog.CatalogConfigError):owner_enrollment.restricted_snapshot()

    def test_missing_retry_ledger_and_post_enrollment_scope_change_fail_closed(self):
        native=Native()
        with patch('pyodbc.connect',return_value=native):
            cfg,client=owner_runtime.setup_config(review=self.review,confirmation=self.phrase,keep_client=True)
        self.assertEqual(len(native.calls),13)
        with patch.object(owner_enrollment,'authorization_fingerprint',return_value='changed'):
            with self.assertRaises(SqlBudgetDenied):client._connect()
        self.assertEqual(len(native.calls),13)
        client.budget.store.path.rename(client.budget.store.path.with_suffix('.preserved'))
        with self.assertRaises(SqlBudgetDenied):client._connect()
        self.assertEqual(len(native.calls),13);client.close()

    def test_failed_authorization_write_does_not_grant_or_reset_a_retry(self):
        original=BudgetStore.write
        def fail_owner(store,value):
            if store.path.name.startswith('owner.'):raise SqlBudgetDenied('SYNTHETIC_OWNER_WRITE_FAILURE')
            return original(store,value)
        native=Native()
        with patch.object(BudgetStore,'write',new=fail_owner),patch('pyodbc.connect',return_value=native):
            with self.assertRaises(SqlBudgetDenied):owner_runtime.setup_config(review=self.review,confirmation=self.phrase)
        self.assertEqual(json.loads(self.owner.read_text()),self.previous)
        pending=json.loads((self.root/'enrollment-pending.synthetic.json').read_text())
        native=Native()
        with patch('pyodbc.connect',return_value=native):
            cfg,client=owner_runtime.setup_config(review=self.review,confirmation=self.phrase,keep_client=True)
        self.assertEqual(cfg['authorized_until'],pending['end'])
        self.assertEqual(client.budget.inspect()['automatic'],26)
        client.close()


class CountAdmission(unittest.TestCase):
    def test_external_client_lifetime_requires_an_explicit_verified_client(self):
        with patch('pyodbc.connect') as opened:
            with self.assertRaises(ValueError):owner_runtime.build_runtime(owns_client=False)
            opened.assert_not_called()

    def test_acl_compares_actual_owner_sid_without_admitting_other_principals(self):
        owner='S-1-5-21-111-222-333-500'  # Entirely synthetic fixture SID.
        with patch.object(owner_runtime,'owner_sid',return_value=owner):
            for protected,entries in ((False,[(0,owner)]),(True,[(0,'S-1-1-0')]),(True,[(5,owner)])):
                with patch.object(owner_enrollment,'read_private_acl',return_value=(protected,entries)):
                    with self.assertRaises(PermissionError):owner_enrollment.private_acl(Path('synthetic'))
            with patch.object(owner_enrollment,'read_private_acl',return_value=(True,[(0,owner),(0,'S-1-5-18'),(0,'S-1-5-32-544')])):
                owner_enrollment.private_acl(Path('synthetic'))

    def test_only_the_fixed_scoped_count_contract_is_admitted(self):
        from dataclasses import replace
        from app.sql_agent.owner_scope import bounded_sales_count,request_stop
        from app.sql_agent.semantic_request import SemanticRequest,Predicate
        snapshot=owner_enrollment.restricted_snapshot()
        grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
            tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in snapshot.sources.values()),
            datetime.now(timezone.utc)+timedelta(minutes=5))
        snapshot=replace(snapshot,access_grant=grant)
        request=SemanticRequest(entity='opportunity',operation='count')
        self.assertTrue(bounded_sales_count(request,snapshot))
        self.assertIsNone(request_stop(request,None,bounded_sales=True))
        self.assertEqual(request_stop(request,None)[0],'full_count_cost_unverified')
        for bad in (replace(request,entity='incident'),replace(request,entity='quote'),replace(request,operation='list'),
                    replace(request,grouping=('StatusCode',)),replace(request,unresolved_name='SYNTHETIC'),
                    replace(request,predicates=(Predicate('StatusCode','in',(999999,)),)),
                    replace(request,predicates=(Predicate('Name','prefix',('SYNTHETIC',)),))):
            self.assertFalse(bounded_sales_count(bad,snapshot))
        self.assertFalse(bounded_sales_count(request,replace(snapshot,access_grant=None)))
        self.assertFalse(bounded_sales_count(request,replace(snapshot,access_grant=replace(grant,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))))


if __name__=='__main__':unittest.main()
