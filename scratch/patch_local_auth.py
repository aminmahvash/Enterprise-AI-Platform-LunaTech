# Patch owner_session.py
with open('backend/app/sql_agent/owner_session.py', 'r', encoding='utf-8') as f:
    text = f.read()

target_session = """        if (request.client is None or request.client.host != '127.0.0.1'
                or request.headers.get('host') != f'127.0.0.1:{port}'
                or any(k in request.headers for k in ('forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto'))):
            return denied(403,'Direct loopback Host required')
        supplied_origin = request.headers.get('origin')
        if (supplied_origin is not None and supplied_origin != origin) or (
                request.method not in ('GET','HEAD') and (supplied_origin != origin
                    or request.headers.get('sec-fetch-site') not in (None,'same-origin'))):
            return denied(403,'Same-origin request required')"""

repl_session = """        client_host = request.client.host if request.client else None
        valid_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        req_host = request.headers.get('host')
        if (client_host not in ('127.0.0.1', '::1', '::ffff:127.0.0.1')
                or req_host not in valid_hosts
                or any(k in request.headers for k in ('forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto'))):
            return denied(403,'Direct loopback Host required')
        supplied_origin = request.headers.get('origin')
        valid_origins = {origin, f'http://localhost:{port}'}
        if (supplied_origin is not None and supplied_origin not in valid_origins) or (
                request.method not in ('GET','HEAD') and (supplied_origin not in valid_origins
                    or request.headers.get('sec-fetch-site') not in (None,'same-origin'))):
            return denied(403,'Same-origin request required')"""

if target_session in text:
    text = text.replace(target_session, repl_session, 1)
    with open('backend/app/sql_agent/owner_session.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("owner_session.py patched")
elif target_session.replace('\n', '\r\n') in text:
    text = text.replace(target_session.replace('\n', '\r\n'), repl_session.replace('\n', '\r\n'), 1)
    with open('backend/app/sql_agent/owner_session.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("owner_session.py patched CRLF")
else:
    print("owner_session.py TARGET NOT FOUND")

# Patch run_owner_pilot.py
with open('backend/run_owner_pilot.py', 'r', encoding='utf-8') as f:
    rtext = f.read()

target_pilot = """    def open_panel():
        for _ in range(100):
            if server.should_exit:return
            if server.started:
                try:
                    import httpx
                    with httpx.Client(trust_env=False,timeout=2) as local:
                        check=local.get(f'http://127.0.0.1:{args.port}/api/local-owner/ready')
                    ready=check.status_code==200 and check.json().get('ready') is True
                except Exception:ready=False
                if not ready:
                    server.should_exit=True
                    print('آماده‌بودن backend تأیید نشد؛ پنل باز نشد.',flush=True)
                    return"""

repl_pilot = """    def open_panel():
        for _ in range(100):
            if server.should_exit:return
            if server.started:
                ready=False
                for _attempt in range(30):
                    if server.should_exit:return
                    try:
                        import httpx
                        with httpx.Client(trust_env=False,timeout=2) as local:
                            check=local.get(f'http://127.0.0.1:{args.port}/api/local-owner/ready')
                        if check.status_code==200 and check.json().get('ready') is True:
                            ready=True
                            break
                    except Exception:pass
                    time.sleep(.2)
                if not ready:
                    server.should_exit=True
                    print('آماده‌بودن backend تأیید نشد؛ پنل باز نشد.',flush=True)
                    return"""

if target_pilot in rtext:
    rtext = rtext.replace(target_pilot, repl_pilot, 1)
    with open('backend/run_owner_pilot.py', 'w', encoding='utf-8', newline='') as f:
        f.write(rtext)
    print("run_owner_pilot.py patched")
elif target_pilot.replace('\n', '\r\n') in rtext:
    rtext = rtext.replace(target_pilot.replace('\n', '\r\n'), repl_pilot.replace('\n', '\r\n'), 1)
    with open('backend/run_owner_pilot.py', 'w', encoding='utf-8', newline='') as f:
        f.write(rtext)
    print("run_owner_pilot.py patched CRLF")
else:
    print("run_owner_pilot.py TARGET NOT FOUND")
