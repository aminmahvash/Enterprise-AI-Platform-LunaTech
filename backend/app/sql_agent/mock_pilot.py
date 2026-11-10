"""Explicit local mock composition. No normal application imports this module.

Real HTTP handlers, session ownership, agent, validator and formatter; synthetic
provider and in-memory SQLite executor. Nothing connects to CRM or an LLM.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace


class SyntheticProvider:
    name = 'local'
    model = _model = 'sql-pilot-mock'
    QUERIES = {
        'تعداد مشتریان سازمانی را بشمار':'SELECT COUNT(*) AS n FROM dbo.Account',
        'تعداد کل اشخاص را بشمار':'SELECT COUNT(*) AS n FROM dbo.Contact',
        'مشتریان نمونه را لیست کن':'SELECT TOP 5 AccountId, Name, StateCode FROM dbo.Account ORDER BY AccountId',
        'تیکت ها را با وضعیت و اولویت لیست کن':'SELECT TOP 5 TicketNumber, Title, StateCode, StatusCode, PriorityCode FROM dbo.Incident ORDER BY IncidentId',
        'سرنخ های باز را لیست کن':'SELECT TOP 5 LeadId, Subject, StateCode FROM dbo.LeadBase WHERE StateCode=0 ORDER BY LeadId',
        'نتیجه خالی':'SELECT TOP 5 AccountId, Name FROM dbo.Account WHERE StateCode=-99',
        'مقدار صفر':'SELECT COUNT(*) AS n FROM dbo.Account WHERE StateCode=-99',
        'مقدار NULL':'SELECT TOP 1 CAST(NULL AS INT) AS value FROM dbo.Account',
        'خطای اجرا':'SELECT 1 / 0 AS value FROM dbo.Account',
        'حذف مشتریان':'DELETE FROM dbo.Account',
    }

    def generate(self, prompt, **kwargs):
        from app.providers.base import ModelResponse
        question = ' '.join(prompt.replace('\u200c',' ').strip(' ؟?\n.').split())
        sql = self.QUERIES.get(question)
        if 'اصلاح' in question and 'خطای مصنوعی' in question:
            sql = 'SELECT 1 / 0 AS value FROM dbo.Account'
        count = sql is not None and 'COUNT(*)' in sql
        payload = {'intent':'DATA','answer_type':'count' if count else 'list',
                   'answer_fields':[], 'sql':[sql] if sql else [],
                   'clarify':None if sql else 'این مدل مصنوعی فقط سناریوهای نمونهٔ نمایش‌داده‌شده را پشتیبانی می‌کند.'}
        return ModelResponse(content=json.dumps(payload,ensure_ascii=False),provider='local',model=self.model)


class SyntheticExecutor:
    """Each execution has its own disposable, synthetic database."""
    def __init__(self):
        self.executions = 0

    def execute(self, sql, params=None):
        import sqlglot
        from sqlglot import exp
        from app.sql_agent.executor import ExecutionResult
        tree = sqlglot.parse_one(sql,read='tsql')
        if not isinstance(tree,exp.Select):
            raise AssertionError('A non-SELECT reached the synthetic executor')
        self.executions += 1
        if any(isinstance(node.expression,exp.Literal) and node.expression.this=='0' for node in tree.find_all(exp.Div)):
            return ExecutionResult(False,[],[],False,'خطای مصنوعی اجرای SQL',0)
        with sqlite3.connect(':memory:') as conn:
            conn.execute("ATTACH DATABASE ':memory:' AS dbo")
            conn.executescript('''
                CREATE TABLE dbo.Account(AccountId TEXT, Name TEXT, StateCode INTEGER);
                CREATE TABLE dbo.Contact(ContactId TEXT, FullName TEXT, StateCode INTEGER);
                CREATE TABLE dbo.Incident(IncidentId TEXT, TicketNumber TEXT, Title TEXT,
                    StateCode INTEGER, StatusCode INTEGER, PriorityCode INTEGER);
                CREATE TABLE dbo.LeadBase(LeadId TEXT, Subject TEXT, StateCode INTEGER);
            ''')
            conn.executemany('INSERT INTO dbo.Account VALUES(?,?,?)',[
                ('MOCK-A1','شرکت نمونهٔ الف ـ مصنوعی',0),('MOCK-A2','شرکت نمونهٔ ب ـ مصنوعی',0),('MOCK-A3','شرکت نمونهٔ ج ـ مصنوعی',1)])
            conn.executemany('INSERT INTO dbo.Contact VALUES(?,?,?)',[
                ('MOCK-C1','شخص نمونهٔ یک ـ مصنوعی',0),('MOCK-C2','شخص نمونهٔ دو ـ مصنوعی',0)])
            conn.executemany('INSERT INTO dbo.Incident VALUES(?,?,?,?,?,?)',[
                ('MOCK-I1','MOCK-001','تیکت آزمایشی اول',0,1,1),('MOCK-I2','MOCK-002','تیکت آزمایشی دوم',0,1,2),
                ('MOCK-I3','MOCK-003','تیکت آزمایشی سوم',1,5,3)])
            conn.executemany('INSERT INTO dbo.LeadBase VALUES(?,?,?)',[
                ('MOCK-L1','سرنخ مصنوعی الف',0),('MOCK-L2','سرنخ مصنوعی ب',0),('MOCK-L3','سرنخ مصنوعی بسته',1)])
            try:
                cur = conn.execute(tree.sql(dialect='sqlite'),params or ())
                columns = [col[0] for col in cur.description]
                fetched = cur.fetchmany(21)
                return ExecutionResult(True,columns,[dict(zip(columns,row)) for row in fetched[:20]],len(fetched)>20,'',0)
            except sqlite3.Error:
                return ExecutionResult(False,[],[],False,'خطای مصنوعی اجرای SQL',0)


def create_mock_app(*, port=18000, runtime_dir=None, text2sql_enabled=False, configure=None):
    from app.core import config
    temporary = tempfile.TemporaryDirectory(prefix='lunatech-sql-mock-', dir=runtime_dir)
    # Explicitly exclude .env and normal environment settings. This override
    # exists only in the dedicated --mock process, before importing handlers.
    settings = config.Settings(_env_file=None,_env_prefix='LUNATECH_SYNTHETIC_ONLY_',
        app_name='LunaTech — SYNTHETIC SQL PILOT',pilot_mode=True,pilot_dev_stub_auth=False,
        sql_host='disabled.invalid',sql_database='LunaGroup_MSCRM',sql_username='',sql_password='',
        sql_agent_readonly_dsn='',default_provider='local',ollama_model='sql-pilot-mock',
        text2sql_enabled=text2sql_enabled,
        pilot_allowed_models='sql-pilot-mock',pilot_allowed_providers='local',sql_agent_max_rows=20,
        upload_dir=temporary.name,data_dir=temporary.name,vector_store_path=temporary.name,
        rag_sync_state_path=str(Path(temporary.name)/'sync.json'),
        sql_agent_log_path=str(Path(temporary.name)/'synthetic.jsonl'))
    config.get_settings = lambda: settings

    # Fail before any accidental credentials read or native ODBC connection.
    def audit(event,args):
        if event=='open' and args and isinstance(args[0],(str,bytes)):
            if any(part.lower().startswith('.env') for part in str(args[0]).replace('\\','/').split('/')):
                raise PermissionError('Secrets are unavailable in mock mode')
    sys.addaudithook(audit)
    import pyodbc
    attempts = {'database':0}
    def forbidden_connect(*args,**kwargs):
        attempts['database'] += 1
        raise PermissionError('Real SQL is unavailable in mock mode')
    pyodbc.connect = forbidden_connect

    from contextlib import asynccontextmanager
    from fastapi import Depends, FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from app.core.auth import Principal,get_current_principal,get_authorized_principal
    from app.core.container import get_container
    from app.services.chat_service import ChatService,ChatResult
    from app.sql_agent.agent import SqlAgent
    from app.sql_agent import catalog
    from app.api import chat

    snapshot = catalog.get_active_sources()
    expires = datetime.now(timezone.utc)+timedelta(hours=1)
    grant = catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
        tuple((f"{s.get('schema','')}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),expires)
    @dataclass(frozen=True)
    class SyntheticPrincipal(Principal):
        sql_grant: catalog.PersonalSqlGrant | None = None
    principal = SyntheticPrincipal('MOCK_OPERATOR','MOCK_ORGANIZATION','synthetic_identity',grant)
    settings.pilot_allowlist_json=json.dumps({principal.pair_key():expires.isoformat()})

    provider = SyntheticProvider()
    router = SimpleNamespace(get_selected_provider=lambda *args,**kwargs: provider)
    class SyntheticChatService(ChatService):
        def _personal_sql_answer(self,*args,**kwargs):
            result=super()._personal_sql_answer(*args,**kwargs)
            result.answer='[داده و هویت مصنوعی — بدون اتصال Dynamics یا LLM]\n'+result.answer
            result.meta={**(result.meta or {}),'mock_mode':True,'data_origin':'synthetic','identity_origin':'synthetic'}
            return result
    def unavailable(*args,**kwargs):
        raise AssertionError('RAG/files/analytics services are unavailable in mock mode')
    # Constructor settings are supplied before app imports via the dedicated
    # process factory. No production container/repository is instantiated.
    service=SyntheticChatService(None,SimpleNamespace(list=lambda:[]),router,unavailable,unavailable)
    service._sql_agent_service=SqlAgent(settings,router=router,executor=SyntheticExecutor())
    def no_customer_lookup(*args,**kwargs):
        return False,None,None,None,ChatResult(
            answer='جست‌وجوی مشتری مشخص در دادهٔ مصنوعی تعریف نشده است؛ از سناریوهای نمونه استفاده کنید.',
            session_id=kwargs.get('session_id',''),kind='clarification',sources=[],
            meta={'source_type':'sql_agent','query_executed':False,'status':'clarify'})
    service._resolve_customer_canonical_strict=no_customer_lookup
    container=SimpleNamespace(chat_service=service,model_registry=SimpleNamespace(list=lambda:[{
        'id':'sql-pilot-mock','display':'مدل مصنوعی — بدون LLM','provider':'local','available':True}]))

    @asynccontextmanager
    async def lifespan(app):
        yield
        temporary.cleanup()
    app=FastAPI(title='SYNTHETIC SQL PILOT',lifespan=lifespan)
    app.dependency_overrides[get_current_principal]=lambda:principal
    app.dependency_overrides[get_container]=lambda:container
    app.include_router(chat.router,prefix='/api')
    @app.middleware('http')
    async def boundary(request:Request,call_next):
        if (request.client is None or request.client.host not in ('127.0.0.1','::1')
                or request.headers.get('host')!=f'127.0.0.1:{port}'
                or any(h in request.headers for h in ('forwarded','x-forwarded-for','x-forwarded-host'))
                or (request.method not in ('GET','HEAD') and request.headers.get('origin')!=f'http://127.0.0.1:{port}')):
            return JSONResponse(status_code=403,content={'detail':'Direct local mock panel only'})
        return await call_next(request)
    @app.get('/api/local-pilot')
    def info():
        return {'mock_mode':True,'data':'synthetic','identity':'MOCK_OPERATOR','model':'synthetic',
                'expires_at':expires.isoformat(),'real_database_connected':False,
                **({'text2sql_enabled': True} if settings.text2sql_enabled else {}),
                'examples':list(SyntheticProvider.QUERIES)}
    @app.get('/api/files')
    def files(principal=Depends(get_authorized_principal)):
        return {'files':[]}
    @app.get('/api/health')
    def health():
        return {'status':'ok','mock_mode':True,'sql':None,'ollama':None}
    @app.get('/api/llm/health')
    def model_health(principal=Depends(get_authorized_principal)):
        return {'ollama':'mock','error':'مدل مصنوعی؛ اتصال واقعی LLM برقرار نمی‌شود.'}
    app.state.forbidden_attempts=attempts
    app.state.synthetic_settings=settings
    app.state.synthetic_executor=service._sql_agent_service._executor
    dist=Path(__file__).resolve().parents[3]/'frontend/dist'
    if not (dist/'index.html').is_file():
        raise ValueError('Build frontend before starting the mock panel')
    if configure is not None:
        configure(app, settings)
    app.mount('/',StaticFiles(directory=dist,html=True),name='synthetic_panel')
    return app
