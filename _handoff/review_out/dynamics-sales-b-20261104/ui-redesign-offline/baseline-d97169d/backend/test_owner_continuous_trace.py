"""Privacy, persistent setup, loaded code and local control; synthetic I/O only."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from app.core.auth import Principal
from app.core.config import Settings
from app.sql_agent import catalog, owner_runtime, owner_enrollment, trace
from app.sql_agent.owner_diagnostics import TraceSink, text_template, loaded_identity
from app.sql_agent.owner_session import create_session_app
from test_stage2_security import Enrollment, Native, Cursor

SECRET='PRIVATE_CRM_NAME_TOKEN_GUID_SENTINEL'


class ExtendedCursor(Cursor):
    def execute(self,sql,params=()):
        if 'ORIGINAL_LOGIN()' in sql:
            self.native.calls.append((sql,params));self.rows=[('lunatech_local_reader',)*3+('LunaGroup_MSCRM',)];return self
        if 'FROM sys.schemas' in sql or 'FROM sys.objects' in sql:
            self.native.calls.append((sql,params));self.rows=[(1,)] if getattr(self.native,'unsafe',False) else [];return self
        return super().execute(sql,params)

class ExtendedNative(Native):
    def cursor(self):return ExtendedCursor(self)


class Setup(Enrollment):
    def setUp(self):
        super().setUp();self.previous.update(scope_hash='scope',schema_version=2)
        self.archive=[]
        p=patch.object(owner_enrollment,'archive_owner_config',side_effect=lambda:self.archive.append(self.owner.read_bytes()))
        p.start();self.addCleanup(p.stop)

    def test_official_continuous_setup_is_new_and_revocable_not_expired_pilot_edit(self):
        original=self.owner.read_bytes();native=ExtendedNative()
        with patch('pyodbc.connect',return_value=native):cfg,client=owner_enrollment.configure_continuous(keep_client=True)
        self.addCleanup(client.close)
        self.assertEqual(cfg['schema_version'],3);self.assertIsNone(cfg['authorized_until'])
        self.assertEqual(self.archive,[original]);self.assertEqual(len(native.calls),16)
        self.assertEqual(client.budget.inspect()['phase'],'continuous')
        owner_enrollment.revoke_continuous()
        with self.assertRaises(PermissionError):client.exec_readonly('SELECT 1',timeout=15)
        self.assertEqual(len(native.calls),16)

    def test_unsafe_permissions_never_publish_continuous_authorization(self):
        native=ExtendedNative();native.unsafe=True;previous=self.owner.read_bytes()
        with patch('pyodbc.connect',return_value=native),self.assertRaises(PermissionError):
            owner_enrollment.configure_continuous()
        self.assertFalse(self.archive);self.assertEqual(self.owner.read_bytes(),previous)

    def test_repeated_setup_preserves_valid_authorization_and_counter_without_sql(self):
        with patch('pyodbc.connect',return_value=ExtendedNative()):
            first=owner_enrollment.configure_continuous()
        original=self.owner.read_bytes();state=owner_enrollment.registered_budget(first).inspect()
        with patch('pyodbc.connect',side_effect=AssertionError('No new connection')):
            second=owner_enrollment.configure_continuous()
        self.assertEqual(first,second);self.assertEqual(self.owner.read_bytes(),original)
        self.assertEqual(len(self.archive),1)
        self.assertEqual(owner_enrollment.registered_budget(second).inspect(),state)


class TracePrivacy(unittest.TestCase):
    def test_templates_sql_state_and_rotation_never_persist_private_text(self):
        with tempfile.TemporaryDirectory() as folder:
            snapshot=catalog.get_active_sources();sink=TraceSink(folder,'synthetic-key',snapshot,'fixture-build',max_bytes=650,backups=2)
            sink.bind(SECRET,SECRET,1)
            for _ in range(8):
                sink.emit(SECRET,'request_finished',dict(question_template=text_template('تعداد تیکتهای مالک «'+SECRET+'»',snapshot),
                    answer_template=text_template(SECRET,snapshot),sql_template="SELECT TOP 1 IncidentId FROM dbo.Incident WHERE Title='"+SECRET+"'",
                    params=[SECRET],row=SECRET,code=SECRET,reason=SECRET,body=SECRET,
                    context_after=dict(has_current=True,current_record_id=SECRET,pending=False),rows=1))
            files=list(Path(folder).glob('owner-trace*.jsonl'));self.assertLessEqual(len(files),3)
            wire=''.join(f.read_text(encoding='utf-8') for f in files)
            self.assertNotIn(SECRET,wire);records=[json.loads(s) for s in wire.splitlines()]
            self.assertTrue(all(len(r['trace_id'])==12 and 'runtime_id' in r for r in records))
            self.assertTrue(all(r['context_after']['has_current'] for r in records))

    def test_loaded_identity_checks_actual_code_and_expected_symbol(self):
        value=loaded_identity(owner_runtime.ROOT);self.assertTrue(value['loaded_code_verified'])
        with patch.object(owner_runtime,'build_runtime',lambda *a,**kw:None),self.assertRaises(ValueError):
            loaded_identity(owner_runtime.ROOT)

    def test_batch_limit_stops_before_reservation_and_actual_native_send(self):
        from app.sql_agent.sql_budget import BudgetStore,SqlBudget,BudgetConnection
        from test_stage2_security import synthetic_codec
        from datetime import timedelta
        with tempfile.TemporaryDirectory() as folder:
            sink=TraceSink(Path(folder)/'trace','synthetic',catalog.get_active_sources(),'fixture')
            sink.sql_limit=2;sink.provider_limit=1
            now=datetime.now(timezone.utc);budget=SqlBudget(BudgetStore(Path(folder)/'count.json',codec=synthetic_codec),'b'*32,'scope')
            budget.initialize(now,now+timedelta(hours=1),create=True);budget.activate()
            native=Native();conn=BudgetConnection(native,budget)
            with patch.object(trace,'_owner_sink',sink):
                conn.cursor().execute('SELECT 1');conn.cursor().execute('SELECT 1')
                with self.assertRaises(PermissionError):conn.cursor().execute('SELECT 1')
                trace.external_model_attempt('custom','fixture')
                with self.assertRaises(PermissionError):trace.external_model_attempt('custom','fixture')
            self.assertEqual((len(native.calls),budget.inspect()['automatic'],sink.sql_attempts,sink.provider_attempts),(2,2,2,1))


class Control(unittest.TestCase):
    def test_private_control_origin_auth_reentry_and_revocation(self):
        enabled=[True]
        def check():
            if not enabled[0]:raise PermissionError('OWNER_ACCESS_REVOKED')
        principal=Principal('synthetic','synthetic','local_owner_session')
        container=SimpleNamespace(owner_access_check=check,chat_service=Mock(),model_registry=SimpleNamespace(list=lambda:[]))
        settings=Settings(_env_file=None,sql_driver='synthetic')
        app=create_session_app(settings,principal,container,dict(id='fixture',provider='custom',model='fixture'),
            expires_at=datetime.max.replace(tzinfo=timezone.utc),continuous=True)
        stopped=Mock();app.state.owner_shutdown=stopped
        async def loopback(scope,receive,send):await app({**scope,'client':('127.0.0.1',50000)},receive,send)
        with TestClient(loopback,base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'}) as client:
            self.assertEqual(client.get('/api/local-owner/control').status_code,403)
            headers={'X-Owner-Control':app.state.owner_control_key}
            self.assertEqual(client.post('/api/local-owner/control',headers={**headers,'Origin':'http://evil.invalid'},json={'action':'bootstrap'}).status_code,403)
            value=client.post('/api/local-owner/control',headers=headers,json={'action':'bootstrap'}).json()
            self.assertEqual(client.post('/api/local-owner/bootstrap',json=value).status_code,200)
            self.assertEqual(client.get('/api/files').status_code,200)
            value2=client.post('/api/local-owner/control',headers=headers,json={'action':'bootstrap'}).json()
            self.assertNotEqual(value,value2)
            enabled[0]=False
            self.assertEqual(client.get('/api/files').status_code,403)
            self.assertEqual(client.post('/api/local-owner/control',headers=headers,json={'action':'bootstrap'}).status_code,403)
            self.assertEqual(client.post('/api/local-owner/control',headers=headers,json={'action':'stop'}).status_code,200)
            stopped.assert_called_once()


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([*(Setup(name) for name in Setup.__dict__ if name.startswith('test_')),
        loader.loadTestsFromTestCase(TracePrivacy),loader.loadTestsFromTestCase(Control)])

if __name__=='__main__':unittest.main()
