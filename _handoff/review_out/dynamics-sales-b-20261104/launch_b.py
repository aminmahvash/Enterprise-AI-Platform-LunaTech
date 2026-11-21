"""Isolated 18004 lifecycle, secure original profile, shared B cumulative ceiling."""
import os,sys,pathlib,subprocess,logging,json,runpy
logging.disable(logging.CRITICAL)
CANON=pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech');ROOT=pathlib.Path('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree');OUT=pathlib.Path(__file__).parent
sys.path.insert(0,str(CANON/'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
sys.path.insert(0,str(CANON/'backend'))
from app.core.config import get_settings
settings=get_settings()
env=dict(os.environ)
env.update({k:v for k,v in dotenv_values(CANON/'.env').items() if v is not None})
defaults_file=ROOT/'backend/owner_18004_defaults.py'
if defaults_file.is_file():
 for key,value in runpy.run_path(str(defaults_file))['STARTUP_DEFAULTS'].items():
  env[key]=os.environ.get(key,value)
for field in ('data_dir','upload_dir','vector_store_path'):
 value=pathlib.Path(getattr(settings,field));env[field.upper()]=str(value if value.is_absolute() else (CANON/value).resolve())
env.pop('PYTHONPATH',None);env['PYTHONDONTWRITEBYTECODE']='1';env['PYTHONIOENCODING']='utf-8'
env['LUNATECH_OWNER_STATE_DIR']=json.loads((OUT/'isolated-state.json').read_text())['path']
env['LUNATECH_ACCEPTANCE_BUDGET']=str(OUT/'acceptance-budget.json')
mode=sys.argv[1];args=[str(CANON/'backend/.venv/Scripts/python.exe'),'-B',str(ROOT/'backend/run_owner_pilot.py'),'--port','18004','--no-browser']
if mode in ('status','stop'):args+=['--'+mode]
elif mode=='open':args.remove('--no-browser')
elif mode in ('start','serve'):args+=['--serve' if mode=='serve' else '','--batch-sql-limit','360','--batch-provider-limit','160'];args=[a for a in args if a]
else:raise SystemExit('Expected start/status/stop/open')
raise SystemExit(subprocess.run(args,cwd=ROOT,env=env).returncode)
