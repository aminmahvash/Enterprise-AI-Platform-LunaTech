import pathlib,subprocess,json,sys,datetime
sys.stdout.reconfigure(encoding='utf-8')
root=pathlib.Path('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree');out=pathlib.Path(__file__).parent/sys.argv[1];out.mkdir(exist_ok=True);results=[]
for name in sys.argv[2:]:
 dest=out/name[:-3];dest.mkdir(exist_ok=True)
 p=subprocess.run([r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe','-I','-S','-B',r'C:\Lunatech\review_out\dynamics-stage2-20261101\offline_bootstrap_agent_enabled.py',str(root),'backend/'+name,str(dest)],capture_output=True,text=True,encoding='utf-8')
 (dest/'run.log').write_text(p.stdout+p.stderr,encoding='utf-8');guards=[json.loads(x.split(' ',1)[1]) for x in p.stdout.splitlines() if x.startswith('REVIEW_GUARD_RESULT')]
 result=dict(file=name,exit=p.returncode,guard=guards[-1] if guards else None);results.append(result);print(json.dumps(result),flush=True)
 if p.returncode:print(p.stderr[-2500:],flush=True)
(out/'results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
