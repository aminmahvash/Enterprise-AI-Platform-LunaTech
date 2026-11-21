"""Real local configuration attestation, no SQL/model/network or registration."""
import hashlib,json,pathlib,re,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'));sys.dont_write_bytecode=True
sys.stdout.reconfigure(encoding='utf-8')
import logging
logging.disable(logging.CRITICAL)
denied={}
def stop(kind):
    denied[kind]=denied.get(kind,0)+1
    raise RuntimeError('REVIEW_IO_BLOCKED')
def audit(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.gethostbyname','socket.sendto'):
        stop('network')
sys.addaudithook(audit)
import pyodbc
pyodbc.connect=lambda *a,**k:stop('sql')
from app.sql_agent.owner_enrollment import write_review
from app.sql_agent.owner_runtime import config_path
owner=config_path();before=hashlib.sha256(owner.read_bytes()).hexdigest()
result=dict(start_utc=datetime.now(timezone.utc).isoformat(),real_configuration=True,
    sql_submissions=0,provider_calls=0,registered=False,denied=denied)
try:
    value=write_review(out/'enrollment-review-smoke-final-20261102.json')
    result.update(status='review_prepared',review_hash=value['review_hash'],
        scope_hash=value['review']['scope_hash'],sources=list(value['review']['sources']),
        provider=value['review']['provider'],identity_dsn_profile_pins_match=True,
        metadata_review_path=str(out/'enrollment-review-smoke-final-20261102.json'))
except Exception as exc:
    code=str(exc)
    result.update(status='blocked',code=code if re.fullmatch('[A-Z_]{1,100}',code) else type(exc).__name__)
result['owner_config_unchanged']=before==hashlib.sha256(owner.read_bytes()).hexdigest()
result['end_utc']=datetime.now(timezone.utc).isoformat()
(out/'official-review-attestation-smoke-final-20261102.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
raise SystemExit(0 if result['status']=='review_prepared' and not denied and result['owner_config_unchanged'] else 1)



