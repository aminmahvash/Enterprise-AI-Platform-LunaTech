import pathlib,subprocess,json
root=pathlib.Path(r'C:\Lunatech\review_out\dynamics-stage2-20261101\baseline-6d');out=root.parent
rows=[]
for f in ('test_semantic_catalog_admin.py','test_incident_natural_catalog.py'):
 for enabled in (False,True):
  dest=out/('baseline-'+pathlib.Path(f).stem+'-'+str(enabled));dest.mkdir(exist_ok=True)
  argv=[r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe','-I','-S','-B',str(out/('offline_bootstrap_agent_enabled.py' if enabled else 'offline_bootstrap.py')),str(root),'backend/'+f,str(dest)]
  with (dest/'output.log').open('wb') as log:p=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=90)
  rows.append(dict(file=f,agent_enabled=enabled,exit=p.returncode,argv=argv));print(f,enabled,p.returncode,flush=True)
(out/'baseline-extra-results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
