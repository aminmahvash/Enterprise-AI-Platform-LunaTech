"""Render sanitized observed evidence only; no app import, SQL or provider."""
import json,hashlib,subprocess
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=OUT/'worktree'
names=['live-smoke.json','live-writer-diagnostic.json','live-smoke-writer-fixed.json','live-matrix.json','live-matrix-final.json','live-matrix-resumed.json','live-matrix-candidate.json','live-matrix-grammar.json','live-matrix-global-catalog.json','live-matrix-gemini.json','live-matrix-gemini-reference.json','live-matrix-core.json']
runs=[(n,json.loads((OUT/n).read_text(encoding='utf-8'))) for n in names]
core=runs[-1][1];assert core['result']=='STOPPED' and len(core['cases'])==65
gate=json.loads((OUT/'final-composed-gate/evidence.json').read_text(encoding='utf-8'))
assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in gate['source_hashes'].items())
firsts={}
for name,r in runs:firsts.setdefault(r['runtime']['runtime_id'],r['runtime'])
assert all(r['native_sql_attempts']==16 for r in firsts.values())
categories={k:0 for k in core['categories_delta']}
for _,r in runs:
 for k,v in r['categories_delta'].items():categories[k]+=v
lineage=json.loads((OUT/'source-lineage.json').read_text(encoding='utf-8'))
for k,v in lineage['categories'].items():categories[k]+=v
categories['preflight']+=sum(r['native_sql_attempts'] for r in firsts.values())
sql_total=sum(categories.values());end=core['sql_end'];opening=end-sql_total
providers=sum(r.get('provider_transports',sum(c.get('model_transports') or 0 for c in r['cases'])) for _,r in runs)
current=[(n,r) for n,r in runs if r['runtime']['build_id']==core['runtime']['build_id']]
chat_current=sum(r['http'] for _,r in current);provider_current=sum(r['provider_transports'] for _,r in current)
current_categories={k:sum(r['categories_delta'][k] for _,r in current) for k in categories};current_categories['preflight']+=16
summary=dict(utc=datetime.now(timezone.utc).isoformat(),result='PARTIAL_NO_MAIN_DEPLOY',build_id=core['runtime']['build_id'],pid=core['runtime']['pid'],
 offline_files=len(gate['results']),offline_methods=sum(r['guard']['tests'] for r in gate['results']),offline_source_match=True,
 all_stage2=dict(chat_http=sum(r['http'] for _,r in runs),generation_transports=providers,native_sql=sql_total,categories=categories,opening_ledger_derived=opening,closing_ledger=end,failed_native_subset=sum(r['failed_native_subset'] for _,r in runs)+lineage['failed_delta']),
 current_build=dict(chat_http=chat_current,generation_transports=provider_current,native_sql=sum(current_categories.values()),categories=current_categories),
 core=dict(http=65,pass_turns=sum(c['result']=='PASS' for c in core['cases']),raw_failed_turns=sum(c['result']=='FAIL' for c in core['cases']),
  normal=sum(c['layer']=='HTTP_Normal' for c in core['cases']),sse=sum(c['layer']=='HTTP_SSE' for c in core['cases']),native_sql=core['sql_end']-core['sql_start'],categories=core['categories_delta'],generation_transports=core['provider_transports']),
 limits=dict(sql_timeout_seconds=15,runtime_generation_guard=130,runtime_native_guard=240,driver_generation_delta_per_batch=125,driver_shared_ledger_native_delta_per_batch=220,driver_chat_per_batch=96,continuous_owner_quota=None),
 counting_notes=['Generation transport attempts exclude local model-discovery metadata HTTP.','Chat HTTP excludes control/status/bootstrap/profile-list requests.','Failed native attempts are a subset, not added to totals.','Opening ledger is reconstructed from captured batch deltas, eight recorded startups and the metadata run.','No real IDs, names, text, SQL values or credentials retained.'],
 source_blockers=['Incident raw-view UTC provenance unverified; DateTimeBehavior absent is not alone the blocker.','Lead approved columns lack owner/display fields; stored metadata OwnerIdName is logical, not a physical Base column.'],
 provider_blockers=['Groq429 Retry-After287s, no retry; exact quota dimension unverified.','Two Gemini timeouts observed; latest-ticket new-build live acceptance blocked.','No local ready choice in the runtime; no model downloaded or new daemon installed.'],
 deployment=dict(main_updated=False,browser='NOT_RUN_owner_pending',main_listener='absent_in_last_observation_cause_unknown',isolated_only=True))
(OUT/'final-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
lines=['# ماتریس واقعی سؤال‌ها — مرحله دوم ایزوله','',f"Build: `{summary['build_id']}`؛ product `ecec1a5` و fixture `799b4a1`. نتیجه کل: **تکمیل جزئی؛ بدون انتقال۱۸۰۰۱**.",'','هر ردیف شاهد واقعی همان اجرای درج‌شده است؛ تکرارهای قبلی حذف یا به PASS تبدیل نشده‌اند. خطای provider، پذیرش قابلیت را BLOCKED می‌کند؛ raw_result واقعی نیز نمایش داده شده است. سؤال‌های مشتری به placeholder تبدیل شده‌اند.','', '| شاهد | سؤال/قالب | variant | مسیر | provider/model انتخاب‌شده | status/code | raw result | مرجع | trace |','|---|---|---|---|---|---|---|---|---|']
for name,r in current:
 model=r.get('selected_model') or dict(provider=r['runtime']['provider'],model=r['runtime']['model'])
 for c in r['cases']:
  question=c['question_template'].replace('|','/').replace('\n',' ')
  result=c['result'];code=c.get('code') or c.get('reason') or ''
  ref='تطبیق مستقل' if c.get('reference_match') else 'SQL ندارد' if c.get('sql')==0 else 'تطبیق نشد/پایان نیافت'
  lines.append(f"| {name} | {question} | {c.get('variant') or '—'} | {c['layer']} | {model['provider']}/{model['model']} | {c['status']} {code} | {result} | {ref} | `{c['trace_id']}` |")
lines+=['','## موارد مسدود و اجرا نشده','','- سه صورت زمانی normal واقعاً به date_configuration_unverified و صفرSQL رسیدند؛ شمارش زمانی پذیرفته نشده است. SSE زمانی در batch نهایی اجرا نشد.','- آخرین سرنخ/مالک: یک تلاش واقعی Gemini timeout شد؛ ستون/مسیر مالک در سقف فعلی هم نیست. سایر صورت‌بندی‌های live مسدود و تفسیر واقعی آن‌ها NOT RUN است؛ fixture جای آن نیست.','- شمارش‌های فروش SSE و آخرین تیکت SSE پس از timeout نهایی NOT RUN؛ آخرین تیکت normal همین build BLOCKED(provider timeout)، نه صفر داده.','- پاسخ‌های تحلیلی: اثبات ID/خواندن تازه/حضور یا نبود یادداشت و HMAC ورودی به transport؛ تأیید کیفیت کامل متن کسب‌وکار همچنان مالک.','- متن واقعی یادداشت در زنجیره مشتری در هر دو مسیر بازیابی و با پنج فیلد مجاز مرجع تطبیق داشت. نوشتن تحلیل LLM روی همین نمونه دارای یادداشت، جداگانه اجرا نشده است.','- مرورگر مالک NOT RUN؛ API/SSE/build جای آن نیستند.','','## تصحیح مرجع ترتیب','','در ورودیِ فاقد ترتیب صریح، کاتالوگ فروش default_sort تعریف نکرده و دو ابزار موجود، ID DESC یا CreatedOn DESC/ID DESC دارند. مرجع قبلی فقط ترتیب زمانی را فرض کرده بود. SQL محصول عوض نشد. مرجع تازه فقط ترتیب موجود و مجاز را از شکل پالایش‌شده تأیید و از دو ثابت بسته انتخاب می‌کند؛ فیلتر/پارامترها/SELECT مرجع مستقل‌اند. آزمون latest همچنان ID-only را رد می‌کند؛ چهار تست oracle پاس شدند. ورودی‌های اصلی حفظ و شکست قدیمی هم در جدول باقی است.','','## مصرف','',f"کل آزمایش‌های این مرحله: native={sql_total}، generation transports={providers}، chat HTTP={summary['all_stage2']['chat_http']}؛ failed native زیرمجموعه={summary['all_stage2']['failed_native_subset']}.",f"همین build: native={summary['current_build']['native_sql']}، generation={provider_current}، chat HTTP={chat_current}.",f"batch core: {summary['core']['pass_turns']} PASS از65turn، یک timeout؛ native159 (preflight16، lookup14، product66، reference63)، generation77.",'','موجودی ledger مشاهده‌شده693؛ شروع بازسازی‌شده82. شمارش cumulative برای مشاهده مصرف است و سهمیه مالک نیست. discover/status HTTP بیرون از generation/chat تعریف شده‌اند و جمع همه HTTPهای شبکه ادعا نمی‌شود.']
(OUT/'live-results.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
doc=ROOT/'docs/DIALOGUE_TIME_STAGE2_20261103.md';body=doc.read_text(encoding='utf-8')
body=body.replace('وضعیت: پذیرش در حال اجرا؛ انتقال به سرویس مالک مجاز اعلام نشده است.','وضعیت نهایی: **تکمیل جزئی؛ انتقال به سرویس مالک انجام نشد**.')
body+='\n\n## جمع‌بندی نهایی مشاهده‌شده\n\n'
body+='- گیت نهایی146روش/15فایل و23تستUI/build پاس؛ source برنامه و فایل تست متناظر هر شاهد با نسخه فعلی برابر است.\n'
body+='- core همین build:64turnPASS ویکGEMINI_TIMEOUT؛ normal30PASS ویکtimeout، SSE34PASS. تاریخ/مالکLead و باقی countهایSSE پذیرفته نشده‌اند.\n'
body+='- Gemini3.5Flash-Lite از پروفایل consented موجود به‌ازای turn انتخاب شد؛ primary/profile/owner.bin/ledger دستی تغییر نکرد. Groq429 با Retry-After287s ودوtimeoutGemini در فایل‌های شاهد محفوظ‌اند؛ کلید خراب نتیجه‌گیری نشد. local آماده در انتخاب‌های runtime نبود؛ مدل/daemon جدید نصب یا دانلود نشد.\n'
body+='- یادداشت متنی واقعیِ ردیف دومِ مشتری در normal/SSE با ID/time/tie وپنج فیلد مجاز مرجع تطبیق داشت؛ DocumentBody خوانده نشد. تحلیل‌های رکورد جاری12مورد باID/HMAC/notes_state پاس شدند؛ کیفیت کامل متن وbrowser هنوز مالک.\n'
body+=f"- کل این مرحله: native{sql_total}، generation transports{providers}، chatHTTP{summary['all_stage2']['chat_http']}؛ failed native0. تفکیک دسته‌ها: `{json.dumps(categories)}`. همینbuild native{summary['current_build']['native_sql']} /model{provider_current}/chat{chat_current}.\n"
body+='- metadata موجود Lead: OwnerId فیزیکی است؛ OwnerIdName با TableColumnName=null، نام نمایشی منطقی است. owner_leads به owner اشاره دارد؛ owning_user/team روابط logical هستند. این metadata دسترسی ستون/رابطه اجرایی ایجاد نمی‌کند و JOINحدسی بهSystemUser انجام نشد.\n'
body+='- source/date وLead-owner BLOCKED؛ آخرین تیکت normal بهproviderTimeout متوقف وSSEآنNOT RUN. countهایفروش normal باSQL مستقل پاس، SSEآن‌هابعدازtimeoutNOT RUN. منبع/معنایزمانUTC فقط با شاهدRawView تکمیل می‌شود؛ guard باقی است.\n'
body+='- پورت18001 listenerنداشت و ایجنت آن را شروع/متوقف/restartنکرد. نمونه18004/PID15068/build095b2f233dede962 درآخرینstatusready بود؛ loaded-code وhashمنبع مثبت است. «آماده تست نهایی» یا «پذیرش کامل» اعلام نمی‌شود.\n'
body+='- ماتریس سؤال×صورت‌بندی×normal/SSE، traceها، مرجع‌ها و rawنتیجه در `C:\\Lunatech\\review_out\\dynamics-dialogue-stage2-20261103\\live-results.md`؛ خلاصه ماشینی `final-summary.json`؛ checkpoint `progress.md`.\n'
body+='\n| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |\n|---|---|---|---|\n| اصلاحات وگیت146، داده واقعی/count/Context/note/writer درنمونه جدا | UTC، مالکLead، latest/countهایSSE، مرورگر و انتقال | شاهدRawView/سقفستون و ناپایداریprovider | نخست شاهدفنیUTC، سپس scopeمالکLead؛ ادامه تست‌های مسدود درپنجرهproviderپایدار وپسازگیتکامل، تعویضهماهنگ |\n'
doc.write_text(body,encoding='utf-8')
print(json.dumps(summary,ensure_ascii=True))
