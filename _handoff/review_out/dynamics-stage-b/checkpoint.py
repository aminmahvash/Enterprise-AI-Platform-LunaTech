"""Source checkpoint only: never imports project, stages, commits or copies private state."""
from pathlib import Path
import subprocess, json, hashlib, re, difflib, datetime

ROOT=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
OUT=Path(__file__).parent
HAND=Path(r'C:\Lunatech\review_out\HANDOFF.md')
EVIDENCE=Path(r'C:\Lunatech\review_out\dynamics-sales-b-20261104')
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def sha(value):return hashlib.sha256(value).hexdigest()
def scan(value):
    patterns=(rb'gsk_[A-Za-z0-9_-]{18,}',rb'sk-[A-Za-z0-9_-]{20,}',rb'AIza[A-Za-z0-9_-]{25,}',rb'(?i)(?:PWD|Password)\s*=\s*[^;\s\"\']{4,}')
    return any(re.search(pattern,value) for pattern in patterns)
def purpose(path):
    if path.startswith('backend/test_') or '/tests/' in path:return 'offline regression/security/independent fixture coverage'
    if 'acceptance' in path:return 'fixed acceptance contract/fixture/cumulative cap'
    if 'sales_documents' in path:return 'parameterized document headers/items/relations/count/currency amounts'
    if 'validator' in path or 'sql/client' in path:return 'approved read-only source/column/relationship enforcement'
    if 'owner_' in path or 'catalog' in path or 'trace' in path:return 'isolated scope/state, provenance or accounting'
    if 'record_analysis' in path:return 'grounded writer and source witnesses'
    if 'failure' in path or 'messageState' in path:return 'typed error categories'
    return 'LLM-first ingress, typed dispatch/session state or UI rendering'
def make():
    OUT.mkdir(exist_ok=True)
    head=git('rev-parse','HEAD').decode().strip();status=git('status','--porcelain=v1','-z')
    entries=[x.decode('utf-8') for x in status.split(b'\0') if x]
    tracked=[x[3:] for x in entries if not x.startswith('??')];untracked=[x[3:] for x in entries if x.startswith('??')]
    index=Path(git('rev-parse','--git-path','index').decode().strip());index=index if index.is_absolute() else ROOT/index
    index_hash=sha(index.read_bytes());captured={};exclusions=[]
    for rel in tracked+untracked:
        p=ROOT/rel
        if not p.is_file():exclusions.append(dict(path=rel,reason='deleted/nonregular; tracked deletion represented by git diff'));continue
        raw=p.read_bytes()
        if p.name.lower().startswith('.env') or p.suffix.lower() in ('.bin','.db','.sqlite','.zip','.xlsx') or b'\0' in raw:
            raise RuntimeError('SENSITIVE_OR_BINARY_REQUIRES_EXPLICIT_REVIEW:'+rel)
        raw.decode('utf-8-sig');captured[rel]=raw
        if rel in untracked and scan(raw):raise RuntimeError('UNTRACKED_SECRET_SCAN_BLOCKED:'+rel)
    text=HAND.read_text(encoding='utf-8');handraw=text.encode()
    if scan(handraw):raise RuntimeError('HANDOFF_SECRET_SCAN_BLOCKED')
    # Zero context avoids copying untouched credential-shaped test canaries.
    patch=git('diff','--binary','--no-ext-diff','--unified=0','HEAD','--').decode('utf-8')
    for rel in untracked+['handoff/HANDOFF.md']:
        content=text if rel=='handoff/HANDOFF.md' else captured[rel].decode('utf-8')
        patch+='diff --git a/'+rel+' b/'+rel+'\nnew file mode 100644\n'
        addition=''.join(difflib.unified_diff([],content.splitlines(keepends=True),fromfile='/dev/null',tofile='b/'+rel,n=0))
        if addition and not addition.endswith('\n'):addition+='\n\\ No newline at end of file\n'
        patch+=addition
    raw=patch.encode()
    if scan(raw):raise RuntimeError('PATCH_SECRET_SCAN_BLOCKED')
    if git('status','--porcelain=v1','-z')!=status or git('rev-parse','HEAD').decode().strip()!=head or sha(index.read_bytes())!=index_hash:
        raise RuntimeError('CONCURRENT_GIT_CHANGE')
    if any((ROOT/p).read_bytes()!=b for p,b in captured.items()):raise RuntimeError('CONCURRENT_SOURCE_CHANGE')
    stamp=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3,minutes=30))).strftime('%Y%m%d-%H%M%S')
    dest=OUT/('checkpoint-'+stamp+'.patch');dest.write_bytes(raw)
    check=subprocess.run(['git','apply','--numstat','--unidiff-zero',str(dest)],cwd=ROOT,capture_output=True,text=True)
    if check.returncode:raise RuntimeError('PATCH_PARSE_FAILED')
    reverse=subprocess.run(['git','apply','--reverse','--check','--unidiff-zero','--exclude=handoff/HANDOFF.md',str(dest)],cwd=ROOT,capture_output=True,text=True)
    if reverse.returncode:raise RuntimeError('PATCH_REVERSE_CHECK_FAILED:'+reverse.stderr[:160])
    budget=json.loads((EVIDENCE/'acceptance-budget.json').read_text())
    manifest=dict(created_tehran=stamp,base_head=head,branch=git('branch','--show-current').decode().strip(),worktree=str(ROOT),patch=str(dest),patch_sha256=sha(raw),patch_lines=len(raw.splitlines()),tracked_count=len(tracked),untracked_count=len(untracked),staged_status=git('diff','--cached','--name-status').decode(),index_sha256=index_hash,status_porcelain=entries,
        files=[dict(path=p,sha256=sha(b),bytes=len(b),kind='untracked' if p in untracked else 'tracked',purpose=purpose(p)) for p,b in captured.items()]+[dict(path='handoff/HANDOFF.md',original=str(HAND),sha256=sha(handraw),bytes=len(handraw),purpose='external handoff')],exclusions=exclusions,
        secret_scan='PASS credential patterns in actual patch/untracked/HANDOFF; sensitive filenames/binary rejected',coverage='tracked zero-context diff to HEAD, related text untracked additions, external HANDOFF; no credentials/private runtime/database backup',restore='Use clean matching HEAD outside live checkout; git apply --unidiff-zero. handoff/HANDOFF.md maps to external original in manifest. No automatic application.',concurrency='HEAD/index/status/source bytes unchanged',reverse_check='PASS against current sources; external HANDOFF separately hash-recorded',normalization='Git-normalized tracked text; original raw hashes retained, no claim of identical CRLF-only restoration',normalized_paths_without_hunks=[p for p in tracked if p not in {line.split('\t',2)[2] for line in check.stdout.splitlines()}],ledger={k:budget[k] for k in ('limits','native_sql','provider','live_cycles')})
    mp=dest.with_suffix('.manifest.json');mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(patch=str(dest),manifest=str(mp),sha256=sha(raw),lines=len(raw.splitlines()),tracked=len(tracked),untracked=len(untracked),covered=len(captured)+1,exclusions=exclusions,parse='PASS',index_unchanged=sha(index.read_bytes())==index_hash)))
if __name__=='__main__':make()
