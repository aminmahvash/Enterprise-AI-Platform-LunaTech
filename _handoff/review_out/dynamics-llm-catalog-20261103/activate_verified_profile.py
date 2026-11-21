"""Select an existing profile through its official encrypted-store API."""
import sys,json,logging
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime,timezone
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
from app.core.auth import Principal
from app.services.cloud_connection import CloudConnectionStore
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
assert not control(18001) and not control(18004),'STOP_OFFICIAL_RUNTIMES_FIRST'
cfg=r.load_config();e.check_continuous(cfg);before=e.registered_budget(cfg).inspect()
u,o=cfg['profile_owner'].split(':',1);owner=Principal(u,o,'local_owner_session');store=CloudConnectionStore(get_settings());state=store._read_state(owner)
matches=[p for p in state['profiles'] if p.get('enabled',True) and p.get('provider')=='custom' and p.get('model')=='openai/gpt-oss-120b' and urlsplit(p.get('base_url','')).hostname=='api.groq.com' and p.get('api_key')]
assert len(matches)==1,'APPROVED_EXISTING_PROFILE_NOT_UNIQUE'
out=dict(utc=datetime.now(timezone.utc).isoformat(),previous_scope_hash=cfg['scope_hash'],previous_authorized_from=cfg['authorized_from'],previous_native_total=before['automatic'],previous_categories=before['attempts'],previous_failed=len(before['failed_ids']),provider='custom',host='api.groq.com',model=matches[0]['model'],same_existing_store=True,authorization_not_manually_changed=True)
store.set_active_profile(owner,matches[0]['id'])
(Path(__file__).parent/'profile-switch.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps(dict(existing_profile_selected=True,provider='Groq',model=matches[0]['model'],previous_native_total=before['automatic'],next='official configure_continuous policy update')))
