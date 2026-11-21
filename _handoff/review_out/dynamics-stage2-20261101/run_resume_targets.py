import json,pathlib,subprocess
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
results=[]
for file in ('test_stage2_security.py','test_stage2_http_quota.py','test_owner_general_chat.py'):
    folder=out/'resume-targets'/pathlib.Path(file).stem;folder.mkdir(parents=True,exist_ok=True)
    argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(out/'offline_bootstrap_agent_enabled.py'),str(root),'backend/'+file,str(folder)]
    with (folder/'output.log').open('wb') as handle:
        result=subprocess.run(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT,timeout=150)
    results.append(dict(file=file,exit=result.returncode,argv=argv));print(file,result.returncode,flush=True)
    (out/'resume-targets/results.json').write_text(json.dumps(results,indent=2))
