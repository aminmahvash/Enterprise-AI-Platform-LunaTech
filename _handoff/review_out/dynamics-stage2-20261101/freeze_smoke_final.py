"""Freeze only verified current files; no application import or live I/O."""
import hashlib,json,pathlib,re,subprocess
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
evidence=json.loads((base/'smoke-affected-20261102-final/evidence.json').read_text())
assert evidence['source_unchanged'] and all(r['exit']==0 for r in evidence['results'])
sources=dict(evidence['source_hashes'])
assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in sources.items())
for path in list((root/'frontend/dist-owner-pilot').rglob('*'))+list((root/'frontend/src').rglob('*'))+[root/'frontend/vite.config.js',root/'frontend/package.json']:
    if path.is_file():sources[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
code_hash=hashlib.sha256(json.dumps(sources,sort_keys=True,separators=(',',':')).encode()).hexdigest()
head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
out=base/'smoke-freeze-20261102';out.mkdir(exist_ok=True)
stamp=dict(head=head,frozen_utc=datetime.now(timezone.utc).isoformat(),source_unchanged=True,
    code_hash=code_hash,source_hashes=sources,affected_test_evidence=str(base/'smoke-affected-20261102-final/evidence.json'),
    previous_product_gate=str(base/'resume-final3-gate/target-results.json'),ui_build='observed_exit0_tool_chunk_453949')
(out/'stamp.json').write_text(json.dumps(stamp,indent=2),encoding='utf-8')
before=base/'owner_stage2_live_acceptance.pre-smoke-20261102.py';current=base/'owner_stage2_live_acceptance.py'
diff=subprocess.run(['git','diff','--no-index','--',str(before),str(current)],cwd=root,stdout=subprocess.PIPE)
assert diff.returncode in (0,1)
(out/'entrypoint-change.diff').write_bytes(diff.stdout)
findings=[]
for path in (current,base/'test_smoke_entrypoint.py',root/'docs/DECISIONS.md',*list((root/'frontend/dist-owner-pilot').rglob('*.js'))):
    text=path.read_text(encoding='utf-8')
    if re.search(r'(?i)(gsk_[a-zA-Z0-9]{18,}|sk-[a-zA-Z0-9]{18,}|Bearer\s+[a-zA-Z0-9._-]{18,})',text):
        findings.append(dict(path=str(path),kind='token_shape_candidate'))
(out/'limited-sensitive-scan.json').write_text(json.dumps(dict(findings=findings,method='limited_patterns_plus_manual_diff_review'),indent=2))
assert not findings
with (base/'progress.md').open('a',encoding='utf-8') as handle:
    handle.write('تست/build/فریز | '+stamp['frozen_utc']+' | '+head[:7]+' | ۶ تست main و ۲ تست plan سبز؛ product gate قبلی از نظر hash بدون تغییر؛ Vite فقط خروجی معمول خود را ساخت؛ بدون live | smoke-affected-20261102-final/evidence.json / smoke-freeze-20261102/stamp.json\n')
print(json.dumps(dict(head=head,code_hash=code_hash,source_count=len(sources),sensitive_candidates=len(findings))))

