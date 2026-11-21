from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/offline_sql_fixture.py';s=p.read_text(encoding='utf-8');s=s.replace("tree=statements[0]", "tree=statements[0].transform(lambda n:exp.Literal.string(n.this) if isinstance(n,exp.National) else n)");p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_golden_offline.py';s=p.read_text(encoding='utf-8').replace("{'created':'created_on',", "{'status':'status_code','created':'created_on',");p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/sql_agent/owner_session.py';s=p.read_text(encoding='utf-8');old="valid_origins = {origin, f'http://localhost:{port}'}";new="valid_origins = {f'http://{req_host}'}  # Match the already allowlisted Host, including its port.";assert s.count(old)==1;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/run_owner_pilot.py';s=p.read_text(encoding='utf-8')
anchor='def main():\n';assert s.count(anchor)==1
s=s.replace(anchor,'''def wait_until_ready(server, port, *, attempts=30, pause=time.sleep, client_factory=None):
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


'''+anchor)
start=s.index('                ready=False\n');end=s.index('                if not ready:',start)
s=s[:start]+'                ready=wait_until_ready(server,args.port)\n'+s[end:]
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'launcher.bat';s=p.read_text(encoding='utf-8');old='''if exist "%~dp0backend\\run_owner_pilot.py" (
    "%~dp0backend\\.venv\\Scripts\\python.exe" -B "%~dp0backend\\run_owner_pilot.py" %*
) else (
    call "%~dp0start_local.bat" %*
)''';new='''if not exist "%~dp0backend\\run_owner_pilot.py" (
    echo ERROR: Owner runtime is missing. No alternate runtime was started.
    exit /b 1
)
if not exist "%~dp0backend\\.venv\\Scripts\\python.exe" (
    echo ERROR: Project Python is missing. No alternate runtime was started.
    exit /b 1
)
"%~dp0backend\\.venv\\Scripts\\python.exe" -B "%~dp0backend\\run_owner_pilot.py" %*''';assert s.count(old)==1;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
