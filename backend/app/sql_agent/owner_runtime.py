"""Owner-local configuration: Windows DPAPI, pinned existing SQL/profile scope."""
import ctypes
from ctypes import wintypes as w
from dataclasses import dataclass, replace
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from threading import Lock
from app.sql.client import SqlAgentReadOnlyClient

ROOT = Path(__file__).resolve().parents[3]


class OwnerReadOnlyClient(SqlAgentReadOnlyClient):
    def __init__(self, settings, expires_at, *, clock=None, budget=None, actor='runtime'):
        settings=settings.model_copy(deep=True)
        if type(settings.sql_agent_timeout) is not int or settings.sql_agent_timeout<=0:
            raise ValueError('INVALID_SQL_TIMEOUT')
        settings.sql_agent_timeout=min(settings.sql_agent_timeout,15)
        settings.sql_connect_timeout=min(settings.sql_connect_timeout,15)
        super().__init__(settings)
        self._expires_at=expires_at
        self._clock=clock or (lambda:datetime.now(timezone.utc))
        self._read_lock=Lock()
        self._read_calls=0
        self.budget,self.actor=budget,actor
        self._connection_lock=Lock()
        self._cached_connection=None
        self._approved_dsn_fingerprint=hashlib.sha256(settings.sql_agent_readonly_dsn.encode()).hexdigest()

    def _prepare_execution_connection(self, connection):
        from app.sql_agent.sql_budget import BudgetConnection,SqlBudgetDenied
        if self.budget is None:raise SqlBudgetDenied('PERSISTENT_SQL_BUDGET_REQUIRED')
        return BudgetConnection(connection,self.budget,actor=self.actor)

    def _authorized(self):
        if self._expires_at is not None and self._clock()>=self._expires_at:raise PermissionError('AUTHORIZATION_EXPIRED')
        if hashlib.sha256(self._settings.sql_agent_readonly_dsn.encode()).hexdigest()!=self._approved_dsn_fingerprint:
            raise PermissionError('APPROVED_CONNECTION_CHANGED')

    def _connect(self):
        self._authorized()
        if self.budget is None:raise PermissionError('PERSISTENT_SQL_BUDGET_REQUIRED')
        self.budget.inspect()
        if not self._connection_lock.acquire(timeout=15):raise PermissionError('SQL_CONNECTION_BUSY')
        try:
            connection=self._cached_connection
            if connection is None:
                connection=super()._connect()
                if getattr(self.budget,'continuous',False) is True:
                    from app.sql.client import verify_owner_readonly_surface
                    from app.sql_agent.sql_budget import sql_category
                    with sql_category('preflight'):verify_owner_readonly_surface(connection)
                self._cached_connection=connection
            self._authorized()
        except Exception:
            if self._cached_connection is not None:
                self._cached_connection.close();self._cached_connection=None
            elif 'connection' in locals() and connection is not None:connection.close()
            self._connection_lock.release()
            raise
        client=self
        class Lease:
            closed=False
            def __getattr__(self,name):return getattr(connection,name)
            @property
            def timeout(self):return connection.timeout
            @timeout.setter
            def timeout(self,value):connection.timeout=value
            def close(self):
                if self.closed:return
                self.closed=True
                try:
                    if not getattr(connection,'healthy',True):
                        connection.close();client._cached_connection=None
                finally:client._connection_lock.release()
        return Lease()

    def close(self):
        with self._connection_lock:
            if self._cached_connection is not None:
                self._cached_connection.close();self._cached_connection=None

    def data_ready(self):
        try:
            self._authorized()
            if self.budget is None:return False
            state=self.budget.inspect();phase=state['phase']
            if getattr(self.budget,'continuous',False) is True:return phase=='continuous'
            return phase in ('automatic','owner') and state[phase]<state['limits'][phase]
        except PermissionError:return False

    def exec_readonly(self,*args,**kwargs):
        self._authorized()
        if getattr(self.budget,'continuous',False) is True:self.budget.inspect()
        timeout=kwargs.get('timeout')
        if type(timeout) is not int or not 1<=timeout<=15:raise PermissionError('SQL_TIMEOUT_OUTSIDE_APPROVAL')
        with self._read_lock:self._read_calls+=1
        return super().exec_readonly(*args,**kwargs)

    def metrics(self):
        with self._read_lock:result={'business_sql_calls':self._read_calls}
        if self.budget is not None:
            try:
                state=self.budget.inspect()
                if getattr(self.budget,'continuous',False) is True:
                    result.update(sql_attempts=state['attempts'],sql_failed=len(state['failed_ids']),
                        sql_total=state['automatic'],sql_quota_enforced=False,authorization_mode='continuous')
                    return result
                result.update(sql_attempts=state['attempts'],sql_failed=len(state['failed_ids']),
                    sql_automatic=state['automatic'],sql_owner=state['owner'],sql_total=state['automatic']+state['owner'],
                    owner_reserve_remaining=state['limits']['owner']-state['owner'],sql_budget_phase=state['phase'])
            except PermissionError:result['sql_budget_status']='closed'
        return result


def owner_sid():
    if os.name != 'nt':raise ValueError('WINDOWS_OWNER_REQUIRED')
    adv=ctypes.WinDLL('advapi32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=w.HANDLE
    adv.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,ctypes.POINTER(w.HANDLE)]
    adv.GetTokenInformation.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD)]
    adv.ConvertSidToStringSidW.argtypes=[ctypes.c_void_p,ctypes.POINTER(w.LPWSTR)]
    kernel.CloseHandle.argtypes=[w.HANDLE];kernel.LocalFree.argtypes=[ctypes.c_void_p]
    handle=w.HANDLE();size=w.DWORD()
    if not adv.OpenProcessToken(kernel.GetCurrentProcess(),8,ctypes.byref(handle)):raise ValueError('OWNER_IDENTITY_UNAVAILABLE')
    try:
        adv.GetTokenInformation(handle,1,None,0,ctypes.byref(size))
        buf=ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(handle,1,buf,size,ctypes.byref(size)):raise ValueError('OWNER_IDENTITY_UNAVAILABLE')
        sid=ctypes.cast(buf,ctypes.POINTER(ctypes.c_void_p))[0];text=w.LPWSTR()
        if not adv.ConvertSidToStringSidW(sid,ctypes.byref(text)):raise ValueError('OWNER_IDENTITY_UNAVAILABLE')
        try:return text.value
        finally:kernel.LocalFree(ctypes.cast(text,ctypes.c_void_p))
    finally:kernel.CloseHandle(handle)


def config_path():
    configured=os.environ.get('LUNATECH_OWNER_STATE_DIR')
    folder=Path(configured) if configured else Path(os.environ['LOCALAPPDATA'])/'LunaTech'/'sql-agent-owner-pilot'
    if not folder.is_absolute():raise ValueError('CONFIG_MUST_BE_ABSOLUTE')
    if folder.resolve().is_relative_to(ROOT):raise ValueError('CONFIG_MUST_BE_OUTSIDE_GIT')
    return folder/'owner.bin'


def fingerprint(value):return hashlib.sha256(value.encode()).hexdigest()


def scope_fingerprint():
    parts=[]
    for name in ('schema_catalog.json','sql_sources_config.json'):
        path=ROOT/'backend/app'/name
        parts.append(path.read_bytes() if path.exists() else b'ABSENT:'+name.encode())
    return hashlib.sha256(b''.join(parts)).hexdigest()


def existing_profile(settings):
    from app.services.cloud_connection import CloudConnectionStore, _crypt
    if os.environ.get('LUNATECH_OWNER_STATE_DIR'):
        config=load_config()
        if 'isolated_profile' in config:
            profile=config['isolated_profile']
            from urllib.parse import urlsplit
            url=urlsplit(profile.get('base_url',''))
            valid_custom=(profile.get('provider')=='custom' and profile.get('model')=='openai/gpt-oss-120b' and url.hostname=='api.groq.com')
            valid_gemini=(profile.get('provider')=='gemini' and profile.get('model') in ('gemini-3.5-flash-lite','gemini-3.5-flash')
                          and (url.hostname in ('generativelanguage.googleapis.com','') or not profile.get('base_url')))
            if (config.get('isolated_port')!=18004 or (not valid_custom and not valid_gemini)
                    or not profile.get('api_key')):
                raise ValueError('EXISTING_APPROVED_CLOUD_ENDPOINT_REQUIRED')
            return config['profile_owner'],dict(profile)
    store=CloudConnectionStore(settings);matches=[]
    # These are the existing, previously approved profile owners. Never accept
    # a caller-supplied identity or invent/copy credentials into another owner.
    for pair in ('dev_stub_pilot_user:dev_stub_pilot_org','personal_sql_operator:LunaGroup_MSCRM','local_sql_test_operator:LunaGroup_MSCRM'):
        path=store.root/(fingerprint(pair)+'.bin')
        if not path.exists():continue
        state=json.loads(_crypt(path.read_bytes(),decrypt=True))
        for profile in state.get('profiles',[]):
            from urllib.parse import urlsplit
            if (profile.get('id')==state.get('active_profile_id') and profile.get('enabled',True)
                    and state.get('consent_given') and (urlsplit(profile.get('base_url','')).hostname=='api.groq.com'
                        or profile.get('provider')=='gemini' and profile.get('model') in ('gemini-3.5-flash-lite','gemini-3.5-flash')
                        and (urlsplit(profile.get('base_url','')).hostname in ('generativelanguage.googleapis.com','') or not profile.get('base_url')))):
                matches.append((pair,profile))
    if len(matches)!=1:raise ValueError('EXISTING_GROQ_PROFILE_NOT_UNIQUE')
    pair,profile=matches[0]
    if profile.get('model')=='gemini-3.8-flash': profile['model']='gemini-3.5-flash-lite'
    models=('gemini-3.5-flash-lite','gemini-3.5-flash') if profile.get('provider')=='gemini' else ('openai/gpt-oss-120b',)
    if profile.get('model') not in models:raise ValueError('EXISTING_MODEL_CHANGED')
    if not profile.get('api_key'):raise ValueError('EXISTING_PROVIDER_CREDENTIAL_MISSING')
    return pair,profile


def load_root_config():
    from app.services.cloud_connection import _crypt
    path=config_path()
    if not path.exists():raise ValueError('LOCAL_OWNER_SETUP_REQUIRED')
    config=json.loads(_crypt(path.read_bytes(),decrypt=True))
    if config.get('owner_sid')!=owner_sid():raise ValueError('WRONG_LAUNCHER_OWNER')
    return config


def load_config():
    from app.sql_agent.owner_scope_reapproval import effective_config
    return effective_config(load_root_config(), config_path())


def enable_catalog_admin():
    """Explicit local owner action; no SQL permission or connection change."""
    from app.services.cloud_connection import _crypt
    config=load_config()
    path=config_path().parent/'catalog-admin.bin'
    value=dict(schema_version=1,owner_sid=config['owner_sid'],profile_owner=config['profile_owner'],role='catalog_admin')
    path.write_bytes(_crypt(json.dumps(value).encode(),decrypt=False))

def catalog_admin_enabled(config):
    from app.services.cloud_connection import _crypt
    if (not isinstance(config,dict) or not isinstance(config.get('owner_sid'),str)
            or not config['owner_sid'].startswith('S-1-') or not isinstance(config.get('profile_owner'),str)):
        return False
    path=config_path().parent/'catalog-admin.bin'
    if not path.exists():return False
    try:value=json.loads(_crypt(path.read_bytes(),decrypt=True))
    except Exception:return False
    return value==dict(schema_version=1,owner_sid=config['owner_sid'],profile_owner=config['profile_owner'],role='catalog_admin')


def setup_config(until=None, *, review=None, confirmation=None, keep_client=False):
    from app.sql_agent.owner_enrollment import enroll
    return enroll(until,review,confirmation,keep_client=keep_client)


def authorization_end(config):
    """Compatibility deadline for existing grant/session interfaces, not a pilot.

    Continuous config stores end=null and is checked for revocation at every
    native send. Legacy deadlines retain their original meaning and history.
    """
    if config.get('schema_version')==3:
        if config.get('mode')!='continuous' or config.get('enabled') is not True:
            raise PermissionError('OWNER_ACCESS_REVOKED')
        return datetime.max.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(config['authorized_until'])


def build_runtime(port=18001, *, preflight_client=None, owns_client=True):
    # An explicitly owned verified client can outlive an HTTP app restart.
    # Its physical connection, authorization deadline and durable quota remain.
    if not owns_client and preflight_client is None:raise ValueError('VERIFIED_CLIENT_OWNER_REQUIRED')
    from app.core.config import OWNER_SQL_MAX_ROWS, get_settings
    from app.core.auth import Principal
    from app.sql_agent.catalog import get_active_sources, PersonalSqlGrant, with_approved_contracts
    from app.sql.client import SqlAgentReadOnlyClient
    from app.sql_agent.executor import SqlExecutor
    from app.sql_agent.agent import SqlAgent
    from app.services.hybrid_router import HybridRouter
    from app.services.chat_service import ChatService
    from app.sql_agent.owner_session import create_session_app
    config=load_config();settings=get_settings().model_copy(deep=True)
    if config.get('isolated_port') is not None and config['isolated_port']!=port:
        raise PermissionError('ISOLATED_OWNER_PORT_MISMATCH')
    from app.sql_agent.acceptance_budget import activate_runtime
    activate_runtime(port,ROOT)
    continuous=config.get('schema_version')==3
    expiry=authorization_end(config)
    sql_authorized=datetime.now(timezone.utc)<expiry
    pair,profile=existing_profile(settings)
    from app.sql_agent.owner_enrollment import authorization_fingerprint,registered_budget,restricted_snapshot,CONTRACTS
    pinned_scope=authorization_fingerprint() if config.get('schema_version') in (2,3) else scope_fingerprint()
    if (pair!=config['profile_owner'] or fingerprint(json.dumps(profile,sort_keys=True))!=config['profile_hash']
            or fingerprint(settings.sql_agent_readonly_dsn)!=config['dsn_hash'] or pinned_scope!=config['scope_hash']):
        raise ValueError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    if sql_authorized and config.get('schema_version') not in (2,3):raise PermissionError('EXPLICIT_ENROLLMENT_REQUIRED')
    budget=registered_budget(config) if sql_authorized else None
    build=None;diagnostics=None
    if continuous:
        from app.sql_agent.owner_diagnostics import TraceSink,loaded_identity
        from app.sql_agent.trace import configure_owner_sink
        from app.sql_agent.owner_enrollment import protect_folder
        build=loaded_identity(ROOT)
        protect_folder(config_path().parent/('trace-'+str(port)))
        diagnostics=TraceSink(config_path().parent/('trace-'+str(port)),config['trace_key'],restricted_snapshot(),build['build_id'],model=profile['model'])
        diagnostics.authorization_check=lambda:__import__('app.sql_agent.owner_enrollment',fromlist=['check_continuous']).check_continuous(config)
        configure_owner_sink(diagnostics)
    if preflight_client is not None:
        if (not sql_authorized or not isinstance(preflight_client,OwnerReadOnlyClient) or
                preflight_client.budget.enrollment_id!=config['enrollment_id'] or preflight_client._expires_at!=(None if continuous else expiry)):
            raise PermissionError('VERIFIED_PREFLIGHT_CLIENT_MISMATCH')
        sql=preflight_client
    else:sql=OwnerReadOnlyClient(settings,None if continuous else expiry,budget=budget)
    if sql_authorized:
        connection=sql._connect();connection.close()
    snapshot=restricted_snapshot() if sql_authorized else get_active_sources()
    grant=PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
        tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
        expiry,approved_contracts=CONTRACTS if sql_authorized else ())
    @dataclass(frozen=True)
    class LocalOwner(Principal):
        sql_grant: object = None
        week_start: int = 5
        catalog_questions: bool = True
        general_chat_enabled: bool = True
        catalog_admin: bool = False
    principal=LocalOwner(*pair.split(':',1),'local_owner_session',grant,catalog_admin=catalog_admin_enabled(config))
    settings.sql_agent_cloud_schema_approved=True
    settings.sql_agent_max_rows=min(settings.sql_agent_max_rows, OWNER_SQL_MAX_ROWS)
    settings.sql_agent_log_path=str(config_path().parent/'metrics.jsonl')
    from app.services.model_registry import ModelRegistry
    from app.services.cloud_connection import CloudConnectionStore
    from app.sql_agent.owner_models import model_choices,public_models
    registry=ModelRegistry(settings)
    state=CloudConnectionStore(settings)._read_state(principal)
    profiles,model_notice=model_choices(settings,profile,state.get('profiles',[]) if state.get('consent_given') else [],registry)
    if port == 18004:
        from app.providers.extra_openai import extra_profiles
        from app.sql_agent.owner_models import is_forbidden_model

        profiles.extend(item for item in extra_profiles() if not is_forbidden_model(item['model']))
    if diagnostics is not None:diagnostics.tags.update(p['model'] for p in profiles)
    local_names=[p['model'] for p in profiles if p['provider']=='local']
    settings.pilot_allowed_models=','.join(sorted(set(settings.pilot_allowed_model_set)|set(local_names)))
    router=HybridRouter(settings)
    def unavailable(*a,**k):raise ValueError('OUTSIDE_LOCAL_OWNER_SCOPE')
    service=ChatService(None,SimpleNamespace(list=lambda:[]),router,unavailable,unavailable)
    service._settings=settings
    if sql_authorized:service._owner_snapshot_loader=restricted_snapshot
    settings.sql_agent_timeout=min(settings.sql_agent_timeout,15)
    from app.sql_agent.owner_provider import OwnerProviderFactory
    # The former five-call ceiling belonged to the demonstration, not normal
    # owner use. Existing per-request generation/repair/capacity limits remain.
    prompt_snapshot=replace(snapshot,access_grant=grant,catalog_llm=config.get('cloud_policy')=='catalog_llm_record_v1')
    if sql_authorized:prompt_snapshot=with_approved_contracts(prompt_snapshot)
    from app.sql_agent.semantic_catalog import SemanticCatalogStore
    from app.sql_agent.catalog_metadata import CatalogMetadataReader
    semantic_store=None
    if sql_authorized:
        semantic_store=SemanticCatalogStore(config_path().parent/'semantic-catalog',prompt_snapshot,
            reader=CatalogMetadataReader(prompt_snapshot,sql,settings))
        service._semantic_catalog_store=semantic_store
        prompt_snapshot=semantic_store.apply(prompt_snapshot)
    default_profile=profiles[0] if profiles else profile
    if port == 18004:
        default_profile = next((item for item in profiles if item['provider']=='gemini'
                                and item['model']=='gemini-3.5-flash-lite'), profile)
    provider_policy=OwnerProviderFactory(settings,default_profile,max_calls=None,catalog_snapshot=prompt_snapshot,profiles=profiles,conversational=True,
        authorization_check=(lambda:__import__('app.sql_agent.owner_enrollment',fromlist=['check_continuous']).check_continuous(config)) if continuous else None,
        catalog_llm=config.get('cloud_policy')=='catalog_llm_record_v1',selected_model_only=port==18004)
    service._sql_agent_service=SqlAgent(settings,router=router,executor=SqlExecutor(settings,client=sql),profile_factory=provider_policy)
    container=SimpleNamespace(chat_service=service,model_registry=SimpleNamespace(list=lambda:public_models(profiles)),
        owner_profiles=profiles,owner_model_notice=model_notice,
        semantic_catalog_store=semantic_store,catalog_admin_pair=principal.pair_key() if principal.catalog_admin else None,
        sql_readonly_verified=sql_authorized,
        sql_data_ready=sql.data_ready,
        catalog_frozen=sql_authorized,
        local_metrics=lambda:{**provider_policy.metrics(),**sql.metrics()})
    container.owner_build=build;container.owner_trace=diagnostics
    if port == 18004:
        container.owner_default_profile = default_profile
    # HTTP authentication is distinct from permission to execute SQL. The SQL
    # grant/client retain the original fixed deadline even after relaunch.
    session_expiry=expiry if continuous else datetime.now(timezone.utc)+timedelta(hours=4)
    container.owner_access_check=(lambda:__import__('app.sql_agent.owner_enrollment',fromlist=['check_continuous']).check_continuous(config)) if continuous else None
    session_options = {}
    if port == 18004 and getattr(settings, 'text2sql_enabled', False):
        def configure_text2sql(app):
            from app.text2sql.ledger import WIRE_MISSION
            from app.text2sql.live import install_live

            state_folder = config_path().parent
            budget_folder = state_folder.with_name(f"{state_folder.name}-{WIRE_MISSION}")
            return install_live(app, settings, port=port, principal=principal, snapshot=snapshot,
                                sql=sql, provider_policy=provider_policy,
                                authorization_check=container.owner_access_check,
                                budget_folder=budget_folder, chat_service=service)

        session_options["configure_text2sql"] = configure_text2sql
    app=create_session_app(settings,principal,container,profile,expires_at=session_expiry,port=port,
                           dist=ROOT/'frontend/dist-owner-pilot',continuous=continuous,**session_options)
    app.state.owner_build=build;app.state.owner_trace=diagnostics
    app.state.owner_provider=dict(provider=profile['provider'],model=profile['model'])
    app.state.owner_metrics=container.local_metrics
    if owns_client:app.add_event_handler('shutdown',sql.close)
    return app
