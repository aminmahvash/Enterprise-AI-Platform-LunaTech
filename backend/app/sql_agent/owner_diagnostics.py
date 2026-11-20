"""Bounded local diagnostics: semantic templates, never CRM text or values."""
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
import hashlib
import hmac
import json
import re
import ast
import secrets
import os


def text_template(text, snapshot):
    from app.sql_agent.language_interpreter import contract
    try:
        doc=contract(str(text),snapshot).document()
        return ' '.join(('entity:'+t['value']) if t['kind']=='entity' else t['kind'] for t in doc['tokens'])
    except Exception:return 'redacted'


def state_summary(context, turn=None):
    context=context or {};state=context.get('dialogue_v1') or {};pending=context.get('semantic_pending') or {}
    reference=state.get('row_reference') or {};current=state.get('current_record') or {}
    return dict(version=state.get('version'),turn=turn,pending=bool(pending),
        pending_slot=pending.get('slot'),pending_created_turn=pending.get('created_turn'),
        has_list=bool(reference),list_rows=len(reference.get('row_ids') or []),has_current=bool(current),
        current_index=current.get('index'))


class DiagnosticBatchLimit(PermissionError):
    error_category = "budget_exhausted"


class TraceSink:
    """Owner-protected directory; 2 MiB rotation, eight files retained.

    Q/A are intentionally semantic templates. Unknown words and all values
    are omitted, including names not yet resolved to a CRM row. This is not
    a reversible copy of the conversation and is never a model input.
    """
    def __init__(self, folder, key, snapshot, build_id, *, model='openai/gpt-oss-120b',max_bytes=2*1024*1024, backups=7):
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.path=self.folder/'owner-trace.jsonl'
        self.key=key.encode();self.snapshot=snapshot;self.build_id=build_id
        self.max_bytes=max_bytes;self.backups=backups;self.lock=RLock();self.requests={}
        self.sql_attempts=0;self.provider_attempts=0;self.sql_limit=None;self.provider_limit=None
        self.model=model;self.tags={'other','Groq','REQUEST','DATA','ROW_DETAIL','GENERAL_CHAT','CLARIFY','SQL','LOCAL','passed','denied','unknown','http'}
        self.tags.update(('gemini','local','record_analysis','provider_transport','llm_grounded_record','record_analysis_failed','stop','length','content_filter','tool_calls'))
        self.tags.update(('json_absent','json_parse','json_keys','json_type','json_enum','json_length','json_items','json_valid_unknown_rejection'))
        self.tags.update(('activate', 'TypeError', 'AttributeError', 'KeyError', 'OSError', 'RuntimeError', 'ValueError', 'Exception'))
        self.tags.update(('build_draft', 'discover', 'columns', 'versions', 'preview', 'rollback', 'deactivate'))
        self.tags.update(('understand', 'understood_sql', 'record_guidance', 'schema_semantics', 'fluent_display',
                          'json_format', 'provider_temporary', 'provider_error'))
        self.tags.update(('ambiguity', 'dashboard', 'dashboard_count_shape', 'dashboard_column',
                          'default_filter_scope', 'DashboardTimeout', 'DiagnosticBatchLimit', 'budget_exhausted'))
        self.sql_reserved=0;self.failed=False
        self.runtime_id=secrets.token_hex(8)
        from app.core.config import get_settings
        from app.text2sql.runtime_flags import effective_flags
        self.feature_flags = effective_flags(get_settings())
        app=Path(__file__).resolve().parents[1]
        for name in ('services/chat_service.py','services/question_router.py','sql_agent/owner_tools.py',
                     'sql_agent/local_role_read.py','sql_agent/record_notes.py','sql_agent/record_analysis.py','sql_agent/conversational_agent.py',
                     'providers/openai.py','providers/gemini.py','providers/ollama.py','sql_agent/catalog_answers.py','sql_agent/temporal_contract.py','sql_agent/trace.py','sql_agent/sql_budget.py'):
            for node in ast.walk(ast.parse((app/name).read_text(encoding='utf-8'))):
                if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',node.value):
                    self.tags.add(node.value)

    def pseudo(self, value, kind='request'):
        return hmac.new(self.key,(kind+':'+str(value)).encode(),hashlib.sha256).hexdigest()[:12]

    def bind(self, rid, sid, turn):
        with self.lock:
            self.requests[rid]=dict(session=self.pseudo(sid,'session'),turn=turn)
            while len(self.requests)>512:self.requests.pop(next(iter(self.requests)))

    def consume(self, kind):
        # Optional acceptance-batch ceilings; normal owner runtime has none.
        with self.lock:
            attr='sql_attempts' if kind=='sql' else 'provider_attempts'
            limit=self.sql_limit if kind=='sql' else self.provider_limit
            if limit is not None and getattr(self,attr)>=limit:
                raise DiagnosticBatchLimit('DIAGNOSTIC_BATCH_LIMIT')
            setattr(self,attr,getattr(self,attr)+1)

    def before_sql(self):
        with self.lock:
            if self.sql_limit is not None and self.sql_reserved>=self.sql_limit:
                raise DiagnosticBatchLimit('DIAGNOSTIC_BATCH_LIMIT')
            self.sql_reserved+=1

    def _template(self, value):
        from app.sql_agent.language_interpreter import TOKEN_IDS
        allowed=set(TOKEN_IDS)|{'redacted'}|{'entity:'+k for k in self.snapshot.sources}
        return ' '.join(w if w in allowed else 'redacted' for w in str(value).split()[:150])

    def emit(self, rid, event, fields):
        record=dict(utc=datetime.now(timezone.utc).isoformat(),trace_id=self.pseudo(rid or 'lifecycle'),
            build_id=self.build_id,event=event if re.fullmatch('[a-z_]{1,60}',event) else 'diagnostic',
            runtime_id=self.runtime_id,pid=os.getpid(),**self.requests.get(rid,{}))
        if event == 'request_received':
            record['feature_flags'] = self.feature_flags
        tags={'stage','status','code','reason','route','route_initial','route_final','policy','entity','operation','error_category',
              'source_type','response_source','provider','model','phase','sqlstate','error_type','finish_reason'}
        for key,value in fields.items():
            if event=='schema_guidance_supplied' and key=='source' and isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_]{1,80}',value):
                record[key]=value
            elif event in ('dashboard_query', 'dashboard_card_error', 'report_source_selected') and key == 'source':
                if value in self.snapshot.sources:
                    record[key] = value
            elif event == 'report_source_selected' and key == 'locked_interval' and type(value) is bool:
                record[key] = value
            elif event == 'dashboard_query' and key == 'metric' and value in (
                    'totals', 'daily', 'people', 'breakdown', 'last_record_time', 'detail_people',
                    'detail_people_total', 'recent', 'month_detail_people', 'month_detail_people_total'):
                record[key] = value
            elif event=='schema_guidance_supplied' and key=='guidance_sha256' and isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value):
                record[key]=value
            elif event=='schema_guidance_supplied' and key in ('guidance_chars','guidance_truncated') and type(value) in (bool,int):
                record[key]=value
            elif event=='schema_operation_rejected' and key in ('reason_code','field','conflicting_table'):
                if value is None or isinstance(value,str) and re.fullmatch(r'[\w.\[\]]{1,256}',value):
                    record[key]=value
            elif event=='schema_operation_failed' and key=='schema_frames' and isinstance(value,list):
                record[key]=[[name,line] for name,line in value[:8]
                             if isinstance(name,str) and re.fullmatch(r'[a-z_]{1,60}',name) and type(line) is int]
            elif key=='missing_fields' and isinstance(value,list):
                allowed={'route','entity','operation','status','priority','sort','reference','mode','limit','relationships','name','role','topic_action','clarification','requested_field','date_period','pending_action','date_start','date_end'}
                record[key]=[x for x in value if x in allowed]
            elif key=='contract_field':
                if value in ('none','route','entity','operation','status','priority','sort','reference','mode','limit','relationships','name','role','topic_action','clarification','requested_field','date_period'):record[key]=value
            elif key in ('reference_kind','role','topic_action','requested_field','clarification','date_period'):
                permitted={'none','ordinal','current','scope','pending','subject','customer','owner','record','continue','switch','default','status','description','phone','identifier','latest_note','number_kind','last_reference','missing_record','missing_pending','unsupported_field','unsupported_relation','unsupported_metric','today','yesterday','this_week','last_week','this_month','last_month','this_year','recent_days','unsupported'}
                if value in permitted:record[key]=value
            elif key in ('question_template','answer_template'):record[key]=self._template(value)
            elif key in ('context_before','context_after') and isinstance(value,dict):
                record[key]={k:v for k,v in value.items() if k in
                    ('version','turn','pending','pending_created_turn','has_list','list_rows','has_current','current_index')
                    and (v is None or type(v) in (bool,int))}
                slot=value.get('pending_slot')
                record[key]['pending_slot']=slot if slot in ('role','name_role','owner_name','owner_correction','priority_confirmation') else None
            elif key=='payload_reference' and isinstance(value,str) and re.fullmatch('[0-9a-f]{12}',value):record[key]=value
            elif key=='sql_template':
                from app.sql_agent.trace import sql_shape
                record[key]=sql_shape(str(value),self.snapshot).get('sql_redacted')
            elif key=='parameter_kinds' and isinstance(value,list):
                record[key]=[v if v in ('str','int','float','bool','NoneType','Decimal','datetime') else 'other' for v in value]
            elif key=='sqlstate' and isinstance(value,str) and re.fullmatch('[0-9A-Z]{5}',value):record[key]=value
            elif event == 'fluent_answer_guard' and key == 'status' and value in (
                    'accepted', 'rejected', 'provider_error', 'provider_temporary'):
                record[key] = value
            elif key in tags and isinstance(value,str):
                record[key]=value if value in self.tags or key=='model' and value==self.model else 'other'
            elif key in ('rows','response_rows','data_reads','native_sql_attempts','llm_calls','external_model_attempts',
                         'status_code','elapsed_ms','truncated','query_executed','done_count','cancelled','native_code',
                         'output_chars','output_tokens','reasoning_tokens','attempt','delay_seconds'):
                if value is None or type(value) in (bool,int,float):record[key]=value
            elif key == 'provider_body' and isinstance(value, dict):
                record[key] = {name: str(value[name])[:2000] if name != 'code' else value[name]
                               for name in ('code', 'status', 'message') if name in value}
            elif key=='provider_diagnostic':
                from app.sql_agent.trace import safe_provider_diagnostic
                safe=safe_provider_diagnostic(value)
                if safe:record[key]=safe
        payload=json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n'
        with self.lock:
            if self.path.exists() and self.path.stat().st_size+len(payload.encode())>self.max_bytes:
                oldest=self.folder/('owner-trace.'+str(self.backups)+'.jsonl')
                if oldest.exists():oldest.unlink()
                for index in range(self.backups-1,0,-1):
                    src=self.folder/('owner-trace.'+str(index)+'.jsonl')
                    if src.exists():src.replace(self.folder/('owner-trace.'+str(index+1)+'.jsonl'))
                self.path.replace(self.folder/'owner-trace.1.jsonl')
            with self.path.open('a',encoding='utf-8') as handle:handle.write(payload)


def loaded_identity(root):
    """Compare actual loaded code objects with compiled frozen source files."""
    from app.sql_agent import owner_runtime,sql_budget,conversational_agent,validator,owner_tools,temporal_contract
    from app.services.chat_service import ChatService
    from app.providers.openai import OpenAIProvider
    functions=(('sql_agent/owner_runtime.py','build_runtime',owner_runtime.build_runtime),
        ('sql_agent/owner_runtime.py','OwnerReadOnlyClient._connect',owner_runtime.OwnerReadOnlyClient._connect),
        ('sql_agent/sql_budget.py','SqlBudget.reserve',sql_budget.SqlBudget.reserve),
        ('sql_agent/sql_budget.py','BudgetCursor.execute',sql_budget.BudgetCursor.execute),
        ('sql_agent/conversational_agent.py','prepare',conversational_agent.prepare),
        ('sql_agent/conversational_agent.py','admit',conversational_agent.admit),
        ('sql_agent/conversational_agent.py','resolve',conversational_agent.resolve),
        ('sql_agent/conversational_agent.py','_prepare_semantic',conversational_agent._prepare_semantic),
        ('sql_agent/conversational_agent.py','_resolve_semantic',conversational_agent._resolve_semantic),
        ('sql_agent/owner_tools.py','semantic_read',owner_tools.semantic_read),
        ('sql_agent/temporal_contract.py','temporary_incident_bounds',temporal_contract.temporary_incident_bounds),
        ('sql_agent/validator.py','validate_and_bound',validator.validate_and_bound),
        ('services/chat_service.py','ChatService._personal_sql_answer',ChatService._personal_sql_answer),
        ('services/chat_service.py','ChatService._personal_sql_answer_impl',ChatService._personal_sql_answer_impl),
        ('services/chat_service.py','ChatService._semantic_tool_answer',ChatService._semantic_tool_answer),
        ('providers/openai.py','OpenAIProvider._post_chat',OpenAIProvider._post_chat))
    hashes={};compiled={}
    def walk(code):
        yield code
        for constant in code.co_consts:
            if isinstance(constant,type(code)):yield from walk(constant)
    for relative,qualified,fn in functions:
        path=Path(fn.__code__.co_filename)
        if path.resolve()!=(Path(root)/'backend/app'/relative).resolve() or fn.__qualname__!=qualified:
            raise ValueError('LOADED_SOURCE_OUTSIDE_BUILD')
        if path not in compiled:
            compiled[path]={c.co_qualname:c for c in walk(compile(path.read_bytes(),str(path), 'exec',dont_inherit=True))}
        if compiled[path].get(fn.__qualname__)!=fn.__code__:raise ValueError('LOADED_SOURCE_MISMATCH')
        hashes[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    for path in (Path(root)/'backend/app').rglob('*.py'):
        hashes[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    for path in (Path(root)/'backend/run_owner_pilot.py',Path(root)/'backend/app/schema_catalog.json',Path(root)/'backend/app/sql_sources_config.json'):
        if path.is_file():hashes[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    policy_sources={}
    if os.environ.get('LUNATECH_OWNER_STATE_DIR'):
        from app.sql_agent.owner_runtime import config_path
        for name in ('schema_catalog.json','scope-baseline.json','semantic-catalog/semantic-catalog.json'):
            path=config_path().parent/name
            policy_sources[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
    identity=dict(backend_sources=hashes,policy_sources=policy_sources) if policy_sources else hashes
    build_id=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:16]
    return dict(build_id=build_id,loaded_code_verified=True,backend_sources=hashes,policy_sources=policy_sources)
