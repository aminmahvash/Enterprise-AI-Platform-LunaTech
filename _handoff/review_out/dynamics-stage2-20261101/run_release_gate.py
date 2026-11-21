import pathlib,subprocess,json,os
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/'release-gate';out.mkdir(exist_ok=True)
files=['test_stage2_auth.py','test_stage2_fixture_launcher.py','test_local_auth_experience.py','test_stage2_owner_tools.py','test_golden_offline.py','test_golden_questions_contract.py','test_sales_sql_package_contract.py','test_phase3_completion_suite.py','test_sql_agent_local_owner_session.py','test_owner_live_repairs.py','test_semantic_catalog_admin.py','test_incident_natural_catalog.py','test_shared_conversational_agent.py','test_sql_agent_owner_company.py']
rows=[]
for f in files:
 dest=out/('target-'+pathlib.Path(f).stem);dest.mkdir(exist_ok=True)
 argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root),'backend/'+f,str(dest)]
 with (dest/'output.log').open('wb') as log:
  p=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=150)
 rows.append(dict(file=f,exit=p.returncode,argv=argv));(out/'target-results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');print(f,p.returncode,flush=True)







