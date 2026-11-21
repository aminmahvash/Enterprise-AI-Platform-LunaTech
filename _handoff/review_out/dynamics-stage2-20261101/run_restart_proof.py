import pathlib,subprocess,json
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/'restart-process-proof';out.mkdir(exist_ok=True)
prefix=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root)]
rows=[]
for name in ('restart_budget_phase1.py','restart_budget_phase2.py'):
    argv=prefix+[str(base/name),str(out)]
    with (out/(name+'.log')).open('wb') as handle:p=subprocess.run(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT,timeout=30)
    rows.append(dict(file=name,exit=p.returncode,argv=argv))
    if p.returncode:raise SystemExit(1)
processes=[];handles=[]
for i in range(4):
    handle=(out/('worker-'+str(i)+'.log')).open('wb');handles.append(handle)
    argv=prefix+[str(base/'restart_budget_worker.py'),str(out)]
    processes.append((subprocess.Popen(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT),argv))
for (p,argv),handle in zip(processes,handles):
    rc=p.wait(timeout=30);handle.close();rows.append(dict(file='restart_budget_worker.py',exit=rc,argv=argv))
state=json.loads((out/'quota.synthetic.json').read_text())
result=dict(evidence='OFFLINE_SYNTHETIC_STORAGE_NO_REAL_SQL_OR_DPAPI',processes=rows,
    automatic=state['automatic'],owner=state['owner'],owner_remaining=10-state['owner'])
(out/'results.json').write_text(json.dumps(result,indent=2))
assert all(r['exit']==0 for r in rows) and state['automatic']==50 and state['owner']==0
print('FRESH_PROCESS_AND_INTERPROCESS_LOCK_PASS',state['automatic'],state['owner'])
