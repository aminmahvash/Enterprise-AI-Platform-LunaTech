"""Fresh official review and existing-grant/quota attestation, zero SQL/model."""
import hashlib,json,logging,pathlib,re,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
denied={}
def stop(kind):
    denied[kind]=denied.get(kind,0)+1;raise RuntimeError('ATTESTATION_LIVE_IO_BLOCKED')
def audit(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.gethostbyname','socket.sendto'):stop('network')
sys.addaudithook(audit)
import pyodbc
pyodbc.connect=lambda *a,**kw:stop('sql')
from app.sql_agent.owner_enrollment import write_review,registered_budget
from app.sql_agent.owner_runtime import config_path,load_config
owner=config_path();before=hashlib.sha256(owner.read_bytes()).hexdigest()
config=load_config();review=write_review(out/'enrollment-review-smoke-resume-v3-20261102.json')
state=registered_budget(config).inspect()
result=dict(checked_utc=datetime.now(timezone.utc).isoformat(),sql_submissions=0,provider_calls=0,denied=denied,
    scope_hash=review['review']['scope_hash'],review_hash=review['review_hash'],
    code_hash=json.loads((out/'smoke-freeze-20261102/stamp.json').read_text())['code_hash'],
    same_registered_review=config['review_hash']==review['review_hash'],same_registered_scope=config['scope_hash']==review['review']['scope_hash'],
    authorized_from=config['authorized_from'],authorized_until=config['authorized_until'],
    authorization_current=datetime.now(timezone.utc)<datetime.fromisoformat(config['authorized_until']),
    budget=dict(automatic=state['automatic'],owner=state['owner'],attempts=state['attempts'],failed=len(state['failed_ids']),phase=state['phase']),
    owner_config_unchanged=before==hashlib.sha256(owner.read_bytes()).hexdigest())
(out/'existing-grant-smoke-resume-v3-attestation.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
assert all(result[k] for k in ('same_registered_review','same_registered_scope','authorization_current','owner_config_unchanged')) and not denied
assert state['automatic']==22 and state['owner']==0 and state['phase']=='automatic'
