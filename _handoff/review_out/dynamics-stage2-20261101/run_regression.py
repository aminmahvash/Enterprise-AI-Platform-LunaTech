import pathlib,subprocess,json,os
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/'regression';out.mkdir(exist_ok=True)
files=['test_coverage_guard.py','test_conversation_continuity.py','test_incident_count_fix.py','test_crm_context_contract.py','test_cancel_contract.py','test_incident_customer_count_contract.py','test_sales_context_continuity.py']
rows=[]
for f in files:
 dest=out/('target-'+pathlib.Path(f).stem);dest.mkdir(exist_ok=True)
 argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root),'backend/'+f,str(dest)]
 with (dest/'output.log').open('wb') as log:
  p=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=150)
 rows.append(dict(file=f,exit=p.returncode,argv=argv));(out/'target-results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');print(f,p.returncode,flush=True)






