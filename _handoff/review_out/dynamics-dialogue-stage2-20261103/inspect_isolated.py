"""No SQL or model. Validate the isolated checkout against existing pins."""
import sys,json,logging,hashlib
from pathlib import Path
logging.disable(logging.CRITICAL);ROOT=Path(__file__).parent/'worktree';sys.path.insert(0,str(ROOT/'backend'))
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.core.config import get_settings
cfg=r.load_config();e.check_continuous(cfg);settings=get_settings();pair,profile=r.existing_profile(settings)
assert pair==cfg['profile_owner'] and r.fingerprint(settings.sql_agent_readonly_dsn)==cfg['dsn_hash'] and r.fingerprint(json.dumps(profile,sort_keys=True))==cfg['profile_hash']
assert e.authorization_fingerprint()==cfg['scope_hash']
report=dict(root=str(r.ROOT),same_DSN_pin=True,same_profile_pin=True,scope_hash=cfg['scope_hash'],same_scope=True,authorization=cfg['mode'],sources=sorted(e.restricted_snapshot().sources),provider=profile['provider'],model=profile['model'],owner_decisions=e.restricted_snapshot().owner_decisions['source'],SQL_sent=0,provider_calls=0)
(Path(__file__).parent/'isolated-pin-check.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
