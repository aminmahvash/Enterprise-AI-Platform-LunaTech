"""Consolidate existing evidence only; no SQL/provider/browser calls."""
from pathlib import Path
import json,hashlib,subprocess,datetime,re,os,sys
E=Path(__file__).parent;W=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree');C=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');F=Path(r'C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004')
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def git(*a):return subprocess.check_output(['git',*a],cwd=W).decode().strip()
def write(name,value):
 text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2)
 assert not any(re.search(p,text) for p in (r'gsk_[A-Za-z0-9_-]{18,}',r'sk-[A-Za-z0-9_-]{20,}',r'AIza[A-Za-z0-9_-]{25,}')),'Secret pattern in report'
 (E/name).write_text(text,encoding='utf-8')
stamp=datetime.datetime.now(datetime.timezone.utc).isoformat();head=git('rev-parse','HEAD');assert head.startswith('d55749b') and not git('status','--porcelain')
b=read(E/'acceptance-budget.json');m=b['active_mission'];used={k:b[k]-m['start'][k] for k in m['allowance']};remaining={k:b['limits'][k]-b[k] for k in m['allowance']}
assert b['native_sql']==224 and b['provider']==28 and b['live_cycles']==2
manifest=read(F/'builds/bdbdbb85e38a34b9.json');bad=[p for p,h in manifest['backend_sources'].items() if sha(W/p)!=h];policy_bad=[p for p,h in manifest['policy_sources'].items() if sha(Path(p))!=h];assert not bad and not policy_bad
baseline=read(E/'baseline-snapshot.json');canonical={p:h for p,h in baseline['canonical_files'].items() if '__pycache__' not in p and not p.endswith('.pyc')};canonical_bad=[p for p,h in canonical.items() if sha(C/p)!=h]
shared=Path(r'C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-owner-pilot');shared_bad=[p for p,h in baseline['shared_state'].items() if sha(shared/p)!=h]
write('continuation-attestation.json',dict(observed_utc=stamp,head=head,working_tree='clean',backend_files=len(manifest['backend_sources']),backend_mismatches=bad,policy_mismatches=policy_bad,canonical_noncache_checked=len(canonical),canonical_mismatches=canonical_bad,shared_runtime_files_checked=4,shared_mismatches=shared_bad,env_acl='explicit owner-authorized restriction only; contents not copied',runtime=dict(port=18004,pid=10948,build='bdbdbb85e38a34b9',runtime_id='60e04a14986831c2',ready=True,provider_attempts=0),live_tested_build='415f3bd147bfcb5b',policy_change='removed five unbound activity self-edges after 429; no provider retest'))

# Verify the final real policy closes unbound activity reads while retaining the scoped JOIN.
os.environ['LUNATECH_OWNER_STATE_DIR']=str(F);sys.path.insert(0,str(W/'backend'))
from dataclasses import replace
from app.sql_agent.owner_enrollment import restricted_snapshot,CONTRACTS
from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore
from app.sql_agent.validator import validate_and_bound,SqlValidationError
s=restricted_snapshot();grant=PersonalSqlGrant('LunaGroup_MSCRM',s.catalog_version,tuple((v['schema']+'.'+v['physical_name'],tuple(v['columns'])) for v in s.sources.values()),datetime.datetime.max.replace(tzinfo=datetime.timezone.utc),approved_contracts=CONTRACTS)
s=with_approved_contracts(replace(s,access_grant=grant,catalog_llm=True));s=SemanticCatalogStore(F/'semantic-catalog',s).apply(s)
try:validate_and_bound('SELECT TOP 20 a.ActivityId FROM dbo.ActivityPointerBase a JOIN dbo.ActivityPointerBase b ON a.ActivityId=b.ActivityId',snapshot=s,max_rows=20)
except SqlValidationError:pass
else:raise AssertionError('Unbound activity read accepted')
validate_and_bound('SELECT TOP 20 a.ActivityId FROM dbo.ActivityPointerBase a JOIN dbo.Incident p ON a.RegardingObjectId=p.IncidentId AND a.RegardingObjectTypeCode=112 WHERE p.IncidentId=? AND a.ActivityTypeCode=? ORDER BY a.CreatedOn DESC,a.ActivityId DESC',snapshot=s,max_rows=20)

g=read(E/'gate-matrix.json');run=g['manual_stabilization_runs'][-1];assert run['result']=='STOPPED'
prior=g.get('owner_manual_trace_causes',{});causes={}
for rid in ('f965076c0825','bd9ba9faa53b','d12b8b54f290','7a4acb4fcee7'):causes[rid]=dict(classification='confirmed',provider='Groq',model='openai/gpt-oss-120b',http=400,cause='MODEL_JSON_INVALID/json_keys; required/extra-key mismatch; exact missing fields not retained in historical trace')
causes['3a0eabf48bfb']=dict(classification='confirmed',provider='Groq',http=429,cause='OPENAI_QUOTA; rate versus daily/account/token quota not established')
for rid in ('762808aee51d','79fd57378bc1'):causes[rid]=dict(classification='confirmed',provider='local',model='qwen2.5:14B',cause='MODEL_TIMEOUT; local response deadline, infrastructure cause unknown')
g.update(observed_utc=stamp,head=head,build='bdbdbb85e38a34b9',live_test_build='415f3bd147bfcb5b',owner_manual_trace_causes=prior,owner_manual_causes_classified=causes)
g['gates']={'offline':'PASS: 242/242 backend, 26/26 UI, build; deterministic/mock proof only','core':'BLOCKED on Groq429 at Q2','sales':'BLOCKED live; offline metrics and items PASS','integrated':'BLOCKED: remaining normal + all HTTP SSE/browser NOT_RUN','transfer_18001':'PROHIBITED by current owner instruction'}
for q in g['questions']:
 match=next((x for x in run['cases'] if x['question']==q['id']),None)
 q.update(normal=match['result'] if match else 'NOT_RUN',normal_trace=match['trace'] if match else None,normal_build='415f3bd147bfcb5b' if match else None,SSE='NOT_RUN',browser='NOT_RUN',blocker='Groq429 live stop; no retry; final narrowed policy has readiness only')
g['manual_stabilization_summary']=dict(normal_planned=25,normal_attempted=2,normal_pass=1,normal_fail=1,normal_not_run=23,first_attempt_pass=1,first_attempt_denominator=2,retried_requests=0,retried_pass=0,retried_denominator=0,SSE_pass=0,SSE_planned=25,browser='NOT_RUN: prior gates blocked',demo_questions=['سلام'],demo_10='BLOCKED: fewer than ten live PASS cases for this code version',final_bound_activity_policy_offline='PASS negative unbound self-join and positive typed parent JOIN; no SQL/model',current_runtime_live='NOT_RUN after narrower policy; same committed product bytes')
g['analytical_results']=[dict(id='A1',question='کدام مشتری بیشترین تیکت را داشته؟',historical_trace='5b1e5bcda201',root_cause='planner/tool contract lacked grouped ranking; no SQL/validator execution, not a permission rejection',offline='PASS independent fixture tie/null/account-contact oracle',normal='NOT_RUN',SSE='NOT_RUN',capability='implemented; live BLOCKED'),dict(id='A2',question='فاکتور با بیشترین مبلغ برای کدام شرکت است؟',historical_trace='df0c076eda8f',root_cause='planner/tool contract lacked per-currency maximum; no SQL execution, not a permission rejection',offline='PASS independent company-only per-currency/null/tie oracle',normal='NOT_RUN',SSE='NOT_RUN',capability='implemented; live BLOCKED')]
write('gate-matrix.json',g)
rows='\n'.join('| '+str(q['id'])+' | '+q['question']+' | '+q['offline']+' | '+q['normal']+' | '+q['SSE']+' | '+q['browser']+' | '+str(q.get('normal_trace') or '-')+' |' for q in g['questions'])
write('gate-matrix.md','# ماتریس تثبیت دستی — BLOCKED\n\nCommit d55749b؛ اجرای زنده build415f3bd147bfcb5b؛ runtime نهایی bdbdbb85e38a34b9 پس از تنگ‌کردن policy فعالیت، فقط readiness دارد.\nآفلاین242/242 backend، UI26/26 و build PASS؛ این‌ها عملکرد مدل زنده نیستند. normal:1PASS/2اجرا از25، 1FAIL و23NOT_RUN؛ SSE0/25 و مرورگرNOT_RUN؛ retry0/0.\n\n| شماره | سؤال | آفلاین محدود | normal | HTTP SSE | مرورگر | trace |\n|---|---|---|---|---|---|---|\n'+rows+'\n\nسلام trace890d900b792e PASS/SQL0؛ Q2 trace48d6a365d2fd HTTP429 پیش از SQL، بدون retry.\nA1/A2 آفلاین مستقل PASS، زنده NOT_RUN/BLOCKED. هفت علت و دو سؤال تحلیلی با تفکیک دقیق در JSON همراه‌اند.\nگیت SQL-error/permission و حفظ state فقط آفلاین PASS؛ هیچ پذیرش مدل زنده یا SSE شبیه‌سازی‌شده به‌عنوان واقعی شمرده نشده است.\n')
caps=read(E/'capability-matrix.json')
for x in caps:x['live']='BLOCKED / NOT_RUN (provider429); only greeting had live PASS'
caps.extend([dict(capability='Exact customer ticket ranking with ties and account/contact types',status='محدود',implementation='prepared SQL + independent fixture PASS; NULL/unknown types explicitly excluded',live='BLOCKED'),dict(capability='Maximum company invoice per currency, all ties, header only',status='محدود',implementation='prepared SQL + independent fixture PASS; no cross-currency comparison',live='BLOCKED'),dict(capability='Record-bound notes/emails and opportunity line items',status='محدود',implementation='18 approved sources; 52 relationships; email summary only via ActivityPointerBase, typed parent JOIN; self-edges denied',live='BLOCKED')])
write('capability-matrix.json',caps);write('capability-matrix.md','# قابلیت‌های فعلی — هیچ پذیرش کامل زنده ندارند\n\n| قابلیت | وضعیت | پیاده‌سازی / شاهد | زنده |\n|---|---|---|---|\n'+'\n'.join('| '+' | '.join(x[k] for k in ('capability','status','implementation','live'))+' |' for x in caps)+'\n')

summary='''# تحویل تثبیت دستی — BLOCKED

## انجام‌شده با شاهد
Commit اولیه cd0195a؛ نسخه فعلی d55749bdeb3ea080760cb5b760d160bb8d75e125؛ working tree تمیز و بررسی اسرار PASS. C-1 با RED/GREEN بسته شد، ACL.env محدود شد (بازگشت در progress.md). کلید فقط در config محافظت‌شده18004 است؛ 18001/launcher تغییر نکردند.
۲۴۲/۲۴۲ تست backend و۲۶/۲۶ UI وbuild PASS. دو شاخص تحلیلی با fixture مستقل، تساوی/null/نوع مشتری/ارز PASS آفلاین؛ retry محدود و عدم تکرارSQL/history، state و binding کلید در normal/SSE به‌صورت fixture آزموده شدند. پشتیبانی strict output طبق Groq https://console.groq.com/docs/structured-outputs و health واقعی200 احراز شد؛ این گواه معنای همه سؤال‌ها نیست.
Status از StringMapBase فعلی entity/attribute/language؛ زمان نامعلوم خام باقی است. یادداشت خالی محدود به داده در دسترس، پیشنهاد بدون کنترل فنی تأییدنشده، GUID بازشونده. فعالیت‌ها تنها مرتبط با رکورد؛ پنج self-edge اضافی در کنترل آفلاین شناسایی و حذف شدند، negative وpositive parent-JOIN PASS بدون SQL.
## باقی‌مانده
normal1/25 PASS (1/2 اجرا،1FAIL،23NOT_RUN)، SSE0/25 وbrowser NOT_RUN؛ retry0/0. سلام trace890d900b792e، شکستQ2 trace48d6a365d2fd. A1/A2 زندهNOT_RUN. دمو۱۰سؤالی ساخته نشد؛ تنها سلام شاهد PASS این کد را دارد.
## مانع
Groq429 پیش ازSQL؛ نوع دقیق محدودیت سهمیه/نرخ از شاهد موجود معلوم نیست. اجرای زنده متوقف شد و درخواست تازه یاretry انجام نشد. EmailBase.ActivityId، ActivityPartyBase.ActivityPartyId وUoMBase.UoMId خطای229؛ OpportunityBase.OriginatingLeadId وCustomerIdType SELECT0؛ درخواست ستون‌های لازم در permission-request.md. پاسخ‌دهندهٔ تیکت و ACL کاربران Dynamics احراز نشده‌اند.
هفت علت: f965076c0825/bd9ba9faa53b/d12b8b54f290/7a4acb4fcee7=Groq400/json_keys؛3a0eabf48bfb=Groq429؛762808aee51d/79fd57378bc1=timeout محلیQwen، نهGroq. نام کلیدهای JSON ناقص و علت زیرساخت timeout در trace تاریخی نیست.
## قدم بعدی
پس از رفع بیرونی محدودیت provider، ابتداHANDOFF/ledger/manifest/runtime فقط‌خواندنی بررسی شود؛ بودجه صفر نشود و ادامه فقط موارد رد/اجرانشده و رگرسیون مرتبط باشد. انتقال18001 اکنون ممنوع است؛ پیش‌شرط آینده: اجازه جداگانه، normal/SSE و smoke واقعی، مجوزهای مؤثر/ACL مناسب، همسان‌سازی scope/profile ایمن و rollback معتبر. RAG شروع نشود.
'''
summary+='\nRuntime18004: http://127.0.0.1:18004 build bdbdbb85e38a34b9 / PID10948؛ code=d55749b. تست زنده قبل از حذف self-edge روی build415f3bd147bfcb5b بود؛ policy نهایی بعد از آن فقط readiness و بررسی آفلاین دارد.\n'
summary+='بودجه مأموریت: '+str(used)+' از360SQL/160provider/3دور؛ تجمعی224/28/2؛ باقی '+str(remaining)+'. همه preflightها، failureها وhealth درledger هستند.\n'
write('delivery-stage-b.md',summary)
m.update(stopped_utc=stamp,status='automated_live_stopped_provider429',end_counts={k:b[k] for k in m['allowance']},consumed=used,remaining=remaining,code_commit=head,tested_build='415f3bd147bfcb5b',final_ready_build='bdbdbb85e38a34b9',live_retry_requests=0)
write('acceptance-budget.json',b)
with (E/'progress.md').open('a',encoding='utf-8') as f:
 f.write('\n## Final owner-manual stabilization '+stamp+'\n'+summary+'\nACL after: Administrator/SYSTEM/Administrators F only. Scope fingerprint loop: before snapshot1.212s/fingerprint0.887s, after0.424s/0.062s; same checks per snapshot, no cross-request cached authorization. Startup costs and all failed preflights counted. Final policy activity-only-parent actual offline validator RED/GREEN; no SQL or model used. Historical353-file metric replaced by noncache source comparison in attestation.\n')
lines=['# HANDOFF — تثبیت دستی B / 2026-11-05 / BLOCKED provider429','Worktree: '+str(W)+'؛ branch codex/dialogue-time-stage2-20261103؛ working tree تمیز.','Commit فعلی '+head+'؛ checkpoint cd0195a؛ secrets scan PASS؛ .env/state/CRM وارد commit نشد.','C-1 owner fail-closed؛ ACL.env فقطAdministrator/SYSTEM/Administrators، دستورrollbackSDDL در progress.md؛ کلید جدید فقطowner.bin18004، shared profile تغییر نکرد.','LLM-first حفظ شد؛ retryموقت حداکثر۱ باRetry-After، quota/auth/schema بدونretry؛ state وSQL/history تک‌ثبت باfixture normal/SSE PASS.','خواندن فروش/اقلام و رتبه‌بندی مشتری/بیشینه فاکتور به تفکیک ارز باtie/null/type آفلاینPASS؛18منبع/52رابطه؛ فعالیت فقط JOIN والد،self-edge رد می‌شود.','Status ازStringMapBase فعلیentity/attribute/lang؛ زمانunconfirmed؛ عدم یادداشت فقط در داده قابل دسترس؛ GUID بازشونده؛ بدون ادعای فنی بی‌شاهد.','آفلاین242/242 backend (23فایل)،UI26/26،buildPASS؛ لاگ continuation-regression وcontinuation-ui-all/build در پوشه شواهد.','زنده build415f3bd147bfcb5b:normal1PASS/2اجرا از25؛Q2FAIL429 trace48d6a365d2fd؛SSE0/25/browserNOT_RUN؛retry0/0؛A1/A2 زندهNOT_RUN؛ دمو۱۰سؤالی احراز نشد.','Runtime18004 حاضر: http://127.0.0.1:18004،PID10948،buildbdbdbb85e38a34b9،runtime60e04a14986831c2؛ policy پس از429 فقط تنگ‌تر شد و بدون درخواست مدل دوباره بار شد.','مصرف مأموریت SQL138/360،provider4/160،دور1/3؛ تجمعی224/28/2؛ باقی222/156/2؛ same acceptance-budget.json؛ preflight/failure/health همه حساب شدند.','SELECT229: dbo.EmailBase(ActivityId + headers)،dbo.ActivityPartyBase(ActivityPartyId + parties)،dbo.UoMBase(UoMId,Name)؛ dbo.OpportunityBase.OriginatingLeadId وCustomerIdType=SELECT0؛ جزئیات permission-request.md.','نیمه‌تمام: پذیرش normalباقی،HTTP SSE ومرورگر به علت429 متوقف؛ تشخیص نرخ/سهمیه دقیق نامعلوم؛ هیچ درخواست یاretry تازه نده.','قدم اول بعدی فقط‌خواندنی: HANDOFF،acceptance-budget.json،gate-matrix.json وmanifestbuild/runtime را احراز؛ رفع بیرونی provider لازم، سپس فقط رد/اجرانشده+رگرسیون مرتبط؛ سقف۳دور رعایت شود.','شواهد: '+str(E)+' (gate-matrix،permission-probe،progress،delivery-stage-b)؛۷علت درowner_manual_causes_classified؛18001/launcher/RAG/GRANT/CRM-write/push ممنوع.']
assert len(lines)==15;Path(r'C:\Lunatech\review_out\HANDOFF.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps(dict(reports_updated=True,handoff_lines=15,head=head,mission_used=used,remaining=remaining,normal_pass='1/25 planned;1/2 attempted',SSE_pass='0/25',loaded_source_matches=True,policy_security_negative_positive='PASS; no SQL/model')))
