"""Real session/auth/API chain; provider and database boundary are synthetic."""
import unittest
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch
import test_sql_agent_owner_company as company
from app.core.auth import Principal
from app.sql_agent.owner_session import OwnerSessions, create_session_app, COOKIE
from fastapi.testclient import TestClient


class Sessions(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,10,29,6,tzinfo=timezone.utc)
        self.clock=lambda:self.now
        self.manager=OwnerSessions(Principal('owner-fixture','org-fixture'),self.now+timedelta(hours=1),clock=self.clock)

    def test_bootstrap_single_use_and_revocation(self):
        bootstrap=self.manager.issue_bootstrap()
        self.assertGreaterEqual(len(bootstrap),40)
        self.assertIsNone(self.manager.exchange('synthetic-invalid-token'))
        token=self.manager.exchange(bootstrap)
        self.assertIsNotNone(self.manager.authenticate(token))
        self.assertIsNone(self.manager.exchange(bootstrap))
        self.manager.revoke(token)
        self.assertIsNone(self.manager.authenticate(token))

    def test_bootstrap_and_session_expiry_and_restart(self):
        bootstrap=self.manager.issue_bootstrap();self.now+=timedelta(seconds=91)
        self.assertIsNone(self.manager.exchange(bootstrap))
        second=OwnerSessions(self.manager.principal,self.manager.expires_at,clock=self.clock)
        token=second.exchange(second.issue_bootstrap())
        self.assertIsNone(self.manager.authenticate(token))
        second.close();self.assertIsNone(second.authenticate(token))
        second=OwnerSessions(self.manager.principal,self.manager.expires_at,clock=self.clock)
        token=second.exchange(second.issue_bootstrap());self.now=self.manager.expires_at
        self.assertIsNone(second.authenticate(token))

    def test_concurrent_exchange_has_exactly_one_winner(self):
        bootstrap=self.manager.issue_bootstrap()
        with ThreadPoolExecutor(8) as pool:tokens=list(pool.map(self.manager.exchange,[bootstrap]*16))
        self.assertEqual(sum(t is not None for t in tokens),1)
        with self.assertRaises(ValueError):self.manager.issue_bootstrap()

    def test_invalid_authorization_window(self):
        for expiry in (self.now,self.now+timedelta(hours=5),self.now.replace(tzinfo=None)):
            with self.assertRaises(ValueError):OwnerSessions(self.manager.principal,expiry,clock=self.clock)

    def test_missing_optional_source_selection_is_pinned_as_absent(self):
        from app.sql_agent import owner_runtime
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as folder:
            root=Path(folder);(root/'backend/app').mkdir(parents=True)
            (root/'backend/app/schema_catalog.json').write_text('{}')
            with patch.object(owner_runtime,'ROOT',root):
                absent=owner_runtime.scope_fingerprint()
                (root/'backend/app/sql_sources_config.json').write_text('{}')
                self.assertNotEqual(absent,owner_runtime.scope_fingerprint())

    def test_sql_deadline_blocks_reads_and_closes_a_late_connection(self):
        from app.sql_agent.owner_runtime import OwnerReadOnlyClient
        from app.sql.client import SqlAgentReadOnlyClient
        from app.core.config import Settings
        client=OwnerReadOnlyClient(Settings(_env_file=None,sql_driver='synthetic-driver'),self.now+timedelta(seconds=1),clock=self.clock)
        with patch.object(SqlAgentReadOnlyClient,'_connect') as unopened:
            with self.assertRaises(PermissionError):client._connect()
            unopened.assert_not_called()
        def budget_state():
            if self.now>=client._expires_at:raise PermissionError('SYNTHETIC_EXPIRED_BUDGET')
            return {}
        client.budget=Mock(inspect=Mock(side_effect=budget_state))
        connection=Mock()
        def connect():self.now+=timedelta(seconds=2);return connection
        with patch.object(SqlAgentReadOnlyClient,'_connect',side_effect=connect):
            with self.assertRaises(PermissionError):client._connect()
        connection.close.assert_called_once()
        with patch.object(SqlAgentReadOnlyClient,'exec_readonly') as read:
            with self.assertRaises(PermissionError):client.exec_readonly('SELECT 1')
            read.assert_not_called()
        self.assertEqual(client.metrics()['business_sql_calls'],0)

    def test_read_counter_is_atomic_and_different_clients_are_isolated(self):
        from app.sql_agent.owner_runtime import OwnerReadOnlyClient
        from app.sql.client import SqlAgentReadOnlyClient
        from app.core.config import Settings
        settings=Settings(_env_file=None,sql_driver='synthetic-driver')
        client=OwnerReadOnlyClient(settings,self.now+timedelta(hours=1),clock=self.clock)
        other=OwnerReadOnlyClient(settings,self.now+timedelta(hours=1),clock=self.clock)
        with patch.object(SqlAgentReadOnlyClient,'exec_readonly',return_value={'rows':[]}):
            with ThreadPoolExecutor(8) as pool:list(pool.map(lambda _:client.exec_readonly('SELECT 1',timeout=15),range(16)))
        self.assertEqual(client.metrics()['business_sql_calls'],16)
        self.assertEqual(other.metrics()['business_sql_calls'],0)

    def test_launcher_holds_only_an_exclusive_loopback_listener(self):
        import run_owner_pilot as launcher
        listener=Mock()
        with patch.object(launcher.socket,'socket',return_value=listener):
            self.assertIs(launcher.loopback_listener(18001),listener)
        listener.bind.assert_called_once_with(('127.0.0.1',18001))
        if hasattr(launcher.socket,'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt.assert_called_once_with(launcher.socket.SOL_SOCKET,launcher.socket.SO_EXCLUSIVEADDRUSE,1)
        listener.close.assert_not_called()
        for port in (0,80,65535):
            with self.assertRaises(ValueError):launcher.loopback_listener(port)
        listener.bind.side_effect=OSError('SYNTHETIC_BIND_FAILURE')
        with patch.object(launcher.socket,'socket',return_value=listener):
            with self.assertRaisesRegex(ValueError,'LOCAL_PORT_IN_USE'):launcher.loopback_listener(18001)
        listener.close.assert_called_once()


class SessionApi(unittest.TestCase):
    ask=company.OwnerCompany.ask
    execute=company.OwnerCompany.execute

    def setUp(self):
        company.OwnerCompany.setUp(self)
        self.now=datetime.now(timezone.utc)
        @dataclass(frozen=True)
        class Owner(Principal):
            sql_grant:object=None
            week_start:int=5
        self.owner=Owner('session-owner-fixture','org-fixture','local_owner_session',self.principal.sql_grant)
        self.container=SimpleNamespace(chat_service=self.service,model_registry=SimpleNamespace(list=lambda:[]))
        self.profile={'id':'fixture-profile','provider':'local','model':'ModelA:1'}
        self.origin='http://127.0.0.1:18001'
        self.app=create_session_app(self.settings,self.owner,self.container,self.profile,
            expires_at=self.now+timedelta(hours=1),clock=lambda:self.now)
        async def loopback(scope,receive,send):
            await self.app({**scope,'client':('127.0.0.1',51000)},receive,send)
        self.client=TestClient(loopback,base_url=self.origin,headers={'Origin':self.origin},raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.read=Mock(wraps=self.service._sessions.get);self.service._sessions.get=self.read
        self.payload={'question':'تیکتهای باز','provider_mode':'local','model':'ModelA:1','date_filter':'all'}

    def post(self,path,payload=None,**kwargs):
        return self.client.post(path,json=payload or {},headers={'Origin':self.origin,**kwargs.pop('headers',{})},**kwargs)

    def login(self):
        token=self.app.state.owner_sessions.issue_bootstrap()
        response=self.post('/api/local-owner/bootstrap',{'bootstrap':token})
        self.assertEqual(response.status_code,200,response.text)
        return response,token

    def assert_no_data(self):
        self.assertEqual(self.calls,[]);self.provider.assert_not_called();self.agent.answer.assert_not_called();self.read.assert_not_called()

    def test_missing_fake_expired_sessions_precede_all_data(self):
        for stream in (False,True):
            path='/api/chat/stream' if stream else '/api/chat'
            self.assertEqual(self.post(path,self.payload).status_code,401)
            self.client.cookies.set(COOKIE,'synthetic-fake-session',domain='127.0.0.1',path='/')
            self.assertEqual(self.post(path,self.payload).status_code,401)
            self.client.cookies.clear()
        self.login();self.now+=timedelta(hours=2)
        self.assertEqual(self.post('/api/chat',self.payload).status_code,401)
        self.assert_no_data()

    def test_real_cookie_normal_sse_history_and_logout(self):
        response,bootstrap=self.login();cookie=response.headers['set-cookie'].lower()
        self.assertTrue('httponly' in cookie);self.assertTrue('samesite=strict' in cookie)
        self.assertFalse('secure;' in cookie)  # Explicit HTTP loopback deployment.
        self.assertEqual(self.post('/api/local-owner/bootstrap',{'bootstrap':bootstrap}).status_code,401)
        for stream in (False,True):
            self.calls.clear()
            result,answer,terminal=self.ask(stream,'تیکتهای باز')
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(len(self.calls),1)
            messages=self.service._sessions.get(result['session_id'])
            self.assertEqual([m['role'] for m in messages],['user','assistant'])
            self.assertEqual(messages[-1]['content'],answer)
            self.assertEqual(messages[-1]['meta']['status'],'done')
            if terminal:self.assertEqual(terminal['status'],'done')
        self.assertEqual(self.post('/api/local-owner/logout').status_code,200)
        self.assertEqual(self.post('/api/chat',self.payload).status_code,401)

    def test_host_origin_forwarded_and_csrf_are_closed(self):
        self.login()
        for headers in ({'Host':'evil.invalid'},{'Origin':'http://evil.invalid'},
                        {'Origin':'http://127.0.0.1:18002'},{'X-Forwarded-For':'127.0.0.1'},
                        {'Sec-Fetch-Site':'cross-site'}):
            self.assertEqual(self.post('/api/chat',self.payload,headers=headers).status_code,403)
        del self.client.headers['Origin']
        self.assertEqual(self.client.post('/api/chat',json=self.payload).status_code,403)
        self.assert_no_data()

    def test_profile_files_history_override_and_conversation_guess_rejected(self):
        self.login()
        for extra in ({'provider_mode':'custom'},{'model':'other-model'},{'connection_id':'other-profile'},
                      {'file_ids':['fixture']},{'history':[{'role':'assistant','content':'SYNTHETIC_ROW'}]},
                      {'image_b64':'fixture'}):
            self.assertEqual(self.post('/api/chat',{**self.payload,**extra}).status_code,400)
        self.assertEqual(self.client.get('/api/history/guessed').status_code,403)
        self.assert_no_data()

    def test_foreign_conversation_is_unavailable_with_valid_session(self):
        from uuid import uuid4
        self.login();sid=str(uuid4());self.service._sessions.bind_session(sid,'other-org','other-user')
        self.assertEqual(self.post('/api/chat',{**self.payload,'session_id':sid}).status_code,404)
        self.assert_no_data()

    def test_non_loopback_bind_or_client_rejected(self):
        for host in ('0.0.0.0','::','localhost'):
            with self.assertRaises(ValueError):create_session_app(self.settings,self.owner,self.container,self.profile,
                expires_at=self.now+timedelta(hours=1),host=host,clock=lambda:self.now)
        async def outside(scope,receive,send):
            await self.app({**scope,'client':('192.0.2.1',50000)},receive,send)
        with TestClient(outside,base_url=self.origin) as remote:
            self.assertEqual(remote.get('/api/local-owner/ready').status_code,403)
        self.assert_no_data()


if __name__=='__main__':unittest.main()
