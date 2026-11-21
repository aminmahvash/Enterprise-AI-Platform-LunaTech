"""Owner-authorized Gemini profiles via the existing encrypted cloud store.
Key arrives only over stdin, never command arguments or a source file.
"""
import sys,json,logging
from pathlib import Path
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
from app.core.auth import Principal
from app.services.cloud_connection import CloudConnectionStore
from app.sql_agent.owner_runtime import load_config
try:
 cfg=load_config();pair=cfg['profile_owner'];a,b=pair.split(':',1);principal=Principal(a,b,'local_owner_session')
 store=CloudConnectionStore(get_settings());state=store._read_state(principal);key=json.load(sys.stdin)['api_key']
 for model in ('gemini-3.5-flash-lite','gemini-3.8-flash'):
  old=next((p for p in state.get('profiles',[]) if p.get('provider')=='gemini' and p.get('model')==model),{})
  store.save_profile(principal,dict(id=old.get('id',''),provider='gemini',model=model,name=model,base_url='https://generativelanguage.googleapis.com',api_key=key,enabled=True))
 key=None;print(json.dumps(dict(saved=True,storage='existing DPAPI CloudConnectionStore',active_changed=False)))
except Exception as exc:print(json.dumps(dict(saved=False,error_type=type(exc).__name__,code=getattr(exc,'code',None))));raise SystemExit(1)
