"""Explicit local-owner launcher. Never prints a bootstrap/session/credential."""
import argparse
import logging
import os
from pathlib import Path
import socket
import subprocess
import shutil
import threading
import time
import webbrowser
import sys
from datetime import datetime, timezone
import atexit

ROOT=Path(__file__).resolve().parent.parent

SAFE_STARTUP_CODES=frozenset('''INTERACTIVE_OWNER_ACTION_REQUIRED EXPLICIT_ENROLLMENT_REVIEW_REQUIRED
INVALID_ENROLLMENT_REVIEW EXPLICIT_OWNER_CONFIRMATION_REQUIRED ENROLLMENT_REVIEW_CHANGED
INVALID_AUTHORIZATION_WINDOW EXISTING_AUTHORIZATION_STILL_ACTIVE DIFFERENT_ENROLLMENT_ALREADY_PENDING
ENROLLMENT_PHASE_INVALID ENROLLMENT_SCOPE_CHANGED_DURING_PREFLIGHT WRONG_LAUNCHER_OWNER
LOCAL_OWNER_SETUP_REQUIRED EXISTING_CONNECTION_OR_PROVIDER_CHANGED EXISTING_APPROVED_CLOUD_ENDPOINT_REQUIRED
PRIVATE_CONFIG_ACL_UNAVAILABLE PRIVATE_CONFIG_ACL_NOT_PROTECTED PRIVATE_CONFIG_ACL_TOO_BROAD
PRIVATE_CONFIG_ACL_FORM_UNSUPPORTED PRIVATE_CONFIG_ACL_FAILED WINDOWS_OWNER_REQUIRED
APPROVED_CONNECTION_OR_SCOPE_CHANGED SQL_BUDGET_UNAVAILABLE SQL_BUDGET_INVALID_OR_SCOPE_CHANGED SQL_BUDGET_POLICY_UNSUPPORTED
AUTHORIZATION_EXPIRED SQL_BUDGET_EXHAUSTED LOOPBACK_PORT_REQUIRED ONE_ENROLLMENT_ACTION_REQUIRED
EXISTING_FRONTEND_DEPENDENCIES_REQUIRED FRONTEND_BUILD_FAILED EXPLICIT_AUTHORIZATION_END_REQUIRED
REVIEWED_SEMANTIC_CATALOG_REQUIRED REVIEWED_SEMANTIC_CATALOG_INVALID RECOMMENDED_PROFILE_CHANGED
EXISTING_PROVIDER_CREDENTIAL_MISSING EXISTING_MODEL_CHANGED EXISTING_GROQ_PROFILE_NOT_UNIQUE OWNER_POLICY_SETUP_REQUIRED'''.split())
SAFE_STARTUP_CODES=SAFE_STARTUP_CODES|frozenset('''OWNER_CONTINUOUS_SETUP_REQUIRED OWNER_ACCESS_REVOKED
OWNER_SCOPE_REAPPROVAL_REQUIRED OWNER_RUNTIME_ALREADY_ACTIVE OWNER_LOGIN_UNAVAILABLE OWNER_STARTUP_NOT_READY
SQL_OWNER_IDENTITY_NOT_APPROVED SQL_OWNER_SCHEMA_PERMISSION_NOT_READONLY SQL_OWNER_OBJECT_WRITE_OR_EXECUTE_PERMISSION
LOADED_SOURCE_MISMATCH LOADED_SOURCE_OUTSIDE_BUILD BATCH_REQUIRES_SEPARATE_PORT ONE_OWNER_ACTION_REQUIRED LOCAL_PORT_IN_USE'''.split())
SAFE_STARTUP_CODES=SAFE_STARTUP_CODES|frozenset('''SQL_SERVER_PERMISSION_NOT_READONLY SQL_DATABASE_PERMISSION_NOT_READONLY
SQL_DATABASE_ROLE_NOT_APPROVED SQL_COLUMN_PERMISSION_NOT_APPROVED SQL_COLUMN_PERMISSION_INCOMPLETE'''.split())


def startup_error_code(exc):
    """Expose only known diagnostic enums, never native errors or secrets."""
    if isinstance(exc,EOFError):return 'OWNER_INPUT_CLOSED'
    if getattr(exc,'verification_code',None) in SAFE_STARTUP_CODES:return exc.verification_code
    value=str(exc)
    if isinstance(exc,(ValueError,PermissionError)) and value in SAFE_STARTUP_CODES:return value
    if isinstance(exc,PermissionError) and value=='Approved read-only SQL connection could not be verified.':
        return 'READONLY_SQL_PREFLIGHT_FAILED'
    return 'LOCAL_STARTUP_FAILED'


def loopback_listener(port):
    if type(port) is not int or not 18001<=port<=18010:raise ValueError('LOOPBACK_PORT_REQUIRED')
    listener=socket.socket()
    try:
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        listener.bind(('127.0.0.1',port))
    except OSError:
        listener.close()
        raise ValueError('LOCAL_PORT_IN_USE') from None
    return listener


def wait_until_ready(server, port, *, attempts=30, pause=time.sleep, client_factory=None):
    """Only the normal loopback readiness endpoint permits browser bootstrap."""
    if not 18001 <= port <= 18010:raise ValueError('LOOPBACK_PORT_REQUIRED')
    if client_factory is None:
        import httpx
        client_factory=httpx.Client
    for _ in range(attempts):
        if server.should_exit:return False
        try:
            with client_factory(trust_env=False,timeout=2) as local:
                check=local.get(f'http://127.0.0.1:{port}/api/local-owner/ready')
            if check.status_code==200 and check.json().get('ready') is True:return True
        except Exception:pass
        pause(.2)
    return False


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    os.chdir(ROOT)
    logging.disable(logging.CRITICAL)
    parser=argparse.ArgumentParser()
    parser.add_argument('--setup',action='store_true')
    parser.add_argument('--enable-catalog-admin',action='store_true',help='Explicitly assign this authenticated local owner the catalog-admin role')
    parser.add_argument('--authorize-until',help='Explicit owner authorization end, ISO8601 with timezone, at most four hours')
    parser.add_argument('--review-enrollment',help='Write a metadata-only review outside Git; no SQL or server')
    parser.add_argument('--enroll-review',help='Explicit interactive owner enrollment of this exact review')
    parser.add_argument('--claim-owner-reserve',action='store_true',help='Interactive, one-way handoff of the running SQL budget to the owner')
    parser.add_argument('--port',type=int,default=18001)
    parser.add_argument('--configure-owner',action='store_true',help='One-time persistent revocable owner setup with existing pinned credentials')
    parser.add_argument('owner_action', nargs='?', choices=('reapprove-scope', 'restore-scope'))
    parser.add_argument('--add', nargs='+', default=[], metavar='SCHEMA.TABLE')
    parser.add_argument('--remove', nargs='+', default=[], metavar='SCHEMA.TABLE')
    parser.add_argument('--column', action='append', default=[], metavar='SCHEMA.TABLE.COLUMN')
    parser.add_argument('--approve-llm-policy',action='store_true',help='Explicit owner approval: catalog SQL and grounded record analysis with approved cloud profile; same SQL scope')
    parser.add_argument('--revoke-owner',action='store_true',help='Revoke local owner authorization without changing SQL permissions')
    parser.add_argument('--status',action='store_true')
    parser.add_argument('--stop',action='store_true')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--serve',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--launch-id',default='',help=argparse.SUPPRESS)
    parser.add_argument('--batch-sql-limit',type=int,help='Acceptance instance only, on a separate loopback port')
    parser.add_argument('--batch-provider-limit',type=int,help='Acceptance instance only, on a separate loopback port')
    args=parser.parse_args()
    if args.owner_action:
        if (not args.configure_owner or args.port != 18004
                or any((args.setup, args.enable_catalog_admin, args.authorize_until, args.review_enrollment,
                        args.enroll_review, args.claim_owner_reserve, args.approve_llm_policy,
                        args.revoke_owner, args.status, args.stop, args.serve,
                        args.batch_sql_limit, args.batch_provider_limit))):
            parser.error('بازتأیید دامنه فقط با configure-owner روی 18004 و به‌صورت مستقل اجرا می‌شود.')
        from app.sql_agent.owner_scope_reapproval import interactive
        raise SystemExit(interactive(args.owner_action, additions=args.add, removals=args.remove, columns=args.column))
    if args.add or args.remove or args.column:
        parser.error('افزودن و حذف دامنه به زیرفرمان reapprove-scope نیاز دارد.')
    if not 18001<=args.port<=18010:raise ValueError('LOOPBACK_PORT_REQUIRED')
    if any(v is not None and v<=0 for v in (args.batch_sql_limit,args.batch_provider_limit)):
        raise ValueError('INVALID_DIAGNOSTIC_LIMIT')
    if not any((args.setup,args.authorize_until,args.review_enrollment,args.enroll_review,args.claim_owner_reserve,args.enable_catalog_admin)):
        from app.sql_agent.owner_local_control import launch
        return launch(args)
    if sum(bool(v) for v in (args.review_enrollment,args.enroll_review,args.claim_owner_reserve))>1:
        raise ValueError('ONE_ENROLLMENT_ACTION_REQUIRED')
    if args.review_enrollment:
        from app.sql_agent.owner_enrollment import write_review
        value=write_review(args.review_enrollment)
        print('Review fingerprint: '+value['review_hash'],flush=True)
        print('No SQL submitted; no authorization registered.',flush=True)
        return
    preflight_client=None
    if args.enroll_review or args.claim_owner_reserve:
        if not sys.stdin.isatty():raise PermissionError('INTERACTIVE_OWNER_ACTION_REQUIRED')
        from app.sql_agent.owner_enrollment import confirmation_for,claim_owner_reserve
        from app.sql_agent.owner_runtime import setup_config,load_config
        if args.enroll_review:
            import json
            value=json.loads(Path(args.enroll_review).read_text(encoding='utf-8'))
            limits=value.get('review',{}).get('limits',{})
            quota=(str(limits['automatic'])+'+'+str(limits['owner'])
                if all(type(limits.get(k)) is int for k in ('automatic','owner')) else 'review-defined')
            print('Review the exact account, database, columns, relationships, policy and '+quota+' quota in the review file.',flush=True)
            print('To authorize its budgeted preflight and up to four hours, type: '+confirmation_for(value['review_hash']),flush=True)
            confirmation=input('تأیید مالک> ').strip()
            _,preflight_client=setup_config(args.authorize_until,review=args.enroll_review,
                confirmation=confirmation,keep_client=True)
        else:
            config=load_config()
            print('Automatic SQL will stop. To hand the reviewed owner reserve to this running enrollment, type: OWNER RESERVE '+config['review_hash'],flush=True)
            claim_owner_reserve(input().strip())
            print('Owner reserve claimed; the existing deadline and counter are unchanged.',flush=True)
            return
    if args.enable_catalog_admin:
        from app.sql_agent.owner_runtime import enable_catalog_admin
        enable_catalog_admin()
    if not 18001<=args.port<=18010:raise ValueError('LOOPBACK_PORT_REQUIRED')
    listener=loopback_listener(args.port)
    atexit.register(listener.close)
    from app.sql_agent.owner_runtime import setup_config,build_runtime,load_config
    if (args.setup or args.authorize_until) and not args.enroll_review:
        if not args.authorize_until:raise ValueError('EXPLICIT_AUTHORIZATION_END_REQUIRED')
        setup_config(args.authorize_until)
    if datetime.now(timezone.utc)>=datetime.fromisoformat(load_config()['authorized_until']):
        print('مجوز SQL پایان یافته است؛ فقط گفتگوی عمومی فعال خواهد بود. تمدید خودکار انجام نمی‌شود.',flush=True)
    node=shutil.which('node')
    vite=ROOT/'frontend/node_modules/vite/bin/vite.js'
    if not node or not vite.is_file():raise ValueError('EXISTING_FRONTEND_DEPENDENCIES_REQUIRED')
    target=(ROOT/'frontend/dist-owner-pilot').resolve()
    if target.parent!=(ROOT/'frontend').resolve():raise ValueError('INVALID_BUILD_TARGET')
    env=dict(os.environ,VITE_API_BASE='/api')
    built=subprocess.run([node,str(vite),'build','--outDir','dist-owner-pilot'],cwd=ROOT/'frontend',
        env=env,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if built.returncode:raise ValueError('FRONTEND_BUILD_FAILED')
    app=build_runtime(args.port,preflight_client=preflight_client)
    import uvicorn
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,workers=1,
        proxy_headers=False,access_log=False,log_config=None))
    def open_panel():
        for _ in range(100):
            if server.should_exit:return
            if server.started:
                ready=wait_until_ready(server,args.port)
                if not ready:
                    server.should_exit=True
                    print('آماده‌بودن backend تأیید نشد؛ پنل باز نشد.',flush=True)
                    return
                token=None
                try:
                    token=app.state.owner_sessions.issue_bootstrap()
                    opened=webbrowser.open(f'http://127.0.0.1:{args.port}/#owner-bootstrap={token}',new=2)
                except Exception:opened=False
                finally:token=None
                print('پنل محلی آماده است؛ ورود یک‌بارمصرف در مرورگر باز شد.' if opened else
                      'مرورگر باز نشد؛ launcher را متوقف و پس از تنظیم مرورگر پیش‌فرض دوباره اجرا کنید.',flush=True)
                if not opened:server.should_exit=True
                return
            time.sleep(.1)
        server.should_exit=True
        print('آماده‌شدن سرویس محلی تأیید نشد.',flush=True)
    threading.Thread(target=open_panel,daemon=True).start()
    try:server.run(sockets=[listener])
    finally:
        app.state.owner_sessions.close()
        listener.close()


def cli():
    try:main()
    except KeyboardInterrupt:pass
    except Exception as exc:
        code=startup_error_code(exc)
        print('راه‌اندازی انجام نشد؛ کد: '+code)
        if code in ('EXPLICIT_OWNER_CONFIRMATION_REQUIRED','OWNER_INPUT_CLOSED'):
            print('عبارت نمایش‌داده‌شده باید شخصاً در خط «تأیید مالک>» همین ترمینال وارد شود؛ تأیید چت جای آن نیست.')
        raise SystemExit(1)


if __name__=='__main__':cli()
