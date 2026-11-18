"""Explicit reviewed enrollment helpers for owner_runtime's official setup.

The review is metadata, not a grant. Only the formal setup can write owner.bin
after consent, durable quota creation and verified native SQL preflight.
"""
from dataclasses import replace
from datetime import datetime, timezone, timedelta
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from app.sql_agent.sql_budget import BudgetStore, SqlBudget, SqlBudgetDenied, ENROLLMENT_LIMITS, approved_limits

BASELINE = Path(__file__).with_name('owner_scope_baseline.v1.json')
CONTRACTS = ('incident_customer_account','standalone_annotation')


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def review_budget_limits(document):
    value = document.get('limits') if isinstance(document, dict) else None
    if not isinstance(value, dict):
        raise SqlBudgetDenied('SQL_BUDGET_POLICY_UNSUPPORTED')
    return approved_limits({key: value.get(key) for key in ('automatic', 'owner', 'total')})


def read_private_acl(path):
    """Read actual ACE SIDs; SDDL aliases can represent the same owner SID."""
    if os.name != 'nt':raise PermissionError('WINDOWS_OWNER_REQUIRED')
    adv=ctypes.WinDLL('advapi32',use_last_error=True)
    adv.GetFileSecurityW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]
    adv.GetSecurityDescriptorControl.argtypes=[ctypes.c_void_p,ctypes.POINTER(wintypes.WORD),ctypes.POINTER(wintypes.DWORD)]
    adv.GetSecurityDescriptorDacl.argtypes=[ctypes.c_void_p,ctypes.POINTER(wintypes.BOOL),ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.BOOL)]
    adv.GetAclInformation.argtypes=[ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.c_int]
    adv.GetAce.argtypes=[ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(ctypes.c_void_p)]
    adv.ConvertSidToStringSidW.argtypes=[ctypes.c_void_p,ctypes.POINTER(wintypes.LPWSTR)]
    kernel=ctypes.WinDLL('kernel32');kernel.LocalFree.argtypes=[ctypes.c_void_p]
    size=wintypes.DWORD();adv.GetFileSecurityW(str(path),4,None,0,ctypes.byref(size))
    if not size.value:raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
    descriptor=ctypes.create_string_buffer(size.value)
    if not adv.GetFileSecurityW(str(path),4,descriptor,size,ctypes.byref(size)):
        raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
    control=wintypes.WORD();revision=wintypes.DWORD()
    present=wintypes.BOOL();defaulted=wintypes.BOOL();acl=ctypes.c_void_p()
    if (not adv.GetSecurityDescriptorControl(descriptor,ctypes.byref(control),ctypes.byref(revision)) or
            not adv.GetSecurityDescriptorDacl(descriptor,ctypes.byref(present),ctypes.byref(acl),ctypes.byref(defaulted)) or
            not present.value or not acl.value):
        raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
    class AclSize(ctypes.Structure):
        _fields_=[('count',wintypes.DWORD),('in_use',wintypes.DWORD),('free',wintypes.DWORD)]
    size_info=AclSize()
    if not adv.GetAclInformation(acl,ctypes.byref(size_info),ctypes.sizeof(size_info),2):
        raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
    entries=[]
    for index in range(size_info.count):
        ace=ctypes.c_void_p()
        if not adv.GetAce(acl,index,ctypes.byref(ace)):
            raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
        kind=ctypes.cast(ace,ctypes.POINTER(wintypes.BYTE))[0]
        if kind not in (0,1):raise PermissionError('PRIVATE_CONFIG_ACL_FORM_UNSUPPORTED')
        sid=wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(ctypes.c_void_p(ace.value+8),ctypes.byref(sid)):
            raise PermissionError('PRIVATE_CONFIG_ACL_UNAVAILABLE')
        try:entries.append((kind,sid.value))
        finally:kernel.LocalFree(ctypes.cast(sid,ctypes.c_void_p))
    return bool(control.value & 0x1000),entries


def private_acl(path):
    from app.sql_agent.owner_runtime import owner_sid
    protected,entries=read_private_acl(path)
    allowed={owner_sid(),'S-1-5-18','S-1-5-32-544'}
    if not protected or not entries:raise PermissionError('PRIVATE_CONFIG_ACL_NOT_PROTECTED')
    if any(kind not in (0,1) or kind==0 and sid not in allowed for kind,sid in entries):
        raise PermissionError('PRIVATE_CONFIG_ACL_TOO_BROAD')


def protect_folder(path):
    from app.sql_agent.owner_runtime import owner_sid
    path.mkdir(parents=True,exist_ok=True)
    sid=owner_sid()
    result=subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r',f'*{sid}:(OI)(CI)F',
        '*S-1-5-18:(OI)(CI)F','*S-1-5-32-544:(OI)(CI)F'],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:raise PermissionError('PRIVATE_CONFIG_ACL_FAILED')
    private_acl(path)


def restricted_snapshot():
    from app.sql_agent.catalog import get_active_sources
    from app.sql_agent.owner_runtime import config_path
    baseline_path=(config_path().parent/'scope-baseline.json'
                   if os.environ.get('LUNATECH_OWNER_STATE_DIR') else BASELINE)
    snapshot=get_active_sources();baseline=json.loads(baseline_path.read_text(encoding='utf-8'))
    if (config_path().parent/'scope-approval.bin').exists():
        from app.sql_agent.owner_scope_reapproval import approved_snapshot
        return approved_snapshot(snapshot, baseline, _restricted_snapshot)
    return _restricted_snapshot(snapshot, baseline)


def _restricted_snapshot(snapshot, baseline):
    from app.sql_agent.catalog import load_catalog, CatalogConfigError
    permitted=baseline['sources']
    if set(snapshot.sources)-set(permitted)-{'activitypointer'}:
        raise CatalogConfigError('OWNER_SCOPE_SOURCE_NOT_PREVIOUSLY_APPROVED')
    sources={}
    for key,spec in snapshot.sources.items():
        if key=='activitypointer' and not snapshot.owner_decisions.get('bound_activity_read_v1'):continue
        prior=permitted[key]
        if (spec['schema']!=prior['schema'] or spec['physical_name']!=prior['physical_name'] or
                not set(spec['columns'])<=set(prior['columns'])):
            raise CatalogConfigError('OWNER_SCOPE_COLUMN_NOT_PREVIOUSLY_APPROVED')
        sources[key]=spec
    if set(sources)!=set(permitted):raise CatalogConfigError('OWNER_APPROVED_SOURCE_MISSING')
    edges=[]
    current_relationships=load_catalog()['relationships']
    for edge in baseline['relationships']:
        current=next((r for r in current_relationships if r['name']==edge['name']),None)
        if current is None or any(current.get(k)!=v for k,v in edge.items() if k!='pilot_enabled'):
            raise CatalogConfigError('OWNER_RELATIONSHIP_CHANGED')
        edges.append(dict(edge,pilot_enabled=True))
    return replace(snapshot,sources=sources,relationships=tuple(edges))


def authorization_fingerprint(*, snapshot=None):
    from app.sql_agent.owner_runtime import config_path
    from app.sql_agent.semantic_catalog import validate,plain
    semantic=config_path().parent/'semantic-catalog/semantic-catalog.json'
    if not semantic.is_file():raise PermissionError('REVIEWED_SEMANTIC_CATALOG_REQUIRED')
    base=restricted_snapshot() if snapshot is None else snapshot
    # The store publishes by atomic replace. Read/validate that immutable file
    # without acquiring its lock: SQL admission may already hold that lock
    # when the native budget checks the authorization fingerprint.
    try:
        state=json.loads(semantic.read_text(encoding='utf-8'))
        if (set(state)!={'schema_version','generation','epoch','active','versions','drafts','audit'} or
                state['schema_version']!=1 or type(state['epoch']) is not int or type(state['generation']) is not int):
            raise ValueError()
        document=state['versions'][state['active']]
        if digest(document)!=state['active']:raise ValueError()
        validate(document,base)
    except (ValueError,TypeError,KeyError,OSError):
        raise PermissionError('REVIEWED_SEMANTIC_CATALOG_INVALID') from None
    # Pending inventory, metadata extraction times, drafts and source-code
    # bytes are trace evidence, not permission to read data. Scope-bearing
    # mappings, types, enums and business semantics remain pinned. Connection
    # and provider identity are separately pinned by review/runtime setup.
    fields=('schema','physical_name','columns','id_column','column_metadata',
            'option_values','semantic','semantic_catalog')
    policy_fields=('enabled','source','columns','list_fields','detail_fields','relationships','policy','option_values','column_metadata')
    return digest(dict(contract='owner_ceiling_and_active_policy_v1',
        sources={key:{field:plain(spec[field]) for field in fields if field in spec}
                 for key,spec in base.sources.items()},
        active_policy={key:plain(document[key]) for key in policy_fields},
        relationships=plain(base.relationships),entity_codes={k:v for k,v in base.entity_codes.items() if k in base.sources},
        contracts=list(CONTRACTS),
        cloud_policy='existing_minimal_payload_no_crm'))


def review_document(settings=None, *, allow_policy_update=False):
    from app.sql_agent import owner_runtime as runtime
    from app.core.config import get_settings
    from app.sql_agent.semantic_catalog import SemanticCatalogStore,plain
    settings=settings or get_settings();previous=runtime.load_config()
    pair,profile=runtime.existing_profile(settings)
    from urllib.parse import urlsplit
    endpoint=urlsplit(profile.get('base_url',''))
    approved=(endpoint.hostname=='api.groq.com' and profile.get('provider') in ('custom','openai')
        or endpoint.hostname=='generativelanguage.googleapis.com' and profile.get('provider')=='gemini'
        and profile.get('model') in ('gemini-3.5-flash-lite','gemini-3.5-flash'))
    if (endpoint.scheme!='https' or not approved or endpoint.username is not None or endpoint.password is not None):
        raise PermissionError('EXISTING_APPROVED_CLOUD_ENDPOINT_REQUIRED')
    pins=dict(owner_sid=runtime.owner_sid(),profile_owner=pair,profile_id=profile['id'],
        profile_hash=runtime.fingerprint(json.dumps(profile,sort_keys=True)),
        dsn_hash=runtime.fingerprint(settings.sql_agent_readonly_dsn))
    checked_pins=('owner_sid','profile_owner','dsn_hash') if allow_policy_update else pins
    if any(previous.get(k)!=pins[k] for k in checked_pins):
        raise PermissionError('EXISTING_CONNECTION_OR_PROVIDER_CHANGED')
    private_acl(runtime.config_path().parent)
    snapshot=replace(restricted_snapshot(),catalog_llm=allow_policy_update or previous.get('cloud_policy')=='catalog_llm_record_v1')
    store=SemanticCatalogStore(runtime.config_path().parent/'semantic-catalog',snapshot)
    effective=store.apply(snapshot)
    document=dict(version=1,account='lunatech_local_reader',database='LunaGroup_MSCRM',readonly=True,
        raw_catalog_hash=runtime.scope_fingerprint(),scope_hash=authorization_fingerprint(),
        sources={key:dict(schema=spec['schema'],physical_name=spec['physical_name'],columns=list(spec['columns']))
                 for key,spec in effective.sources.items()},relationships=plain(effective.relationships),
        chat_entities=list(effective.chat_entities),pending=plain(effective.pending_entities),
        provider=dict(host=endpoint.hostname,model=profile['model'],policy='catalog_llm_record_v1' if allow_policy_update else previous.get('cloud_policy','existing_minimal_payload_no_crm')),
        limits=dict(ENROLLMENT_LIMITS,statement_seconds=15,maximum_hours=4))
    return document,pins,settings


def write_review(path):
    from app.sql_agent.owner_runtime import ROOT
    path=Path(path).resolve()
    if path.is_relative_to(ROOT):raise ValueError('REVIEW_MUST_BE_OUTSIDE_GIT')
    document,_,_=review_document()
    value=dict(review=document,review_hash=digest(document))
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2);handle.write('\n')
    return value


def confirmation_for(review_hash):
    return 'ENROLL lunatech_local_reader LunaGroup_MSCRM '+review_hash


def enroll(until, review_path, confirmation, *, keep_client=False):
    from app.sql_agent import owner_runtime as runtime
    if not review_path or not isinstance(confirmation,str):
        raise PermissionError('EXPLICIT_ENROLLMENT_REVIEW_REQUIRED')
    supplied=json.loads(Path(review_path).read_text(encoding='utf-8'))
    if set(supplied)!={'review','review_hash'} or supplied['review_hash']!=digest(supplied['review']):
        raise PermissionError('INVALID_ENROLLMENT_REVIEW')
    if confirmation!=confirmation_for(supplied['review_hash']):
        raise PermissionError('EXPLICIT_OWNER_CONFIRMATION_REQUIRED')
    current,pins,settings=review_document()
    if current!=supplied['review']:raise PermissionError('ENROLLMENT_REVIEW_CHANGED')
    limits=review_budget_limits(current)
    now=datetime.now(timezone.utc)
    end=datetime.fromisoformat(until.replace('Z','+00:00')) if until else now+timedelta(hours=4)
    if end.tzinfo is None or not now<end<=now+timedelta(hours=4):
        raise ValueError('INVALID_AUTHORIZATION_WINDOW')
    previous=runtime.load_config()
    if datetime.fromisoformat(previous['authorized_until'])>now:
        raise PermissionError('EXISTING_AUTHORIZATION_STILL_ACTIVE')
    folder=runtime.config_path().parent;protect_folder(folder)
    pending=BudgetStore(folder/'enrollment-pending.bin')
    with pending.transaction():
        if pending.path.exists():
            intent=pending.read()
            if datetime.fromisoformat(intent['end'])>now:
                if intent['review_hash']!=supplied['review_hash']:
                    raise PermissionError('DIFFERENT_ENROLLMENT_ALREADY_PENDING')
                # A retry uses the original deadline and counter, never a new budget.
                now=datetime.fromisoformat(intent['start']);end=datetime.fromisoformat(intent['end'])
            else:intent=None
        else:intent=None
        fresh=intent is None
        if fresh:
            intent=dict(enrollment_id=secrets.token_hex(16),review_hash=supplied['review_hash'],
                        scope_hash=current['scope_hash'],start=now.isoformat(),end=end.isoformat())
            pending.write(intent)
        state_path=folder/('sql-budget-'+intent['enrollment_id']+'.bin')
        budget=SqlBudget(BudgetStore(state_path),intent['enrollment_id'],current['scope_hash'],
            scope_check=lambda:(private_acl(folder),authorization_fingerprint())[1],limits=limits)
        budget.initialize(now,end,create=fresh)
        phase=budget.inspect()['phase']
        if phase not in ('preflight','automatic'):raise PermissionError('ENROLLMENT_PHASE_INVALID')
        client=runtime.OwnerReadOnlyClient(settings,end,budget=budget,actor='preflight' if phase=='preflight' else 'automatic')
        try:
            connection=client._connect();connection.close()
            if authorization_fingerprint()!=current['scope_hash']:
                raise PermissionError('ENROLLMENT_SCOPE_CHANGED_DURING_PREFLIGHT')
            if phase=='preflight':budget.activate()
            config=dict(pins,schema_version=2,scope_hash=current['scope_hash'],raw_scope_hash=current['raw_catalog_hash'],
                authorized_from=now.isoformat(),authorized_until=end.isoformat(),enrollment_id=intent['enrollment_id'],
                review_hash=supplied['review_hash'],scope=current,
                cloud_policy='existing_minimal_payload_no_crm')
            BudgetStore(runtime.config_path()).write(config)  # Existing protected DPAPI owner.bin only.
            client.actor='runtime';client._cached_connection.actor='runtime'
            bind_registered_budget(budget,config)
        except Exception:
            client.close();raise
    if keep_client:return config,client
    client.close();return config


def bind_registered_budget(budget,config):
    from app.sql_agent import owner_runtime as runtime
    def check():
        private_acl(runtime.config_path().parent)
        active=runtime.load_config()
        if active.get('schema_version') not in (2,3) or active.get('enrollment_id')!=config['enrollment_id']:
            raise SqlBudgetDenied('REGISTERED_ENROLLMENT_CHANGED')
        if active.get('schema_version')==3:check_continuous(config,active=active)
        return authorization_fingerprint()
    budget.scope_check=check


def registered_budget(config):
    from app.sql_agent.owner_runtime import config_path
    identifier=config.get('enrollment_id','')
    if config.get('schema_version') not in (2,3) or not re.fullmatch('[0-9a-f]{32}',identifier):
        raise PermissionError('EXPLICIT_ENROLLMENT_REQUIRED')
    continuous=config.get('schema_version')==3
    budget=SqlBudget(BudgetStore(config_path().parent/('sql-budget-'+identifier+'.bin')),identifier,config['scope_hash'],
                     limits=None if continuous else review_budget_limits(config.get('scope')),continuous=continuous)
    bind_registered_budget(budget,config);budget.inspect()
    return budget


def check_continuous(config, *, active=None):
    from app.sql_agent import owner_runtime as runtime
    private_acl(runtime.config_path().parent)
    active=runtime.load_config() if active is None else active
    if (active.get('schema_version')!=3 or active.get('mode')!='continuous' or active.get('enabled') is not True
            or active.get('enrollment_id')!=config.get('enrollment_id')):
        raise PermissionError('OWNER_ACCESS_REVOKED')
    if (any(active.get(k)!=config.get(k) for k in ('scope_hash','dsn_hash','profile_hash','profile_owner','owner_sid','review_hash','cloud_policy'))
            or digest(active.get('scope'))!=active.get('review_hash')):
        raise PermissionError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    if (active.get('cloud_policy')=='catalog_llm_record_v1'
            and active.get('scope',{}).get('provider',{}).get('policy')!='catalog_llm_record_v1'):
        raise PermissionError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    if authorization_fingerprint()!=config['scope_hash']:
        raise PermissionError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
    return True


def archive_owner_config():
    from app.sql_agent.owner_runtime import config_path
    archive=config_path().parent/('owner-history-'+secrets.token_hex(12)+'.bin')
    with archive.open('xb') as handle:handle.write(config_path().read_bytes())


def configure_continuous(*, keep_client=False, allow_policy_update=False):
    """Official one-time owner configuration, authorized by the recorded decision.

    No expired pilot is renewed. New counters and a new authorization record
    are created only after checking the previously pinned identity and scope.
    SQL rights themselves are never created or changed here.
    """
    from app.sql_agent import owner_runtime as runtime
    previous=runtime.load_config()
    document,pins,settings=review_document(allow_policy_update=True) if allow_policy_update else review_document()
    if previous.get('scope_hash')!=document['scope_hash']:
        raise PermissionError('OWNER_SCOPE_REAPPROVAL_REQUIRED')
    policy='catalog_llm_record_v1' if allow_policy_update else previous.get('cloud_policy','existing_minimal_payload_no_crm')
    if (previous.get('schema_version')==3 and previous.get('enabled') is True and previous.get('cloud_policy')==policy
            and all(previous.get(k)==v for k,v in pins.items())):
        check_continuous(previous)
        budget=registered_budget(previous)
        if not keep_client:return previous
        client=runtime.OwnerReadOnlyClient(settings,None,budget=budget)
        try:client._connect().close()
        except Exception:client.close();raise
        return previous,client
    now=datetime.now(timezone.utc);folder=runtime.config_path().parent
    protect_folder(folder)
    document=dict(document,authorization=dict(mode='continuous',revocable=True),
        limits=dict(statement_seconds=15,maximum_rows=20))
    identifier=secrets.token_hex(16)
    budget=SqlBudget(BudgetStore(folder/('sql-budget-'+identifier+'.bin')),identifier,document['scope_hash'],
        continuous=True,scope_check=lambda:(private_acl(folder),authorization_fingerprint())[1])
    budget.initialize_continuous(now,create=True)
    client=runtime.OwnerReadOnlyClient(settings,None,budget=budget,actor='preflight')
    try:
        connection=client._connect();connection.close()
        if authorization_fingerprint()!=document['scope_hash']:raise PermissionError('APPROVED_CONNECTION_OR_SCOPE_CHANGED')
        budget.activate()
        archive_owner_config()
        config=dict(pins,schema_version=3,mode='continuous',enabled=True,scope_hash=document['scope_hash'],
            raw_scope_hash=document['raw_catalog_hash'],authorized_from=now.isoformat(),authorized_until=None,
            enrollment_id=identifier,scope=document,review_hash=digest(document),
            decision='owner-instruction-20261103; organizational authority independently unverified',
            trace_key=secrets.token_hex(32),cloud_policy=policy)
        BudgetStore(runtime.config_path()).write(config)
        client.actor='runtime';client._cached_connection.actor='runtime';bind_registered_budget(budget,config)
    except Exception:client.close();raise
    if keep_client:return config,client
    client.close();return config


def revoke_continuous():
    from app.sql_agent import owner_runtime as runtime
    config=runtime.load_config();private_acl(runtime.config_path().parent)
    if config.get('schema_version')!=3:raise PermissionError('OWNER_CONTINUOUS_SETUP_REQUIRED')
    archive_owner_config()
    config=dict(config,enabled=False,revoked_at=datetime.now(timezone.utc).isoformat())
    BudgetStore(runtime.config_path()).write(config)


def claim_owner_reserve(confirmation):
    from app.sql_agent.owner_runtime import load_config
    config=load_config()
    if confirmation!='OWNER RESERVE '+config.get('review_hash',''):
        raise PermissionError('EXPLICIT_OWNER_HANDOFF_REQUIRED')
    registered_budget(config).claim_owner()
