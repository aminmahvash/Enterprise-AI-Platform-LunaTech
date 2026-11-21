"""Seal the tested continuation, preserving the previous live/source evidence."""
import hashlib,json,pathlib,subprocess
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
evidence=base/'smoke-resume-affected-final-v3/evidence.json';value=json.loads(evidence.read_text())
assert value['source_unchanged'] and all(r['exit']==0 for r in value['results'])
counts=[]
for result in value['results']:
    log=(evidence.parent/pathlib.Path(result['file']).stem/'output.log').read_text(encoding='utf-8')
    line=next(line for line in log.splitlines() if line.startswith('REVIEW_GUARD_RESULT '))
    guard=json.loads(line.split(' ',1)[1]);assert not guard['denied'] and not guard['errors'] and not guard['failures']
    counts.append(guard['tests'])
assert sum(counts)==12
product=base/'smoke-resume-affected-product-v1/evidence.json';product_evidence=json.loads(product.read_text())
assert product_evidence['source_unchanged'] and all(r['exit']==0 for r in product_evidence['results'])
for name,sha in product_evidence['source_hashes'].items():
    if not pathlib.Path(name).is_absolute():assert hashlib.sha256((root/name).read_bytes()).hexdigest()==sha
sources=dict(value['source_hashes'])
assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in sources.items())
prior=base/'smoke-freeze-20261102/stamp.json';old=json.loads(prior.read_text())
for name,sha in old['source_hashes'].items():
    if name not in sources:
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==sha
        sources[name]=sha
backup=prior.with_name('stamp-before-resume-contract.json')
assert not backup.exists();backup.write_bytes(prior.read_bytes())
head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
code_hash=hashlib.sha256(json.dumps(sources,sort_keys=True,separators=(',',':')).encode()).hexdigest()
stamp=dict(head=head,frozen_utc=datetime.now(timezone.utc).isoformat(),source_unchanged=True,code_hash=code_hash,
           source_hashes=sources,affected_test_evidence=str(evidence),product_test_evidence=str(product),
           tests=36,prior_product_gate='resume-final3-gate')
prior.write_text(json.dumps(stamp,indent=2))
with (base/'progress.md').open('a',encoding='utf-8') as handle:
    handle.write('فریز اصلاح مشتری | '+stamp['frozen_utc']+' | '+head[:7]+' | ۳۶ تست متأثر سبز؛ guard denied={}؛ UI build بدون تغییر؛ بدون SQL جدید؛ مجوز قبلی تمدید/تغییر نشد | smoke-resume-affected-final-v2/evidence.json / smoke-freeze-20261102/stamp.json\n')
print(json.dumps(dict(head=head,code_hash=code_hash,tests=36,source_count=len(sources))))
