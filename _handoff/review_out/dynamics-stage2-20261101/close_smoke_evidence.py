"""Closeout: local fingerprints/counter and readiness GET, no SQL/model."""
import hashlib,json,logging,pathlib,sys,urllib.request
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
def audit(event,args):
    if event=='socket.connect':
        if args[1]!=('127.0.0.1',18001):raise RuntimeError('CLOSEOUT_NETWORK_DENIED')
sys.addaudithook(audit)
import pyodbc
pyodbc.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('CLOSEOUT_SQL_DENIED'))
from app.sql_agent.owner_runtime import load_config,config_path
from app.sql_agent.owner_enrollment import registered_budget,review_document,digest
stamp=json.loads((out/'smoke-freeze-20261102/stamp.json').read_text())
source_unchanged=all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in stamp['source_hashes'].items())
config=load_config();state=registered_budget(config).inspect();document,_,_=review_document()
first=json.loads((out/'live-stage2-results.json').read_text());resume=json.loads((out/'live-stage2-resume-results.json').read_text())
native_total=len(first['native_sql'])+len(resume['native_sql'])
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open('http://127.0.0.1:18001/api/local-owner/ready',timeout=5) as response:ready=json.load(response)
result=dict(checked_utc=datetime.now(timezone.utc).isoformat(),source_unchanged=source_unchanged,
    scope_hash=config['scope_hash'],review_hash=config['review_hash'],code_hash=stamp['code_hash'],
    official_review_equal=digest(document)==config['review_hash'],authorized_from=config['authorized_from'],authorized_until=config['authorized_until'],
    budget=dict(automatic=state['automatic'],owner=state['owner'],attempts=state['attempts'],failed=len(state['failed_ids']),
                automatic_remaining=50-state['automatic'],owner_remaining=10-state['owner']),
    audited_native_sends=native_total,native_count_equal=native_total==state['automatic']+state['owner'],
    ready=ready.get('ready') is True,panel_url='http://127.0.0.1:18001',sql_readiness=False,
    browser=dict(status='NOT_RUN',reason='computer_use_could_not_verify_browser_url_policy_stop'),
    new_sql_submissions=0,new_model_calls=0)
assert source_unchanged and result['official_review_equal'] and result['native_count_equal'] and result['ready']
assert state['automatic']==50 and state['owner']==0
(out/'smoke-closeout.json').write_text(json.dumps(result,indent=2))
with (out/'progress.md').open('a',encoding='utf-8') as handle:
    handle.write('تحویل/بودجه/مرورگر | '+result['checked_utc']+' | '+stamp['head'][:7]+' | ۵۰ native send برابر شمارنده، مالک صفر؛ فریز و review برابر؛ ready=true؛ ابزار UI به علت احرازنشدن URL متوقف، browser NOT RUN؛ SQL/model تازه صفر | smoke-closeout.json\n')
print(json.dumps(result))
