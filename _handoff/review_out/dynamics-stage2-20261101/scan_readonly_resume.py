import pathlib,re,json,subprocess,hashlib
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
external=pathlib.Path(r'C:\Users\Administrator\.gemini\antigravity\brain\e9f2b8fd-b6ea-4e0c-8b3d-5b75f4639edf\scratch')
findings=[]
for directory in (root/'scratch',external):
 for p in directory.rglob('*'):
  if not p.is_file():continue
  try:s=p.read_text(encoding='utf-8-sig')
  except (OSError,UnicodeError):continue
  types=[]
  if re.search(r'(?i)(sk-[a-zA-Z0-9]{18,}|gsk_[a-zA-Z0-9]{18,}|Bearer\s+[a-zA-Z0-9._-]{18,})',s):types.append('token_shape_candidate')
  if re.search(r'(?i)(?:password|pwd|api_key|access_token|client_secret)\s*[:=]\s*[\x22\x27][^\x22\x27\r\n]{5,}[\x22\x27]',s):types.append('credential_literal_candidate')
  if re.search(r'(?i)(get_settings\(|load_dotenv|\.env|readonly_dsn|pyodbc.connect)',s):types.append('runtime_config_or_database_access_code')
  if 'setup_config(' in s or 'owner.bin' in s:types.append('authorization_config_reference_not_execution_proof')
  if types:findings.append(dict(path=str(p),types=types))
(out/'scratch-scan-resume.json').write_text(json.dumps(findings,indent=2),encoding='utf-8')
# Candidate customer data, no matching value leaves memory or enters the artifact.
paths=subprocess.check_output(['git','diff','--diff-filter=A','--name-only','36c7c20','497a82f','--','artifacts'],cwd=root).decode().splitlines();candidates=[]
for name in paths:
 p=root/name
 try:s=p.read_text(encoding='utf-8-sig')
 except (OSError,UnicodeError):continue
 tags=[]
 if re.search(r'(?i)[\x22\x27](?:NoteText|Description|CustomerIdName|account_id|customer_id|TicketNumber)[\x22\x27]\s*[:=]',s):tags.append('crm_record_field_values')
 if re.search(r'CAS-\d{3,}-[A-Z0-9]+',s):tags.append('ticket_identifier_literal')
 if tags:
  candidates.append(dict(path=name,types=tags,synthetic_markers_present=bool(re.search(r'(?i)SYNTHETIC|SENTINEL|fixture|mock|golden',s)),classification='candidate_only_not_proven_live_data'))
(out/'tracked-data-candidates-resume.json').write_text(json.dumps(candidates,indent=2),encoding='utf-8')
print('SCRATCH_SCAN files_with_findings',len(findings),'token_or_credential_candidates',sum(any(t in x['types'] for t in ('token_shape_candidate','credential_literal_candidate')) for x in findings))
print('TRACKED_CRM_CANDIDATES',len(candidates),'without_synthetic_marker',sum(not x['synthetic_markers_present'] for x in candidates))

