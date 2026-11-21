"""Existing owner's loopback launcher lifecycle; private capability, no network login bypass."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import webbrowser


def record_path(port):
    from app.sql_agent.owner_runtime import config_path
    return config_path().parent/('runtime-'+str(port)+'.bin')


def read_record(port):
    from app.sql_agent.owner_enrollment import private_acl
    from app.sql_agent.sql_budget import BudgetStore
    path=record_path(port);private_acl(path.parent)
    return BudgetStore(path).read() if path.exists() else None


def control(port, action=None):
    import httpx
    record=read_record(port)
    if not record or not record.get('control_key'):return None
    origin='http://127.0.0.1:'+str(port)
    headers={'Origin':origin,'X-Owner-Control':record['control_key']}
    try:
        with httpx.Client(trust_env=False,timeout=2) as client:
            result=client.get(origin+'/api/local-owner/control',headers=headers) if action is None else client.post(
                origin+'/api/local-owner/control',headers=headers,json={'action':action})
        if result.status_code!=200:return None
        value=result.json()
        if action is None and value.get('runtime_id')!=record.get('runtime_id'):return None
        return value
    except (httpx.HTTPError,ValueError):return None


def frontend_build(root):
    paths=[*sorted((root/'frontend/src').rglob('*')),*sorted((root/'frontend/public').rglob('*')),
           root/'frontend/package.json',root/'frontend/package-lock.json',root/'frontend/index.html',root/'frontend/vite.config.js']
    digest=hashlib.sha256()
    for path in paths:
        if path.is_file():digest.update(str(path.relative_to(root)).encode()+path.read_bytes())
    version=digest.hexdigest();dist=root/'frontend/dist-owner-pilot';stamp=dist/'owner-build.json'
    if stamp.exists() and (dist/'index.html').is_file():
        try:
            if json.loads(stamp.read_text(encoding='utf-8')).get('source_hash')==version:return version,False
        except (ValueError,OSError):pass
    node=shutil.which('node');vite=root/'frontend/node_modules/vite/bin/vite.js'
    if not node or not vite.is_file():raise ValueError('EXISTING_FRONTEND_DEPENDENCIES_REQUIRED')
    result=subprocess.run([node,str(vite),'build','--outDir','dist-owner-pilot'],cwd=root/'frontend',
        env=dict(os.environ,VITE_API_BASE='/api'),capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('FRONTEND_BUILD_FAILED')
    stamp.write_text(json.dumps(dict(source_hash=version)),encoding='utf-8')
    return version,True


def _status_print(value):
    # Only this explicit projection may reach the terminal; never a capability.
    safe={k:value.get(k) for k in ('running','ready','pid','started_utc','build_id','runtime_id','loaded_code_verified',
        'frontend_hash','url','log_path','provider','model','authorization_mode','authorization_active','trace_healthy','native_sql_attempts','provider_attempts','sql_total') if k in value}
    print(json.dumps(safe,ensure_ascii=False),flush=True)


def _open(port):
    value=control(port,'bootstrap')
    if not value or not isinstance(value.get('bootstrap'),str):raise ValueError('OWNER_LOGIN_UNAVAILABLE')
    token=value['bootstrap']
    try:return webbrowser.open('http://127.0.0.1:'+str(port)+'/#owner-bootstrap='+token,new=2)
    finally:token=None;value.clear()


def _serve(args):
    import run_owner_pilot as launcher
    from app.sql_agent import owner_runtime as runtime
    from app.sql_agent.owner_enrollment import configure_continuous
    from app.sql_agent.sql_budget import BudgetStore
    listener=launcher.loopback_listener(args.port)
    preflight=None
    try:
        if args.configure_owner:
            kwargs=dict(keep_client=True)
            if getattr(args,'approve_llm_policy',False):kwargs['allow_policy_update']=True
            _,preflight=configure_continuous(**kwargs)
        config=runtime.load_config()
        if config.get('schema_version')!=3:raise PermissionError('OWNER_CONTINUOUS_SETUP_REQUIRED')
        runtime.authorization_end(config)
        frontend_hash,_=frontend_build(runtime.ROOT)
        app=runtime.build_runtime(args.port,preflight_client=preflight)
        sink=app.state.owner_trace;build=app.state.owner_build
        if args.batch_sql_limit is not None or args.batch_provider_limit is not None:
            if args.port==18001:raise ValueError('BATCH_REQUIRES_SEPARATE_PORT')
            sink.sql_limit=args.batch_sql_limit;sink.provider_limit=args.batch_provider_limit
        import uvicorn
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,workers=1,reload=False,
            proxy_headers=False,access_log=False,log_config=None))
        runtime_id=sink.runtime_id;started=datetime.now(timezone.utc).isoformat()
        def status():
            from app.sql_agent.owner_enrollment import check_continuous
            try:check_continuous(config);authorized=True
            except PermissionError:authorized=False
            return dict(running=True,ready=server.started and not server.should_exit and authorized,pid=os.getpid(),started_utc=started,
                build_id=build['build_id'],runtime_id=runtime_id,loaded_code_verified=build['loaded_code_verified'],
                frontend_hash=frontend_hash,url='http://127.0.0.1:'+str(args.port),log_path=str(sink.path),
                authorization_mode='continuous',trace_healthy=not sink.failed,**app.state.owner_provider,
                native_sql_attempts=sink.sql_attempts,provider_attempts=sink.provider_attempts,
                authorization_active=authorized,sql_total=app.state.owner_metrics().get('sql_total'))
        app.state.owner_runtime_status=status
        app.state.owner_shutdown=lambda:setattr(server,'should_exit',True)
        manifest=runtime.config_path().parent/'builds';manifest.mkdir(exist_ok=True)
        try:head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=runtime.ROOT,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
        except (OSError,subprocess.SubprocessError):head='unavailable'
        (manifest/(build['build_id']+'.json')).write_text(json.dumps(dict(build,git_head=head,frontend_hash=frontend_hash),indent=2),encoding='utf-8')
        BudgetStore(record_path(args.port)).write(dict(pid=os.getpid(),runtime_id=runtime_id,control_key=app.state.owner_control_key,
            launch_id=args.launch_id,build_id=build['build_id'],started_utc=started))
        server.run(sockets=[listener])
    finally:
        if preflight is not None:preflight.close()
        listener.close()


def launch(args):
    from app.sql_agent import owner_runtime as runtime
    from app.sql_agent.owner_enrollment import private_acl,revoke_continuous
    from app.sql_agent.sql_budget import BudgetStore
    if sum(bool(v) for v in (args.configure_owner,args.revoke_owner,args.status,args.stop))>1:
        raise ValueError('ONE_OWNER_ACTION_REQUIRED')
    private_acl(runtime.config_path().parent)
    if args.serve:
        try:return _serve(args)
        except Exception as error:
            import run_owner_pilot as launcher
            BudgetStore(record_path(args.port)).write(dict(launch_id=args.launch_id,error=launcher.startup_error_code(error)))
            raise
    if args.revoke_owner:
        revoke_continuous();control(args.port,'stop');print('Owner access revoked; SQL rights were not changed.',flush=True);return
    current=control(args.port)
    if args.status:
        _status_print(current or dict(running=False,ready=False,url='http://127.0.0.1:'+str(args.port)));return
    if args.stop:
        result=control(args.port,'stop')
        print('Owner runtime stopping.' if result else 'No authenticated owner runtime found; no process stopped.',flush=True);return
    if current and current.get('ready'):
        if args.configure_owner:raise ValueError('OWNER_RUNTIME_ALREADY_ACTIVE')
        if not args.no_browser:_open(args.port)
        _status_print(current);return
    if current and current.get('running'):
        raise ValueError('OWNER_RUNTIME_ALREADY_ACTIVE')
    if not args.configure_owner:
        config=runtime.load_config()
        if config.get('schema_version')!=3:raise PermissionError('OWNER_CONTINUOUS_SETUP_REQUIRED')
        runtime.authorization_end(config)
    # A detached ordinary process, not autostart or a Windows service. Its
    # protected control endpoint handles stop; unrelated PIDs are never killed.
    nonce=secrets.token_hex(12)
    command=[sys.executable,'-B',str(runtime.ROOT/'backend/run_owner_pilot.py'),'--serve','--port',str(args.port),'--launch-id',nonce]
    if args.configure_owner:command.append('--configure-owner')
    if getattr(args,'approve_llm_policy',False):
        if not args.configure_owner:raise ValueError('OWNER_POLICY_SETUP_REQUIRED')
        command.append('--approve-llm-policy')
    for option,value in (('--batch-sql-limit',args.batch_sql_limit),('--batch-provider-limit',args.batch_provider_limit)):
        if value is not None:command.extend([option,str(value)])
    subprocess.Popen(command,cwd=runtime.ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0))
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        record=read_record(args.port)
        if record and record.get('launch_id')==nonce:
            if record.get('error'):raise ValueError(record['error'])
            current=control(args.port)
            if current and current.get('ready'):
                if not args.no_browser:_open(args.port)
                _status_print(current);return
        time.sleep(.25)
    raise ValueError('OWNER_STARTUP_NOT_READY')
