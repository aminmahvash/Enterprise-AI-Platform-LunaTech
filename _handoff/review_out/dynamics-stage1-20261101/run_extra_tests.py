import pathlib,subprocess,os,json
base=pathlib.Path(__file__).resolve().parent;root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');rows=[]
for f in ['backend/test_sql_agent_local_owner_session.py','backend/test_owner_live_repairs.py']:
 out=base/('extra-'+pathlib.Path(f).stem);out.mkdir(exist_ok=True)
 argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap.py'),str(root),f,str(out)]
 with (out/'output.log').open('wb') as log:p=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=120)
 rows.append(dict(file=f,argv=argv,exit=p.returncode));print(f,p.returncode,flush=True)
(base/'extra-results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
