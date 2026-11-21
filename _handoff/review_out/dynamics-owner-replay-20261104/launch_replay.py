"""Use the existing official entrypoint with the same in-memory settings.

No credentials/config/license are copied, no setup/enrollment is performed.
The only allowed lifecycle target here is isolated loopback port 18004.
"""
import os,sys,subprocess,logging
from pathlib import Path
logging.disable(logging.CRITICAL)
CANON=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');HERE=Path(__file__).parent;ROOT=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
PYTHON=CANON/'backend/.venv/Scripts/python.exe'
sys.path.insert(0,str(CANON/'backend'))
from app.core.config import get_settings
from dotenv import dotenv_values
settings=get_settings();environment=dict(os.environ)
environment.update({k:v for k,v in dotenv_values(CANON/'.env').items() if v is not None})
environment.pop('PYTHONPATH',None)
for field in ('data_dir','upload_dir','vector_store_path'):
 value=Path(getattr(settings,field));environment[field.upper()]=str(value if value.is_absolute() else (CANON/value).resolve())
environment['SQL_AGENT_READONLY_DSN']=settings.sql_agent_readonly_dsn
environment['PYTHONDONTWRITEBYTECODE']='1';environment['PYTHONIOENCODING']='utf-8'
mode=sys.argv[1] if len(sys.argv)>1 else 'inspect'
if mode=='inspect':argv=[str(PYTHON),'-B',str(HERE/'inspect_isolated.py')]
elif mode=='accept':argv=[str(PYTHON),'-B',str(HERE/'accept_owner_replay.py'),*sys.argv[2:]]
elif mode=='attest':argv=[str(PYTHON),'-B',str(HERE/'attest_isolated.py')]
elif mode=='profiles':argv=[str(PYTHON),'-B',str(HERE/'inspect_profiles.py')]
elif mode=='browser':argv=[str(PYTHON),'-B',str(HERE/'browser_replay.py')]
elif mode=='open':argv=[str(PYTHON),'-B',str(ROOT/'backend/run_owner_pilot.py'),'--port','18004']
elif mode in ('start','status','stop'):
 argv=[str(PYTHON),'-B',str(ROOT/'backend/run_owner_pilot.py'),'--port','18004','--no-browser']
 if mode!='start':argv.append('--'+mode)
 else:argv+=['--batch-sql-limit','240','--batch-provider-limit','130']
else:raise SystemExit('Only inspect/start/status/stop are allowed')
raise SystemExit(subprocess.run(argv,cwd=ROOT,env=environment).returncode)
