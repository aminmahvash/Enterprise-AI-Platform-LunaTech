import sys,subprocess,pathlib,json,os
base=pathlib.Path(__file__).resolve().parent
out=base/'py312';out.mkdir(exist_ok=True)
roots=[('36c7c20',pathlib.Path(r'C:\Lunatech\lunatech_baseline')),('6d8af70',pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech'))]
files=['backend/test_golden_offline.py','backend/test_golden_questions_contract.py','backend/test_sales_sql_package_contract.py','backend/test_phase3_completion_suite.py','backend/test_local_auth_experience.py']
results=[]
for rev,root in roots:
 for f in files:
  folder=out/(rev+'-'+pathlib.Path(f).stem);folder.mkdir(exist_ok=True)
  argv=[r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe','-I','-S','-B',str(base/'offline_bootstrap.py'),str(root),f,str(folder)]
  env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','PATH','LOCALAPPDATA','APPDATA','USERPROFILE')}
  with (folder/'output.log').open('wb') as log:
   try:p=subprocess.run(argv,cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=150);code=p.returncode
   except subprocess.TimeoutExpired:code='TIMEOUT'
  record={'revision':rev,'file':f,'argv':argv,'cwd':str(root),'exit':code,'log':str(folder/'output.log')};results.append(record)
  (out/'offline-results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
  print(rev+' '+f+' exit='+str(code),flush=True)

