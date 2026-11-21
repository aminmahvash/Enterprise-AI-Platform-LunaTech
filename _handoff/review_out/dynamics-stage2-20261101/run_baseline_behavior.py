import pathlib,subprocess,json,runpy,sys
out=pathlib.Path(__file__).resolve().parent;root=out/'baseline-6d'
rows=[]
# Behavioral baseline uses unchanged new test assertions; the new metadata helper unit
# has no implementation at the old revision and is explicitly not a behavioral baseline.
selector=out/'baseline_behavior_selector.py'
selector.write_text("import runpy,unittest,sys\nn=runpy.run_path(r'C:\\Lunatech\\Enterprise-AI-Platform-LunaTech\\backend\\test_stage2_owner_tools.py',run_name='stage2_cases')\nc=n['OwnerTools']\ns=unittest.TestSuite(c(k) for k in c.__dict__ if k.startswith('test_') and k!='test_state_codes_are_read_from_tenant_metadata')\nr=unittest.TextTestRunner(verbosity=1).run(s)\nsys.exit(0 if r.wasSuccessful() else 1)\n",encoding='utf-8')
for file in ('backend/test_coverage_guard.py',str(selector)):
 dest=out/('baseline-coverage' if file.startswith('backend') else 'baseline-new-behavior');dest.mkdir(exist_ok=True)
 argv=[r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe','-I','-S','-B',str(out/'offline_bootstrap_agent_enabled.py'),str(root),file,str(dest)]
 with (dest/'output.log').open('wb') as log:p=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=120)
 rows.append(dict(file=file,argv=argv,exit=p.returncode));print(pathlib.Path(file).name,p.returncode,flush=True)
(out/'baseline-behavior-results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
