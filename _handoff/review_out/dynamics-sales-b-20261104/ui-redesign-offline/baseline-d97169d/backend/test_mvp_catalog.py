"""Stored metadata coverage and data-scope pins; synthetic owner HTTP/SQL only."""
import copy,json,tempfile,unittest
from pathlib import Path
from dataclasses import dataclass,replace
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
from unittest.mock import Mock,patch
from fastapi.testclient import TestClient
from app.sql_agent import catalog,owner_enrollment,owner_runtime
from app.sql_agent.semantic_catalog import SemanticCatalogStore,plain
import test_stage2_owner_tools as fixture


class Coverage(unittest.TestCase):
    def setUp(self):
        self.f=fixture.OwnerTools('test_case28_states_scope_sort_and_second_normal_sse');self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.snapshot=self.f.store.apply(self.f.snapshot)

    def test_eighteen_observed_sources_remain_separate_from_runtime_access(self):
        items=catalog.catalog_coverage(self.snapshot)['items']
        self.assertEqual(len(items),18);self.assertEqual(len({r['logical_name'] for r in items}),18)
        self.assertTrue(all(r['schema_status']=='observed_stored_metadata' for r in items))
        product=next(r for r in items if r['logical_name']=='product')
        self.assertIn('ProductId',product['columns']);self.assertFalse(product['runtime_connected'])
        self.assertEqual(product['approved_columns'],[]);self.assertEqual(product['source']['object_kind'],'USER_TABLE')
        self.assertIn('ProductId',catalog.get_active_sources().pending_entities['product']['columns'])
        self.assertNotIn('product',self.snapshot.sources)
        self.assertFalse(next(r for r in items if r['logical_name']=='activitypointer')['runtime_connected'])
        self.assertFalse(catalog.catalog_coverage(self.snapshot)['data_probed'])
        json.dumps(items)  # All nested frozen relationship mappings are transportable.
        self.assertEqual(self.f.calls,[])

    def test_pending_inventory_and_unapproved_join_never_become_executable(self):
        from app.sql_agent.validator import validate_and_bound,SqlValidationError
        for sql in ('SELECT COUNT_BIG(*) FROM dbo.ProductBase',
            'SELECT TOP 1 a.AccountId FROM dbo.Account a JOIN dbo.LeadBase l ON a.AccountId=l.LeadId'):
            with self.assertRaises((SqlValidationError,catalog.SqlAccessDenied)):
                validate_and_bound(sql,snapshot=self.snapshot,max_rows=10,max_length=4000)
        self.assertEqual(self.f.calls,[])

    def test_owner_coverage_endpoint_requires_admin_and_keeps_reader_offline(self):
        from app.core.auth import Principal
        from app.sql_agent.owner_session import create_session_app
        @dataclass(frozen=True)
        class Admin(Principal):
            sql_grant:object=None
            catalog_admin:bool=True
        principal=Admin('synthetic','synthetic','local_owner_session',self.f.principal.sql_grant)
        container=SimpleNamespace(semantic_catalog_store=self.f.store,catalog_admin_pair=principal.pair_key(),
            chat_service=self.f.service,model_registry=SimpleNamespace(list=lambda:[]))
        app=create_session_app(self.f.agent._settings,principal,container,self.f.profile,
            expires_at=datetime.now(timezone.utc)+timedelta(hours=1))
        async def loopback(scope,receive,send):await app({**scope,'client':('127.0.0.1',51001)},receive,send)
        with TestClient(loopback,base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'}) as client:
            self.assertEqual(client.get('/api/catalog/coverage').status_code,401)
            self.assertEqual(client.post('/api/local-owner/bootstrap',json={'bootstrap':app.state.owner_sessions.issue_bootstrap()}).status_code,200)
            result=client.get('/api/catalog/coverage');self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['total'],18)
            app.state.owner_sessions.principal=replace(principal,catalog_admin=False)
            self.assertEqual(client.get('/api/catalog/coverage').status_code,403)
        self.assertEqual(self.f.calls,[])

    def test_scope_fingerprint_ignores_inactive_inventory_but_pins_active_semantics(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'owner.bin';store=SemanticCatalogStore(Path(folder)/'semantic-catalog',self.snapshot)
            with patch.object(owner_runtime,'config_path',return_value=path),\
                 patch.object(owner_enrollment,'restricted_snapshot',return_value=self.snapshot) as restricted:
                first=owner_enrollment.authorization_fingerprint()
                # Native budget calls this while SQL admission owns this lock.
                # Re-entering SemanticCatalogStore.current would deadlock.
                with store.transaction(),patch.object(SemanticCatalogStore,'current',side_effect=AssertionError('NO_NESTED_CATALOG_LOCK')):
                    self.assertEqual(first,owner_enrollment.authorization_fingerprint())
                store.path.write_text(store.path.read_text(encoding='utf-8')+'\n',encoding='utf-8')
                restricted.return_value=replace(self.snapshot,pending_entities={'synthetic':{'enabled':False}},
                    entity_codes={**dict(self.snapshot.entity_codes),'inactive':999})
                self.assertEqual(first,owner_enrollment.authorization_fingerprint())
                sources=plain(self.snapshot.sources)
                sources['lead']['column_metadata']['StateCode']['data_type']='smallint'
                restricted.return_value=replace(self.snapshot,sources=sources)
                self.assertNotEqual(first,owner_enrollment.authorization_fingerprint())
                sources=plain(self.snapshot.sources);sources['lead']['option_values']['StateCode']['values'][0]['label']='SYNTHETIC_CHANGED_MEANING'
                restricted.return_value=replace(self.snapshot,sources=sources)
                self.assertNotEqual(first,owner_enrollment.authorization_fingerprint())

    def test_cached_connection_cannot_survive_dsn_mutation_or_expiry(self):
        from app.core.config import Settings
        now=datetime.now(timezone.utc);budget=Mock();raw=Mock()
        settings=Settings(_env_file=None,sql_driver='synthetic-driver',sql_agent_readonly_dsn='SYNTHETIC_DSN',sql_agent_timeout=15)
        client=owner_runtime.OwnerReadOnlyClient(settings,now+timedelta(minutes=1),budget=budget,clock=lambda:now)
        client._cached_connection=raw
        with patch('pyodbc.connect',side_effect=AssertionError('NO_NATIVE_CONNECT')) as connect:
            lease=client._connect();lease.close();budget.inspect.assert_called_once()
            client._settings.sql_agent_readonly_dsn='SYNTHETIC_OTHER_DSN'
            with self.assertRaisesRegex(PermissionError,'APPROVED_CONNECTION_CHANGED'):client._connect()
            client._settings.sql_agent_readonly_dsn='SYNTHETIC_DSN';client._clock=lambda:now+timedelta(hours=1)
            with self.assertRaisesRegex(PermissionError,'AUTHORIZATION_EXPIRED'):client._connect()
            connect.assert_not_called()


if __name__=='__main__':unittest.main()
