"""Official local review and coverage export; SQL/provider/network denied."""
import hashlib,json,logging,pathlib,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
def deny(*a,**k):raise RuntimeError('PREPARE_LIVE_IO_DENIED')
def audit(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.sendto'):deny()
sys.addaudithook(audit)
import pyodbc
pyodbc.connect=deny
from app.sql_agent.owner_enrollment import write_review,restricted_snapshot
from app.sql_agent.owner_runtime import load_config,config_path,catalog_admin_enabled
from app.sql_agent.semantic_catalog import SemanticCatalogStore
from app.sql_agent.catalog import catalog_coverage
before=hashlib.sha256(config_path().read_bytes()).hexdigest()
value=write_review(out/'enrollment-review.json');old=load_config()
snapshot=restricted_snapshot();store=SemanticCatalogStore(config_path().parent/'semantic-catalog',snapshot)
coverage=catalog_coverage(store.apply(snapshot))
(out/'coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2),encoding='utf-8')
evidence=json.loads((out/'gate-v3/evidence.json').read_text())
assert evidence['source_unchanged'] and all(hashlib.sha256((root/p).read_bytes()).hexdigest()==sha for p,sha in evidence['source_hashes'].items())
result=dict(checked_utc=datetime.now(timezone.utc).isoformat(),sql_submissions=0,model_calls=0,
    scope_hash=value['review']['scope_hash'],review_hash=value['review_hash'],
    previous_authorized_until=old['authorized_until'],previous_expired=datetime.now(timezone.utc)>=datetime.fromisoformat(old['authorized_until']),
    unchanged_owner_bin=before==hashlib.sha256(config_path().read_bytes()).hexdigest(),
    catalog_admin_existing=catalog_admin_enabled(old),sources=list(value['review']['sources']),
    covered=coverage['total'],current_data_access_verified=False,
    code_hash=hashlib.sha256(json.dumps(evidence['source_hashes'],sort_keys=True).encode()).hexdigest(),
    review_path=str(out/'enrollment-review.json'),authorization_registered=False)
assert result['unchanged_owner_bin']
(out/'review-attestation.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
