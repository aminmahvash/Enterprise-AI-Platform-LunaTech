import subprocess,pathlib,json,re,hashlib,ast,ctypes,os
from ctypes import wintypes
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent

def git(*a):return subprocess.check_output(['git',*a],cwd=root)
changes={}
for rev,base in [('497a82f','36c7c20'),('6d8af70','497a82f')]:
 for line in git('diff','--name-status',base,rev).decode('utf-8').splitlines():
  kind,path=line.split('\t',1);changes.setdefault(path,{})[rev]=kind
items=[]
for path,commits in changes.items():
 p=root/path
 group='runtime' if path.startswith('backend/app/') else 'launcher' if path.endswith('.bat') or path=='backend/run_owner_pilot.py' else 'test' if pathlib.Path(path).name.startswith('test_') else 'artifact' if path.startswith('artifacts/') else 'document' if path.startswith('docs/') or path.endswith('.md') else 'temporary_or_misc'
 flags=[];flaglines=[]
 if p.is_file():
  try:
   data=p.read_bytes();s=data.decode('utf-8')
   for i,line in enumerate(s.splitlines(),1):
    if re.search(r'(?i)(?:password|pwd|api_key|access_token|client_secret)\s*[:=]\s*[\x22\x27]([^\x22\x27]{5,})',line):flags.append('literal_secret_candidate');flaglines.append(i)
    if re.search(r'(?i)(sk-[a-zA-Z0-9]{18,}|gsk_[a-zA-Z0-9]{18,}|Authorization:\s*Bearer\s+\S+)',line):flags.append('token_shape_candidate');flaglines.append(i)
   if re.search(r'(?i)(CUSTOMERID|ACCOUNTID|NOTETEXT|DOCUMENTBODY)',s):flags.append('crm_fields_present_not_proof_of_live_data')
   if re.search(r'CAS-\d{3,}-[A-Z0-9]+',s):flags.append('ticket_literals_synthetic_or_real_unverified')
  except (UnicodeError,OSError):flags.append('binary_or_unreadable_not_content_verified')
 items.append({'path':path,'tracked':True,'commits':commits,'group':group,'flags':sorted(set(flags)),'candidate_lines':sorted(set(flaglines))[:30]})
(out/'changed-file-inventory.json').write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf-8')
print('CHANGED',len(items),'GROUPS',{g:sum(x['group']==g for x in items) for g in sorted(set(x['group'] for x in items))})
print('TEMPORARY',[(x['path'],x['flags']) for x in items if x['group']=='temporary_or_misc'])
# Search historical tracked text without displaying matching lines.
hits=[]
for rev in git('rev-list','--all').decode().splitlines():
 p=subprocess.run(['git','grep','-n','-I','-e','2026-11-07',rev,'--','.',':(exclude)**/.env*',':(exclude).env*'],cwd=root,capture_output=True)
 if p.returncode not in (0,1):raise RuntimeError('GIT_SEARCH_FAILED')
 for raw in p.stdout.decode('utf-8',errors='replace').splitlines():
  m=re.match(r'([^:]+):(.+?):(\d+):',raw)
  if m:hits.append({'revision':m[1],'path':m[2],'line':int(m[3])})
(out/'date-search-all-commits.json').write_text(json.dumps(hits,indent=2),encoding='utf-8')
print('DATE_SEARCH_COMMITS',len(git('rev-list','--all').splitlines()),'HITS',len(hits),'PATHS',sorted(set(x['path'] for x in hits)))
# DPAPI: evaluate only the reviewed pure crypt helper, never import runtime/config.
mod=ast.parse((root/'backend/app/services/cloud_connection.py').read_text(encoding='utf-8'))
func=next(n for n in mod.body if isinstance(n,ast.FunctionDef) and n.name=='_crypt')
ns={'ctypes':ctypes,'wintypes':wintypes,'os':os,'ModelServiceError':RuntimeError}
exec(compile(ast.Module(body=[func],type_ignores=[]),'<reviewed-dpapi-helper>','exec'),ns)
p=pathlib.Path(os.environ['LOCALAPPDATA'])/'LunaTech/sql-agent-owner-pilot/owner.bin'
if p.is_file():
 cfg=json.loads(ns['_crypt'](p.read_bytes(),decrypt=True));expiry=cfg['authorized_until']
 def scope(rev):
  parts=[]
  for name in ('schema_catalog.json','sql_sources_config.json'):
   rel='backend/app/'+name
   r=subprocess.run(['git','show',rev+':'+rel],cwd=root,capture_output=True)
   parts.append(r.stdout if r.returncode==0 else b'ABSENT:'+name.encode())
  return hashlib.sha256(b''.join(parts)).hexdigest()
 parts=[(root/'backend/app'/n).read_bytes() if (root/'backend/app'/n).exists() else b'ABSENT:'+n.encode() for n in ('schema_catalog.json','sql_sources_config.json')]
 safe={'authorized_until':expiry,'expired':datetime.now(timezone.utc)>=datetime.fromisoformat(expiry),'file_modified_utc':datetime.fromtimestamp(p.stat().st_mtime,timezone.utc).isoformat(),'scope_matches_36c7c20':cfg.get('scope_hash')==scope('36c7c20'),'scope_matches_6d8af70':cfg.get('scope_hash')==scope('6d8af70'),'scope_matches_working_tree':cfg.get('scope_hash')==hashlib.sha256(b''.join(parts)).hexdigest(),'identity_credentials_not_loaded':True}
else:safe={'config_present':False}
(out/'authorization-audit.json').write_text(json.dumps(safe,indent=2),encoding='utf-8');print('AUTHORIZATION',json.dumps(safe))
