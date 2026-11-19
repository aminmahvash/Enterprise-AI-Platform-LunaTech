"""Explicit owner-launched loopback session adapter for the existing auth chain.

Opaque random bearer tokens, server-side revocation, no identity from headers.
This is local device/account security, not Windows SSO or Dynamics record ACLs.
"""
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import secrets
from threading import RLock

COOKIE = 'lunatech_owner_session'


class OwnerSessions:
    def __init__(self, principal, expires_at, *, clock=None, continuous=False):
        self.principal = principal
        self.expires_at = expires_at
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.continuous=continuous is True
        if (expires_at.tzinfo is None or not self.clock()<expires_at or
                (self.continuous and expires_at!=datetime.max.replace(tzinfo=timezone.utc)) or
                (not self.continuous and expires_at>self.clock()+timedelta(hours=4))):
            raise ValueError('INVALID_AUTHORIZATION_WINDOW')
        self._lock = RLock()
        self._bootstrap = None
        self._bootstrap_until = self.clock()
        self._issued = False
        self._sessions = {}

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest() if isinstance(token,str) and 20 <= len(token) <= 256 else ''

    def issue_bootstrap(self):
        with self._lock:
            if self._issued and not self.continuous: raise ValueError('BOOTSTRAP_ALREADY_ISSUED')
            self._issued = True
            token = secrets.token_urlsafe(32)
            self._bootstrap = self.digest(token)
            self._bootstrap_until = min(self.clock()+timedelta(seconds=90),self.expires_at)
            return token

    def exchange(self, token):
        with self._lock:
            if (not self._bootstrap or self.clock() >= self._bootstrap_until
                    or not hmac.compare_digest(self._bootstrap,self.digest(token))):
                return None
            self._bootstrap = None  # atomic, single use including concurrent requests
            session = secrets.token_urlsafe(32)
            self._sessions[self.digest(session)] = self.expires_at
            return session

    def authenticate(self, token):
        with self._lock:
            key = self.digest(token)
            expiry = self._sessions.get(key)
            if expiry is None or self.clock() >= expiry:
                self._sessions.pop(key,None)
                return None
            return self.principal

    def revoke(self, token):
        with self._lock: self._sessions.pop(self.digest(token),None)

    def close(self):
        with self._lock:
            self._bootstrap = None
            self._sessions.clear()


def create_session_app(settings, principal, container, profile, *, expires_at, port=18001, host='127.0.0.1', dist=None, clock=None, continuous=False, configure_text2sql=None):
    """Dedicated entrypoint, never installed in the normal production app."""
    if host != '127.0.0.1' or type(port) is not int or not 18001 <= port <= 18010:
        raise ValueError('LOOPBACK_BIND_REQUIRED')
    from fastapi import FastAPI, Request, Depends
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from app.core.auth import get_authorized_principal
    from app.core.config import get_settings
    from app.core.container import get_container
    from app.api import chat
    import json
    from app.sql_agent.owner_models import public_models
    sessions = OwnerSessions(principal,expires_at,clock=clock,continuous=continuous)
    settings.pilot_dev_stub_auth = False
    settings.pilot_mode = True
    settings.pilot_allow_files = False
    settings.pilot_allowlist_json = json.dumps({principal.pair_key():expires_at.isoformat()})
    app = FastAPI(debug=False,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.owner_sessions = sessions
    app.dependency_overrides[get_settings] = lambda:settings
    app.dependency_overrides[get_container] = lambda:container
    origin = f'http://127.0.0.1:{port}'
    choices=getattr(container,'owner_profiles',None) or [profile]
    container.owner_profiles=choices
    public = {'/api/local-owner/status','/api/local-owner/bootstrap','/api/local-owner/ready'}
    if continuous:
        public.add('/api/local-owner/control')
        app.state.owner_control_key=secrets.token_urlsafe(32)
    get_routes = {'/api/local-pilot','/api/files','/api/chat/models','/api/llm/connection/profiles'}
    post_routes = {'/api/chat','/api/chat/stream','/api/local-owner/logout'}
    text2sql_path = None
    if configure_text2sql is not None and configure_text2sql(app):
        from app.text2sql.routes import PATH
        text2sql_path = PATH
        post_routes.add(text2sql_path)
        if getattr(settings, "dashboard_tab", False):
            from app.text2sql.dashboard_routes import PATH as dashboard_path

            get_routes.add(dashboard_path)
            post_routes.add(dashboard_path + "/refresh")
    get_routes.update({'/api/catalog/entities','/api/catalog/state','/api/catalog/coverage','/api/catalog/metadata/entities'})
    post_routes.update({'/api/catalog/check-data','/api/catalog/extract','/api/catalog/review','/api/catalog/publish',
        '/api/catalog/metadata/extract','/api/catalog/metadata/semantics'})

    def denied(code, message): return JSONResponse(status_code=code,content={'detail':message})

    @app.middleware('http')
    async def boundary(request: Request, call_next):
        client_host = request.client.host if request.client else None
        valid_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        req_host = request.headers.get('host')
        if (client_host not in ('127.0.0.1', '::1', '::ffff:127.0.0.1')
                or req_host not in valid_hosts
                or any(k in request.headers for k in ('forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto'))):
            return denied(403,'Direct loopback Host required')
        supplied_origin = request.headers.get('origin')
        valid_origins = {f'http://{req_host}'}  # Match the already allowlisted Host, including its port.
        if (supplied_origin is not None and supplied_origin not in valid_origins) or (
                request.method not in ('GET','HEAD') and (supplied_origin not in valid_origins
                    or request.headers.get('sec-fetch-site') not in (None,'same-origin'))):
            return denied(403,'Same-origin request required')
        path = request.url.path
        if continuous and path=='/api/local-owner/control':
            supplied=request.headers.get('x-owner-control','')
            if not hmac.compare_digest(supplied,app.state.owner_control_key):
                return denied(403,'Private owner launcher capability required')
        if path.startswith('/api/') and path not in public:
            check=getattr(container,'owner_access_check',None)
            if check is not None:
                try:check()
                except PermissionError:return denied(403,'Owner authorization revoked or changed')
            authenticated = sessions.authenticate(request.cookies.get(COOKIE))
            if authenticated is None:
                if path.startswith('/api/schema/'):return denied(403,'Local owner or admin session required')
                return denied(401,'Local owner session required or expired; relaunch the launcher')
            request.state.authenticated_principal = authenticated
            allowed = path in (get_routes if request.method=='GET' else post_routes)
            allowed = allowed or (request.method=='POST' and path.startswith('/api/chat/stream/') and path.endswith('/cancel'))
            allowed = allowed or (path.startswith('/api/schema/') and text2sql_path is not None
                and getattr(settings, 'schema_builder_enabled', False))
            if not allowed:return denied(403,'Outside the local owner pilot')
            if (getattr(container,'catalog_frozen',False) and request.method=='POST'
                    and path.startswith('/api/catalog/') and path!='/api/catalog/check-data'):
                return denied(403,'Catalog is pinned to the approved owner scope; explicit scope review is required' if continuous else
                    'Catalog is pinned for this enrollment; review and re-enroll after expiry')
            if request.method=='POST' and (path in ('/api/chat','/api/chat/stream',text2sql_path)
                    or path.startswith('/api/schema/')):
                try: declared=int(request.headers.get('content-length','0'))
                except ValueError:return denied(400,'Invalid request length')
                if declared > 65536:return denied(413,'Request too large')
                body = await request.body()
                if len(body)>65536:return denied(413,'Request too large')
            if request.method=='POST' and path in ('/api/chat','/api/chat/stream'):
                try: payload=json.loads(body)
                except (ValueError,TypeError):return denied(400,'Invalid request')
                if not isinstance(payload,dict):return denied(400,'Invalid request')
                if not any(payload.get('provider_mode')==p['provider']
                        and payload.get('model') in (None,p['model'],p.get('id'))
                        and payload.get('connection_id') in (None,p['id']) for p in choices):
                    return denied(400,'Select an existing approved model; unknown profiles are not executed')
                if any(payload.get(k) for k in ('history','file_ids','all_files','image_b64')):
                    return denied(400,'History, documents and images are outside this local pilot')
        from app.sql_agent.trace import set_owner_interactive, reset_owner_interactive
        is_owner = bool(getattr(getattr(request.state, 'authenticated_principal', None), 'auth_source', '') == 'local_owner_session')
        tok = set_owner_interactive(is_owner)
        try:
            response = await call_next(request)
        finally:
            reset_owner_interactive(tok)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/api/local-owner/ready')
    def ready():
        if sessions.clock()>=expires_at:return denied(503,'Authorization expired')
        check=getattr(container,'owner_access_check',None)
        if check is not None:
            try:check()
            except PermissionError:return denied(503,'Owner authorization unavailable')
        return {'ready':True,'owner_session':True}

    if continuous:
        @app.get('/api/local-owner/control')
        def control_status():
            return getattr(app.state,'owner_runtime_status',lambda: {'ready':True})()

        @app.post('/api/local-owner/control')
        async def control_action(request: Request):
            raw=await request.body()
            if len(raw)>1024:return denied(400,'Invalid control request')
            try:action=json.loads(raw).get('action')
            except (ValueError,AttributeError):return denied(400,'Invalid control request')
            if action=='bootstrap':
                try:
                    check=getattr(container,'owner_access_check',None)
                    if check is not None:check()
                except PermissionError:return denied(403,'Owner authorization unavailable')
                return {'bootstrap':sessions.issue_bootstrap()}
            if action=='stop':
                stop=getattr(app.state,'owner_shutdown',None)
                if stop is None:return denied(503,'Server lifecycle unavailable')
                stop();return {'stopping':True}
            return denied(400,'Unknown owner control action')

    @app.get('/api/local-owner/status')
    def status(request: Request):
        return {'owner_session':True,'authenticated':sessions.authenticate(request.cookies.get(COOKIE)) is not None,
                'expires_at':None if continuous else expires_at.isoformat(),'authorization_mode':'continuous' if continuous else 'pilot'}

    @app.post('/api/local-owner/bootstrap')
    async def bootstrap(request: Request):
        body=await request.body()
        if len(body)>1024:return denied(400,'Invalid bootstrap')
        try: token=json.loads(body).get('bootstrap')
        except (ValueError,AttributeError):return denied(400,'Invalid bootstrap')
        session=sessions.exchange(token)
        if session is None:return denied(401,'Bootstrap invalid, expired or already used')
        response=JSONResponse({'authenticated':True})
        response.set_cookie(COOKIE,session,httponly=True,samesite='strict',secure=False,path='/',
            max_age=None if continuous else max(0,int((expires_at-sessions.clock()).total_seconds())))
        return response

    @app.post('/api/local-owner/logout')
    def logout(request: Request):
        sessions.revoke(request.cookies.get(COOKIE))
        # Revoke admission immediately and signal existing streams using their
        # existing principal-owned cancellation events. Driver cleanup remains
        # the normal stream/executor responsibility.
        with chat._STREAM_LOCK:
            for entry in chat._ACTIVE_STREAMS.values():
                if isinstance(entry,dict) and entry.get('principal_key')==(principal.organization_id,principal.user_id):
                    entry['event'].set()
        response=JSONResponse({'logged_out':True});response.delete_cookie(COOKIE,path='/',httponly=True,samesite='strict')
        return response

    @app.get('/api/local-pilot')
    def info(current=Depends(get_authorized_principal)):
        sql_end=getattr(getattr(principal,'sql_grant',None),'expires_at',expires_at)
        active_prof = getattr(container, 'owner_default_profile', None) or (choices[0] if choices else profile)
        return {'local_test':True,'owner_session':True,'mock_mode':False,'model':active_prof['model'],
                'catalog_admin':__import__('app.sql_agent.catalog_admin',fromlist=['is_admin']).is_admin(current,container),
                **({'result_chart': True} if current == principal and text2sql_path is not None
                    and getattr(settings, 'result_chart', False) else {}),
                **({'dashboard_tab': True} if current == principal and text2sql_path is not None
                    and getattr(settings, 'dashboard_tab', False) else {}),
                **({'schema_builder': True} if current == principal and text2sql_path is not None
                    and getattr(settings, 'schema_builder_enabled', False) else {}),
                'provider':active_prof['provider'],'profile_id':active_prof['id'],'expires_at':None if continuous else expires_at.isoformat(),
                'authorization_mode':'continuous' if continuous else 'pilot','quota_enforced':not continuous,
                'build_id':(getattr(container,'owner_build',None) or {}).get('build_id'),
                'data_access_ready':sessions.clock()<sql_end and getattr(container,'sql_data_ready',lambda:True)(),
                'sql_authorized_until':None if continuous else sql_end.isoformat(),
                'sql_account_readonly':True if getattr(container,'sql_readonly_verified',False) else None,'date_filters_supported':False,
                'general_chat_enabled':bool(getattr(principal,'general_chat_enabled',False)),
                'scope':'Previously approved owner-only SQL sources and columns; not Dynamics per-user ACL',
                'metrics':getattr(container,'local_metrics',lambda:{})(),
                'model_choices':public_models(choices),
                **({'capabilities': {'text2sql': True,
                     **({'unified_chat': True,
                         'offline_rules': not getattr(container.chat_service._unified_sql, 'model_first', False)}
                        if getattr(getattr(container, 'chat_service', None), '_unified_sql', None) is not None else {})}}
                   if text2sql_path is not None else {}),
                'model_notice':getattr(container,'owner_model_notice',''),
                'examples':(['تیکتهای باز','چند تا سرنخ باز داریم؟','فرصت‌های باز','فهرست مشتریان فعال',
                    'فهرست اشخاص فعال','آخرین یادداشتش چیست؟','تعداد کل فرصتهای فروش','جدول‌ها را توضیح بده']
                    if getattr(principal,'catalog_questions',False) else
                    ['تعداد تیکتهای باز به تفکیک StateCode','تیکتهای باز','سلام'])}

    @app.get('/api/files')
    def files(current=Depends(get_authorized_principal)):return []

    @app.get('/api/llm/connection/profiles')
    def profiles(current=Depends(get_authorized_principal)):
        return {'profiles':[{'id':p['id'],'name':'Existing provider','provider':p['provider'],
            'model':p['model'],'enabled':True,'is_active':p['id']==profile['id'],'key_present':bool(p.get('api_key'))} for p in choices],
            'active_profile_id':profile['id'],'consent_given':True}

    app.include_router(chat.router,prefix='/api')
    __import__('app.api.ui_info', fromlist=['install']).install(app, get_routes)
    from app.sql_agent.catalog_admin import install
    install(app,container)
    @app.exception_handler(Exception)
    async def error(request,exc):
        response=denied(500,'Local request failed; no empty result or success was returned')
        if continuous:
            from app.sql_agent.trace import public_trace_id
            ctx=getattr(request.state,'owner_http_context',{})
            response.headers['X-Trace-ID']=public_trace_id(ctx.get('request_id','error'))
        return response
    if continuous:
        @app.middleware('http')
        async def safe_request_trace(request: Request, call_next):
            from app.sql_agent.trace import begin_http_trace,end_http_trace,http_trace_context,event,public_trace_id
            token=begin_http_trace(secrets.token_hex(6));ctx=http_trace_context()
            request.state.owner_http_context=ctx
            try:
                response=await call_next(request)
                build_id=(getattr(container,'owner_build',None) or {}).get('build_id')
                if isinstance(build_id,str) and __import__('re').fullmatch('[0-9a-f]{16}',build_id):
                    response.headers['X-LunaTech-Build']=build_id
                response.headers['X-LunaTech-Port']=str(port)
                rid=ctx['request_id'];response.headers['X-Trace-ID']=public_trace_id(rid)
                event(rid,'http_response_headers',stage='http',status_code=response.status_code,
                    policy='denied' if response.status_code in (401,403) else 'passed')
                original=response.body_iterator
                async def body():
                    complete=False
                    try:
                        async for chunk in original:yield chunk
                        complete=True
                    finally:event(rid,'http_body_closed',stage='http',cancelled=not complete,status_code=response.status_code)
                response.body_iterator=body()
                return response
            except BaseException as exc:
                event(ctx['request_id'],'http_request_failed',stage='http',error_type=type(exc).__name__)
                raise
            finally:end_http_trace(token)
    if dist is not None:
        from pathlib import Path
        if not (Path(dist)/'index.html').is_file():raise ValueError('FRONTEND_BUILD_MISSING')
        app.mount('/',StaticFiles(directory=dist,html=True))
    return app
