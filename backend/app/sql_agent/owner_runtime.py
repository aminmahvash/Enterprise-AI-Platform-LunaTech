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
    def __init__(self, settings, expires_at, *, clock=None):
        super().__init__(settings)
        self._expires_at=expires_at
        self._clock=clock or (lambda:datetime.now(timezone.utc))
        self._read_lock=Lock()
        self._read_calls=0

    def _authorized(self):
        if self._clock()>=self._expires_at:raise PermissionError('AUTHORIZATION_EXPIRED')

    def _connect(self):
        self._authorized()
        connection=super()._connect()
        try:self._authorized()
        except Exception:
            connection.close()
            raise
        return connection

    def exec_readonly(self,*args,**kwargs):
        self._authorized()
        with self._read_lock:self._read_calls+=1
        return super().exec_readonly(*args,**kwargs)

    def metrics(self):
        with self._read_lock:return {'business_sql_calls':self._read_calls}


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
    folder=Path(os.environ['LOCALAPPDATA'])/'LunaTech'/'sql-agent-owner-pilot'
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
                    and state.get('consent_given') and urlsplit(profile.get('base_url','')).hostname=='api.groq.com'):
                matches.append((pair,profile))
    if len(matches)!=1:raise ValueError('EXISTING_GROQ_PROFILE_NOT_UNIQUE')
    pair,profile=matches[0]
    if profile.get('model')!='openai/gpt-oss-120b':raise ValueError('EXISTING_MODEL_CHANGED')
    if not profile.get('api_key'):raise ValueError('EXISTING_PROVIDER_CREDENTIAL_MISSING')
    return pair,profile


def load_config():
    from app.services.cloud_connection import _crypt
    path=config_path()
    if not path.exists():raise ValueError('LOCAL_OWNER_SETUP_REQUIRED')
    config=json.loads(_crypt(path.read_bytes(),decrypt=True))
    if config.get('owner_sid')!=owner_sid():raise ValueError('WRONG_LAUNCHER_OWNER')
    return config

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


def setup_config(until):
    from app.core.config import get_settings
    from app.services.cloud_connection import _crypt
    from app.sql.client import SqlAgentReadOnlyClient
    now=datetime.now(timezone.utc);expiry=datetime.fromisoformat(until.replace('Z','+00:00'))
    if expiry.tzinfo is None or not now<expiry<=now+timedelta(hours=4):raise ValueError('INVALID_AUTHORIZATION_WINDOW')
    path=config_path();sid=owner_sid()
    previous=load_config() if path.exists() else None
    settings=get_settings();pair,profile=existing_profile(settings)
    connection=SqlAgentReadOnlyClient(settings)._connect();connection.close()
    path.parent.mkdir(parents=True,exist_ok=True)
    acl=subprocess.run(['icacls',str(path.parent),'/inheritance:r','/grant:r',f'*{sid}:(OI)(CI)F',
        '*S-1-5-18:(OI)(CI)F','*S-1-5-32-544:(OI)(CI)F'],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if acl.returncode:raise ValueError('PRIVATE_CONFIG_ACL_FAILED')
    config={'owner_sid':sid,'profile_owner':pair,'profile_id':profile['id'],
        'profile_hash':fingerprint(json.dumps(profile,sort_keys=True)),
        'dsn_hash':fingerprint(settings.sql_agent_readonly_dsn),'scope_hash':scope_fingerprint(),
        'authorized_until':expiry.astimezone(timezone.utc).isoformat()}
    if previous and any(config[k]!=previous.get(k) for k in ('owner_sid','profile_owner','profile_id','profile_hash','dsn_hash','scope_hash')):
        raise ValueError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    path.write_bytes(_crypt(json.dumps(config).encode(),decrypt=False))
    return config


def build_runtime(port=18001):
    from app.core.config import get_settings
    from app.core.auth import Principal
    from app.sql_agent.catalog import get_active_sources, PersonalSqlGrant, with_approved_contracts
    from app.sql.client import SqlAgentReadOnlyClient
    from app.sql_agent.executor import SqlExecutor
    from app.sql_agent.agent import SqlAgent
    from app.services.hybrid_router import HybridRouter
    from app.services.chat_service import ChatService
    from app.sql_agent.owner_session import create_session_app
    config=load_config();settings=get_settings().model_copy(deep=True)
    expiry=datetime.fromisoformat(config['authorized_until'])
    sql_authorized=datetime.now(timezone.utc)<expiry
    pair,profile=existing_profile(settings)
    if (pair!=config['profile_owner'] or fingerprint(json.dumps(profile,sort_keys=True))!=config['profile_hash']
            or fingerprint(settings.sql_agent_readonly_dsn)!=config['dsn_hash'] or scope_fingerprint()!=config['scope_hash']):
        raise ValueError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    sql=OwnerReadOnlyClient(settings,expiry)
    if sql_authorized:
        connection=sql._connect();connection.close()
    snapshot=get_active_sources()
    grant=PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
        tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
        expiry,approved_contracts=('incident_customer_account','standalone_annotation','standalone_activitypointer','lead_qualifying_opportunity_link'))
    @dataclass(frozen=True)
    class LocalOwner(Principal):
        sql_grant: object = None
        week_start: int = 5
        catalog_questions: bool = True
        general_chat_enabled: bool = True
        catalog_admin: bool = False
    principal=LocalOwner(*pair.split(':',1),'local_owner_session',grant,catalog_admin=catalog_admin_enabled(config))
    settings.sql_agent_cloud_schema_approved=True
    settings.sql_agent_max_rows=min(settings.sql_agent_max_rows,20)
    settings.sql_agent_log_path=str(config_path().parent/'metrics.jsonl')
    from app.services.model_registry import ModelRegistry
    from app.services.cloud_connection import CloudConnectionStore
    from app.sql_agent.owner_models import model_choices,public_models
    registry=ModelRegistry(settings)
    state=CloudConnectionStore(settings)._read_state(principal)
    profiles,model_notice=model_choices(settings,profile,state.get('profiles',[]) if state.get('consent_given') else [],registry)
    local_names=[p['model'] for p in profiles if p['provider']=='local']
    settings.pilot_allowed_models=','.join(sorted(set(settings.pilot_allowed_model_set)|set(local_names)))
    router=HybridRouter(settings)
    def unavailable(*a,**k):raise ValueError('OUTSIDE_LOCAL_OWNER_SCOPE')
    service=ChatService(None,SimpleNamespace(list=lambda:[]),router,unavailable,unavailable)
    service._settings=settings
    from app.sql_agent.owner_provider import OwnerProviderFactory
    # The former five-call ceiling belonged to the demonstration, not normal
    # owner use. Existing per-request generation/repair/capacity limits remain.
    prompt_snapshot=replace(snapshot,access_grant=grant)
    if sql_authorized:prompt_snapshot=with_approved_contracts(prompt_snapshot)
    from app.sql_agent.semantic_catalog import SemanticCatalogStore
    from app.sql_agent.catalog_metadata import CatalogMetadataReader
    semantic_store=None
    if sql_authorized:
        semantic_store=SemanticCatalogStore(config_path().parent/'semantic-catalog',prompt_snapshot,
            reader=CatalogMetadataReader(prompt_snapshot,sql,settings))
        service._semantic_catalog_store=semantic_store
        prompt_snapshot=semantic_store.apply(prompt_snapshot)
    provider_policy=OwnerProviderFactory(settings,profile,max_calls=None,catalog_snapshot=prompt_snapshot,profiles=profiles[1:],conversational=True)
    service._sql_agent_service=SqlAgent(settings,router=router,executor=SqlExecutor(settings,client=sql),profile_factory=provider_policy)
    container=SimpleNamespace(chat_service=service,model_registry=SimpleNamespace(list=lambda:public_models(profiles)),
        owner_profiles=profiles,owner_model_notice=model_notice,
        semantic_catalog_store=semantic_store,catalog_admin_pair=principal.pair_key() if principal.catalog_admin else None,
        sql_readonly_verified=sql_authorized,
        local_metrics=lambda:{**provider_policy.metrics(),**sql.metrics()})
    # HTTP authentication is distinct from permission to execute SQL. The SQL
    # grant/client retain the original fixed deadline even after relaunch.
    session_expiry=datetime.now(timezone.utc)+timedelta(hours=4)
    app=create_session_app(settings,principal,container,profile,expires_at=session_expiry,port=port,dist=ROOT/'frontend/dist-owner-pilot')
    return app
