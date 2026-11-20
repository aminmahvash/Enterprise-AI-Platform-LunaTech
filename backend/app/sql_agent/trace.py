"""Request-scoped structural diagnostics; never question, SQL literals or rows."""
import hashlib
import json
import logging
import re
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)
_measurement = ContextVar('crm_request_measurement', default=None)
_owner_sink = None
_http_trace=ContextVar('owner_http_trace',default=None)
_owner_session_interactive = ContextVar('owner_session_interactive', default=False)
_additional_dispatch_meter = ContextVar('additional_owner_dispatch_meter', default=None)
_owner_active_rids = set()
_owner_lock = Lock()

def register_owner_request(request_id: str):
    if request_id and isinstance(request_id, str):
        with _owner_lock:
            _owner_active_rids.add(request_id)

def unregister_owner_request(request_id: str):
    if request_id and isinstance(request_id, str):
        with _owner_lock:
            _owner_active_rids.discard(request_id)

def set_owner_interactive(active: bool):
    return _owner_session_interactive.set(bool(active))

def reset_owner_interactive(token):
    _owner_session_interactive.reset(token)

def is_owner_interactive(request_id: Optional[str] = None) -> bool:
    if bool(_owner_session_interactive.get()):
        return True
    rid = request_id
    if not rid:
        counts = _measurement.get()
        if counts and isinstance(counts, dict):
            rid = counts.get('request_id')
    if not rid:
        ht = _http_trace.get()
        if ht and isinstance(ht, dict):
            rid = ht.get('request_id')
    if rid and isinstance(rid, str):
        with _owner_lock:
            if rid in _owner_active_rids:
                return True
    return False


def begin_http_trace(request_id):return _http_trace.set({'request_id':request_id})
def end_http_trace(token):_http_trace.reset(token)
def http_trace_context():return _http_trace.get()
def bind_http_trace(request_id):
    current=_http_trace.get()
    if current is not None:current['request_id']=request_id


def configure_owner_sink(sink):
    global _owner_sink
    _owner_sink=sink


def owner_sink():return _owner_sink


def public_trace_id(request_id):
    return _owner_sink.pseudo(request_id) if _owner_sink is not None else fingerprint(request_id)


@contextmanager
def measured_request(request_id,*,budget_seconds=None):
    """Fresh counters per invocation; never shared between concurrent turns."""
    counts = {'request_id':request_id,'llm_calls':0,'data_reads':0,'external_model_attempts':0,'stage_ms':{}}
    if budget_seconds is not None:counts['_deadline']=time.perf_counter()+float(budget_seconds)
    token = _measurement.set(counts)
    try:
        yield counts
    finally:
        _measurement.reset(token)

def request_remaining(default):
    counts=_measurement.get()
    return min(float(default),counts['_deadline']-time.perf_counter()) if counts and '_deadline' in counts else float(default)


def fingerprint(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()[:16]


def event(request_id, name, **fields):
    counts = _measurement.get()
    if counts is not None and counts['request_id']==request_id:
        key = {'llm_called':'llm_calls','sql_execution_started':'data_reads'}.get(name)
        if key: counts[key] += 1
        if name=='external_model_attempt':counts['external_model_attempts']+=1
        if name=='conversation_attempt':counts['interpretation_attempts']=fields['attempt']
        if name=='stage_completed':
            stage=fields['stage']
            counts['stage_ms'][stage]=counts['stage_ms'].get(stage,0)+fields['elapsed_ms']
    if _owner_sink is not None:
        try:_owner_sink.emit(request_id,name,fields)
        except Exception:_owner_sink.failed=True
    logger.info('[CRM_TRACE] %s', json.dumps(
        {'request_id': request_id, 'event': name, **fields}, ensure_ascii=True, default=str))


@contextmanager
def stage_timer(request_id, stage):
    started=time.perf_counter()
    try:
        yield
    finally:
        event(request_id,'stage_completed',stage=stage,elapsed_ms=round((time.perf_counter()-started)*1000,3))


@contextmanager
def additional_dispatch_meter(meter):
    token = _additional_dispatch_meter.set(meter)
    try:
        yield
    finally:
        _additional_dispatch_meter.reset(token)


def external_model_attempt(provider, model):
    meter = _additional_dispatch_meter.get()
    if meter is not None:
        meter("provider")
    is_local = (provider == 'local' or 'qwen' in str(model).lower())
    if meter is not None and meter.uses_acceptance:
        meter.reserve_acceptance("provider", "provider_transport")
    elif not is_local and not is_owner_interactive():
        from app.sql_agent.acceptance_budget import reserve
        reserve('provider','provider_transport')
    if _owner_sink is not None:
        check=getattr(_owner_sink,'authorization_check',None)
        if check is not None:
            try:check()
            except PermissionError:
                from app.providers.base import ModelServiceError
                raise ModelServiceError('OWNER_ACCESS_REVOKED','دسترسی محلی مالک لغو یا تغییر کرده است.',403) from None
        _owner_sink.consume('provider')
    counts=_measurement.get()
    if counts is not None:
        event(counts['request_id'],'external_model_attempt',provider=provider,model=model)


def before_native_send():
    meter = _additional_dispatch_meter.get()
    if meter is not None:
        meter("sql")
    if _owner_sink is not None:_owner_sink.before_sql()


def native_send(sql,params):
    from app.sql_agent.acceptance_budget import reserve
    try:
        from app.sql_agent.sql_budget import _CATEGORY
        _cat = _CATEGORY.get()
    except Exception:
        _cat = 'product'
    _stage = 'preflight_probe' if _cat in ('preflight', 'metadata') else 'native_send'
    meter = _additional_dispatch_meter.get()
    if meter is not None and meter.uses_acceptance:
        meter.reserve_acceptance("native_sql", "native_send")
    else:
        reserve('native_sql', _stage)
    counts=_measurement.get();rid=counts['request_id'] if counts else None
    if counts is not None:counts['native_sql_attempts']=counts.get('native_sql_attempts',0)+1
    values=list(params[0]) if len(params)==1 and isinstance(params[0],(list,tuple)) else list(params)
    if _owner_sink is not None:
        with _owner_sink.lock:_owner_sink.sql_attempts+=1
    safe_sql=sql_shape(sql,_owner_sink.snapshot).get('sql_redacted') if _owner_sink is not None else ''
    event(rid,'native_sql_send',sql_template=safe_sql or '',
          parameter_kinds=[type(value).__name__ for value in values])


def provider_response(provider, model, status_code, elapsed_ms):
    counts=_measurement.get()
    event(counts['request_id'] if counts else None,'provider_transport_completed',
        provider=provider,model=model,status_code=status_code,elapsed_ms=elapsed_ms)

def structured_rejection(payload,error):
    """Only a closed schema-failure class/field, never failed output or values."""
    import json
    allowed={'route','entity','operation','status','priority','sort','reference','mode','limit','relationships','name','role','topic_action','clarification','requested_field','date_period','pending_action','date_start','date_end'}
    raw=error.get('failed_generation');reason='json_absent';field='none';missing=[]
    try:
        if not isinstance(raw,str) or len(raw)>64000:raise ValueError()
        reason='json_parse';value=json.loads(raw)
        schema=(payload.get('response_format') or {}).get('json_schema',{}).get('schema',{})
        props=schema.get('properties',{});reason='json_keys'
        if isinstance(value,dict):missing=sorted((set(props)-set(value)) & allowed)
        if not isinstance(value,dict) or set(value)!=set(props):raise ValueError()
        reason='json_valid_unknown_rejection'
        for key,spec in props.items():
            if key not in allowed:continue
            v=value[key]
            if spec.get('type')=='string' and not isinstance(v,str):reason='json_type';field=key;break
            if spec.get('type')=='array' and not isinstance(v,list):reason='json_type';field=key;break
            if 'enum' in spec and v not in spec['enum']:reason='json_enum';field=key;break
            if isinstance(v,str) and len(v)>spec.get('maxLength',64000):reason='json_length';field=key;break
            if isinstance(v,list) and len(v)>spec.get('maxItems',64000):reason='json_items';field=key;break
    except (ValueError,TypeError,KeyError):pass
    counts=_measurement.get()
    event(counts['request_id'] if counts else None,'provider_json_rejected',stage='provider_transport',reason=reason,contract_field=field,
        output_chars=len(raw) if isinstance(raw,str) else 0,missing_fields=missing)


def model_payload(text,stage):
    """HMAC equality witness only; never persist the prompt or its values."""
    counts=_measurement.get()
    if _owner_sink is not None and counts is not None:
        event(counts['request_id'],'model_payload_bound',stage=stage,
              payload_reference=_owner_sink.pseudo(str(text),'model_input'))


def _rate_headers(headers):
    rates = {}
    for key in ('retry-after', 'x-ratelimit-limit-requests',
                'x-ratelimit-remaining-requests', 'x-ratelimit-reset-requests',
                'x-ratelimit-limit-tokens', 'x-ratelimit-remaining-tokens',
                'x-ratelimit-reset-tokens'):
        value = headers.get(key)
        if not isinstance(value, str) or len(value) > 64:
            continue
        if key == 'retry-after':
            valid = re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,6})?', value)
        elif '-reset-' in key:
            valid = re.fullmatch(r'(?:[0-9]{1,10}(?:\.[0-9]{1,6})?(?:ms|s|m|h|d))+|[0-9]{1,20}', value)
        else:
            valid = re.fullmatch(r'[0-9]{1,20}', value)
        if valid:
            rates[key] = value
    return rates


def safe_provider_diagnostic(value):
    """Revalidate the closed diagnostic contract at the persistent log sink."""
    try:
        from datetime import datetime, timezone
        if (not isinstance(value, dict) or value.get('status') != 429 or value.get('code') != 'OPENAI_QUOTA'
                or value.get('stage') not in ('chat_completion', 'chat_stream')
                or value.get('provider') not in ('Groq', 'OpenAI', 'other')):
            return None
        observed = datetime.fromisoformat(value['observed_utc'])
        if observed.tzinfo is None or not isinstance(value.get('rate_headers'), dict):
            return None
        request_hash = value.get('provider_request_id_hash')
        return dict(status=429, code='OPENAI_QUOTA', stage=value['stage'], provider=value['provider'],
            observed_utc=observed.astimezone(timezone.utc).isoformat(),
            provider_request_id_hash=request_hash if isinstance(request_hash, str)
                and re.fullmatch(r'[a-f0-9]{16}', request_hash) else None,
            rate_headers=_rate_headers(value['rate_headers']))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def provider_rate_limit(headers, *, url, stage):
    """Best-effort 429 evidence; no body, URL, raw request ID or free text.

    Absence of these headers cannot distinguish rate, token or account quota.
    This diagnostic does not change the error, retry or authorization policy.
    """
    try:
        from datetime import datetime, timezone
        from urllib.parse import urlsplit
        request_id = next((headers.get(key) for key in
            ('x-request-id', 'x-groq-request-id', 'request-id') if headers.get(key)), None)
        request_hash = (fingerprint(request_id) if isinstance(request_id, str)
            and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request_id) else None)
        host = urlsplit(url).hostname
        diagnostic = dict(status=429, code='OPENAI_QUOTA',
            stage=stage if stage in ('chat_completion', 'chat_stream') else 'unknown',
            provider={'api.groq.com': 'Groq', 'api.openai.com': 'OpenAI'}.get(host, 'other'),
            observed_utc=datetime.now(timezone.utc).isoformat(),
            provider_request_id_hash=request_hash, rate_headers=_rate_headers(headers))
        counts = _measurement.get()
        if counts is not None:
            counts['provider_diagnostic'] = diagnostic
        event(counts['request_id'] if counts else None, 'provider_http_failure', **diagnostic)
    except Exception:
        pass  # Diagnostics must never replace the original provider error.


SQL_VALIDATION_CODES = frozenset(('SQL_VALIDATION_REJECTED',
    'REQUEST_CONSTRAINT_REQUIRED', 'GROUPING_DIMENSION_REQUIRED',
    'COUNT_PROJECTION_REQUIRED', 'SOURCE_NOT_ALLOWED', 'COLUMN_NOT_ALLOWED',
    'MULTI_SOURCE_NOT_APPROVED', 'NAMESPACE_NOT_ALLOWED', 'LEXICAL_REJECTED',
    'STATEMENT_SEPARATOR', 'PROJECTION_STAR', 'FUNCTION_NOT_ALLOWED',
    'JOIN_FORM_UNSUPPORTED', 'SQL_PARSE_REJECTED'))


def validation_rejected(request_id, error, *, phase='validator'):
    """One fixed rule code; no SQL, exception text, names or parameters."""
    try:
        code = getattr(error, 'rule_code', None)
        if type(code) is not str or code not in SQL_VALIDATION_CODES:
            code = 'SQL_VALIDATION_REJECTED'
        event(request_id, 'sql_validation_rejected', rule_code=code,
              phase=phase if phase in ('validator', 'question_contract') else 'validator')
    except Exception:
        pass  # Observability must not change validation/error behavior.


_SQL_STAGES = frozenset(('connection_boundary', 'connection_open',
    'permission_verification', 'query_timeout_setup', 'cursor_setup',
    'query_execute', 'result_fetch'))
_ERROR_TYPES = frozenset(('DiagnosticBatchLimit', 'Exception', 'RuntimeError', 'ValueError', 'TypeError',
    'PermissionError', 'TimeoutError', 'ConnectionError', 'OSError',
    'Error', 'InterfaceError', 'DatabaseError', 'DataError', 'OperationalError',
    'IntegrityError', 'InternalError', 'ProgrammingError', 'NotSupportedError'))
_ODBC_PREFIX = re.compile(
    r'^\[([0-9A-Z]{5})\] \[Microsoft\]\[(?:ODBC Driver (?:17|18) for SQL Server|'
    r'SQL Server Native Client 11\.0|SQL Server|ODBC Driver Manager)\]')
_ODBC_NATIVE = re.compile(
    r'\((-?[0-9]{1,10})\) \((?:SQLExecDirectW|SQLExecute|SQLDriverConnect|'
    r'SQLFetch|SQLFetchScroll|SQLGetData)\)\s*$')
# Match the existing API request-id contract without importing orchestration.
_DIAGNOSTIC_REQUEST_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')


def _odbc_codes(exc):
    """Recognize a single Microsoft ODBC diagnostic, never arbitrary digits.

    pyodbc has no documented structured native-code attribute in the local
    stub. Only its known two-string diagnostic format is admitted here. An
    unfamiliar driver/shape or conflicting SQLSTATEs returns nulls. Multiple
    records retain only a shared SQLSTATE, never an arbitrarily chosen native.
    The raw diagnostic is inspected in memory only and never returned.
    """
    driver = sys.modules.get('pyodbc')  # Do not import/connect a driver for logging.
    error_class = getattr(driver, 'Error', None)
    if not isinstance(error_class, type) or not isinstance(exc, error_class):
        return None, None
    args = exc.args
    if type(args) is not tuple or len(args) != 2 or any(type(v) is not str for v in args):
        return None, None
    state, message = args
    prefix = _ODBC_PREFIX.match(message)
    states = re.findall(r'\[([0-9A-Z]{5})\]', message)
    if (not prefix or prefix[1] != state or not states
            or any(s != state for s in states)):
        return None, None
    if len(states) != 1 or len(re.findall(r'\(SQL[A-Za-z]+\)', message)) > 1:
        return state, None
    suffix = _ODBC_NATIVE.search(message)
    native = int(suffix[1]) if suffix else None
    if native is not None and not -(2**31) <= native < 2**31:
        native = None
    return state, native


def sql_failure(stage, exc):
    """Best-effort six-field diagnostic, independent of execution counters.

    Neither the exception nor its args/traceback enters a LogRecord. Nested
    connection/boundary records describe one attempt, not additional reads.
    """
    try:
        try:
            state, native = _odbc_codes(exc)
        except Exception:
            state = native = None
        counts = _measurement.get()
        rid = counts.get('request_id') if counts is not None else None
        if type(rid) is not str or not _DIAGNOSTIC_REQUEST_ID.fullmatch(rid):
            rid = None
        error_type = type(exc).__name__
        event(rid, 'sql_executor_diagnostic',
              stage=stage if stage in _SQL_STAGES else 'unknown',
              error_type=error_type if error_type in _ERROR_TYPES else 'Exception',
              sqlstate=state, native_code=native)
    except Exception:
        pass  # Diagnostics must never replace the original application failure.


def sql_shape(sql, snapshot=None):
    import sqlglot
    from sqlglot import exp
    try:
        tree = sqlglot.parse_one(sql, read='tsql')
    except sqlglot.errors.SqlglotError:
        return {'sql_hash':fingerprint(sql), 'parseable':False}
    if tree is None: return {'sql_hash':fingerprint(sql), 'parseable':False}
    names = {s['physical_name'].lower():s['physical_name'] for s in snapshot.sources.values()} if snapshot else {}
    columns = {c.lower():c for s in snapshot.sources.values() for c in s['columns']} if snapshot else {}
    # Render only a diagnostic COPY: literals and non-catalog identifiers
    # (including model-chosen aliases) never enter ordinary logs.
    preview = tree.copy()
    allowed = set(names) | set(columns) | {s.get('schema','').lower() for s in snapshot.sources.values()} if snapshot else set()
    for identifier in preview.find_all(exp.Identifier):
        if identifier.name.lower() not in allowed: identifier.set('this','redacted_identifier')
    literals = list(preview.find_all(exp.Literal)) + list(preview.find_all(exp.National))
    literal_shapes = [{'hash':fingerprint(v.this),'unicode':isinstance(v,exp.National)} for v in literals]
    for literal in literals:
        literal.set('this','redacted' if isinstance(literal,exp.National) or literal.is_string else '0')
    for func in preview.find_all(exp.Anonymous): func.set('this','redacted_function')
    for variable in preview.find_all(exp.Var): variable.set('this','redacted_variable')
    try:
        redacted = preview.sql(dialect='tsql') if isinstance(preview,exp.Select) and not preview.find(exp.Command) else None
    except Exception:
        redacted = None  # Diagnostics must not change query execution behavior.
    return {'sql_hash': fingerprint(sql),
            'sql_redacted':redacted, 'literal_shapes':literal_shapes,
            'sources': sorted({names.get(t.name.lower(), '<unlisted>') for t in tree.find_all(exp.Table)}),
            'aggregate': any(tree.find_all(exp.AggFunc)),
            'filter_columns': sorted({columns.get(c.name.lower(), '<unlisted>') for where in tree.find_all(exp.Where)
                                      for c in where.find_all(exp.Column)})}
