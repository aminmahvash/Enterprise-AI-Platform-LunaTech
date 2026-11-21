"""Compose sanitized receipts only; no app import, SQL or network."""
import json,hashlib,subprocess
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=OUT/'worktree'
names=['live-remaining-20261104.json','live-sourceguards-20261104.json','live-notewriter-20261104.json','live-notewriter-status-seed-20261104.json','live-notewriter-fixed-20261104.json','live-regression-fixed-20261104.json','live-context-fixed-20261104.json','live-sourceguards-fixed-20261104.json']
runs=[(name,json.loads((OUT/name).read_text(encoding='utf-8'))) for name in names]
previous=json.loads((OUT/'final-summary.json').read_text(encoding='utf-8'))
metadata=json.loads((OUT/'blocker-metadata-20261104.json').read_text(encoding='utf-8'))
gate=json.loads((OUT/'explicit-current-final-gate/evidence.json').read_text(encoding='utf-8'))
assert gate['source_unchanged'] and len(gate['results'])==15
assert all(r['exit']==0 and not r['guard']['denied'] and r['guard']['failures']==r['guard']['errors']==0 for r in gate['results'])
assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in gate['source_hashes'].items())
attest=json.loads(sorted(OUT.glob('attestation-*.json'))[-1].read_text(encoding='utf-8'))
assert attest['isolated']['ready'] and attest['isolated']['loaded_code_verified'] and attest['isolated']['disk_sources_match_startup']
build=runs[4][1]['runtime']['build_id'];assert build==attest['isolated']['build_id']
current=[(n,r) for n,r in runs if r['runtime']['build_id']==build]
assert [r.get('result') for _,r in current]==[
 'POSITIVE_NOTE_WRITER_NORMAL_AND_SSE_DETAIL_MATCHED',
 'CURRENT_BUILD_REGRESSION_NORMAL_AND_SSE_MATCHED',
 'CURRENT_BUILD_CUSTOMER_CONTEXT_NORMAL_AND_SSE_MATCHED',
 'SOURCE_BLOCKERS_REPRODUCED_ZERO_DATA_SQL_NOT_FUNCTIONAL_PASS']
categories={k:sum(r['categories_delta'][k] for _,r in runs)+metadata['categories_delta'][k] for k in metadata['categories_delta']}
# Exactly one new official startup, captured independently before any chat.
assert runs[4][1]['runtime']['native_sql_attempts']==16
categories['preflight']+=16
native=sum(categories.values());end=runs[-1][1]['sql_end']
assert end-previous['all_stage2']['closing_ledger']==native
assert end==attest['ledger']['automatic']
current_categories={k:sum(r['categories_delta'][k] for _,r in current) for k in categories};current_categories['preflight']+=16
head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
def totals(items):
 return dict(chat_http=sum(r['http'] for _,r in items),generation_transports=sum(r['provider_transports'] for _,r in items),
  results={v:sum(c['result']==v for _,r in items for c in r['cases']) for v in ('PASS','FAIL','BLOCKED')},
  failed_native_subset=sum(r['failed_native_subset'] for _,r in items),http_retry=sum(r['retry'] for _,r in items))
today=totals(runs);today.update(native_sql=native,categories=categories,opening_ledger=previous['all_stage2']['closing_ledger'],closing_ledger=end)
latest=totals(current);latest.update(native_sql=sum(current_categories.values()),categories=current_categories)
summary=dict(utc=datetime.now(timezone.utc).isoformat(),result='PARTIAL_SOURCE_BLOCKERS_NO_MAIN_DEPLOY',head=head,
 product_commit='2a11234fced85fd742c4f4142176c9cf3d86e63c',build_id=build,pid=attest['isolated']['pid'],
 loaded_code_verified=attest['isolated']['loaded_code_verified'],source_matches_manifest=True,
 source_scope_unchanged=attest['scope_unchanged'],scope_hash=attest['scope_hash'],authorization='continuous_enabled_revocable',
 primary_provider_model='custom / openai/gpt-oss-120b (unchanged)',effective_acceptance_provider_model='gemini / gemini-3.5-flash-lite (existing selected per-turn profile)',
 offline=dict(files=15,methods=sum(r['guard']['tests'] for r in gate['results']),pass_all=True,source_hash_match=True,network_sql_provider_real_denied=True,python='3.12.7',evidence='explicit-current-final-gate/evidence.json'),
 today=today,current_build=latest,all_stage2=dict(native_sql=previous['all_stage2']['native_sql']+native,
 generation_transports=previous['all_stage2']['generation_transports']+today['generation_transports'],chat_http=previous['all_stage2']['chat_http']+today['chat_http'],
 categories={k:previous['all_stage2']['categories'][k]+categories[k] for k in categories},opening_ledger_derived=previous['all_stage2']['opening_ledger_derived'],closing_ledger=end),
 source_blockers=['Incident view definition unavailable and IncidentBase SELECT=0; raw CreatedOn UTC lineage unverified.','LeadBase.OwnerId and OwnerIdType effective column SELECT=0; no guessed owner/user/team relation.'],
 remaining=['Full date retrieval and latest-lead-owner acceptance BLOCKED.','Owner browser NOT RUN.','Direct ticket-number detail wording failed on build095b; not fixed or freshly accepted on build944dd.','Main switch not performed; old 18001 listener absent.'],
 evidence=[dict(path=n,sha256=hashlib.sha256((OUT/n).read_bytes()).hexdigest()) for n,_ in runs],
 counters_definition='SQL=native attempts including mandatory preflight, lookup, metadata, product and independent reference. Failed attempts are a subset. Provider=generation transport attempts, not all network HTTP or billing; chat excludes control/bootstrap/status/profile-list. No owner cumulative quota.',
 attestation=str(sorted(OUT.glob('attestation-*.json'))[-1].name))
dest=OUT/'resume-summary-20261104.json';assert not dest.exists(),'PRESERVE_EXISTING_EVIDENCE'
dest.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
lines=['# ادامه مرحله دوم — ۲۰۲۶-۱۱-۰۴','',f"نتیجه: **تکمیل جزئی؛ بدون انتقال به۱۸۰۰۱**. محصول `{head[:7]}`، build `{build}`، PID `{summary['pid']}`. کد بارگذاری‌شده/manifest و گیت148 تست تطبیق مثبت دارند.",'',
'## رفع نقص مشاهده‌شده','',
'در خواندن وضعیت یک تیکت با شماره، SQL رکورد درست را می‌خواند ولی current مشترک ساخته نمی‌شد؛ پیشنهاد پاسخ بعدی دو فراخوانی مدل و صفر SQL داشت و به پاسخ عمومی رفت. تست قرمز این وضعیت را بازتولید کرد. اصلاح فقط snapshot/مرجع نتیجه و نشانگر خصوصی انتخاب یکتا را متصل می‌کند؛ شماره تکراری یا خطا current ایجاد نمی‌کند. مدل ID یا دسترسی نمی‌سازد. نویسنده پس از اصلاح، همان رکورد و آخرین یادداشت را تازه خواند؛ normal و SSE دقیق‌تر، HMAC و مرجع مستقل پاس شدند.','',
'## ماتریس جاری؛ هر نتیجه با نسخه و trace خودش','',
'| فایل شاهد | سؤال/قالب پالایش‌شده | variant | مسیر | status/reason | نتیجه | مرجع مستقل/گارد | trace |',
'|---|---|---|---|---|---|---|---|']
for name,r in current:
 for c in r['cases']:
  q=c['question_template'].replace('|','/').replace('\n',' ')
  evidence='تطبیق مستقل' if c.get('reference_match') else 'گارد، صفر SQL؛ قابلیت BLOCKED' if c.get('guard_verified') else 'تطبیق نشد'
  lines.append(f"| {name} | {q} | {c.get('variant') or '—'} | {c['layer']} | {c['status']} / {c.get('reason') or c.get('code') or ''} | {c['result']} | {evidence} | `{c['trace_id']}` |")
lines+=['','## مرز نتیجه','',
'- شمارش‌های Opportunity/Lead/Incident، آخرین تیکت، فهرست باز، اولی و پیشنهاد پاسخ، normal/SSE با مرجع مستقل بررسی شدند؛ عدد تاریخی ثابت استفاده نشد.',
'- زنجیره مشتری، تکمیل نقش، شمارش، فیلتر باز، ترتیب اولویت، ردیف دوم و آخرین یادداشت متنی واقعی در هر دو مسیر بررسی شد؛ ID و زمان در RAM تطبیق داده شدند، DocumentBody خوانده نشد.',
'- تیکت مشخص دارای یادداشت: پیشنهاد پاسخ normal و دقیق‌تر HTTP SSE با ID/notes_state/HMAC و provider/model پاسخ تأیید شدند؛ کیفیت کامل متن کسب‌وکار و مرورگر همچنان نیازمند مشاهده مالک‌اند.',
'- تاریخ و آخرین سرنخ/مالک در هر دو مسیر و سه صورت، قابلیت BLOCKED هستند؛ گارد صفرSQL تأیید شده و PASS دریافت داده نیست.',
'- reader تعریفIncident را نمی‌بیند، IncidentBase SELECT=0 و LeadBase.OwnerId/OwnerIdType column SELECT=0 است. metadata قابل مشاهده به‌معنی مجوز خواندن یا UTC نیست. هیچ دسترسی یا دیتابیس تغییر نکرد.',
'- شکست قدیمی «تیکت شماره {ticket_number} را توضیح بده» در این ادامه رفع‌شده اعلام نمی‌شود؛ ابزار وضعیت با شماره مسیر جداست. شواهد قبل از اصلاح حذف یا به PASS تبدیل نشده‌اند.',
'- پروفایل انتخابی Gemini موجود است؛ primary Groq، تنظیمات، کلیدها و scope تغییر نکردند. خطاهای429/timeout قبلی سابقه‌اند؛ نتیجه این نوبت در جدول است، نه اثبات رفع علت محدودیت provider.',
'- مرورگر مالک NOT RUN، پورت۱۸۰۰۱ تغییر/شروع/restart نشد. گیت148 تست و23 تستUI/build سابقِ بدون تغییر، browser PASS نیست. RAG تغییر یا فعال نشده؛ ACL و sync حذف عمومی RAG از این آزمون اثبات نمی‌شود.','',
'## مصرف مشاهده‌شده','',
f"این ادامه: SQL native={native}؛ دسته‌ها `{json.dumps(categories)}`؛ generation transports={today['generation_transports']}؛ chat HTTP={today['chat_http']}؛ HTTP retry={today['http_retry']}؛ failed native زیرمجموعه={today['failed_native_subset']}. ledger {today['opening_ledger']}→{end}.",
f"همین build: chat={latest['chat_http']}، provider transports={latest['generation_transports']}، native={latest['native_sql']}؛ نتایج `{json.dumps(latest['results'])}`.",
'شمارهautomatic در ledgerِ مجوز مستمر، شمار مصرف است؛ سهمیه تجمیعی یا سهم محفوظ جدید ایجاد نشده. سقف‌های batch آزمایش از مصرف عادی مالک جدا هستند. شمار provider، شمار هزینه‌گذاری یا کل HTTP شبکه نیست.','',
'## قدم بعدی','',
'شاهد فنی معتبر مسیر CreatedOn نمایIncident برای UTC و مسیر مالک قابل‌خواندن با reader و scope مصوب لازم است؛ دسترسی خودسرانه گسترش داده نمی‌شود. پس از رفع این موانع، پذیرش همان موارد، بررسی محدودیت توضیح مستقیم با شماره و سپس نقطه تعویض هماهنگ/مرورگر مالک باقی است. مجوز تازه بی‌دلیل درخواست نمی‌شود.','',
'| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |','|---|---|---|---|',
'| اصلاح current، گیت148، SQL/مدل/normal/SSE واقعی و مرجع مستقل در ایزوله | تاریخ، مالکLead، محدودیت شماره مستقیم، مرورگر و انتقال | شاهد UTC و مجوز ستون مالک در reader؛ قرارداد توضیح مستقیم | تأمین شاهد/مسیر خواندنی معتبر، تکمیل پذیرش مسدود و سپس هماهنگی انتقال |','']
(OUT/'resume-final-20261104.md').write_text('\n'.join(lines),encoding='utf-8')
doc=ROOT/'docs/DIALOGUE_TIME_STAGE2_20261103.md'
body=doc.read_text(encoding='utf-8')
body=body.replace('## نسخه و مرز اجرا','آخرین ادامه در ۲۰۲۶-۱۱-۰۴ در انتهای سند و `resume-final-20261104.md` ثبت است؛ بخش‌های قبلی شاهد تاریخی همان buildها هستند.\n\n## نسخه و مرز اجرا',1)
body+='\n\n## ادامه مشاهده‌شده ۲۰۲۶-۱۱-۰۴\n\n'
body+=f"محصول `2a11234`، build `{build}`، PID `{summary['pid']}`، scope بدون تغییر. گیت تازه148روش/15فایل با منع SQL/provider/network واقعی پاس و hash منبع برابر است؛ صرفاً از گیت قدیمی استفاده نشد. استقرار فقط18004 است.\n\n"
body+='نقص جدید در status خواندن با شماره و انتقال current، با trace و تست قرمز بازتولید و در همان هماهنگ‌کننده/ذخیره نشست اصلاح شد. فقط نتیجه مجاز و یکتا current می‌سازد؛ duplicate، ID مدل، افزودن scope و SQL دلخواه مجاز نشدند. SQL و provider پیش‌فرض/مجوز تغییر نکردند.\n\n'
body+=f"نتیجه همین build: `{json.dumps(latest['results'])}` در{latest['chat_http']}chat؛ provider transports{latest['generation_transports']}، native{latest['native_sql']}. normal/SSE، مرجع مستقل، یادداشت واقعی، HMAC نویسنده و دقیق‌تر SSE بررسی شدند. هرSSE یکdone؛ browser مالکNOT RUN. جزئیات وtraceها در `C:\\Lunatech\\review_out\\dynamics-dialogue-stage2-20261103\\resume-final-20261104.md`.\n\n"
body+='Incident VIEWDEFINITION=0 وIncidentBase SELECT=0؛ LeadBase.OwnerId/OwnerIdType columnSELECT=0، از بررسی readonly واقعی. DateTimeBehavior در شاهد قابل دسترس احراز نشد؛ نبود آن به‌تنهایی دلیل انسداد نیست. تاریخ/مالکLead با صفر dataSQL BLOCKED ماندند؛ برای سبزکردن تست، guard یا مجوز تغییر نکرد. محدودیت توضیح مستقیم تیکت با شماره، جدا و حل‌نشده ثبت است.\n\n'
body+=f"مصرف این ادامه: native{native}، model-transports{today['generation_transports']}، chat{today['chat_http']}، HTTP retry{today['http_retry']}؛ failed native{today['failed_native_subset']} زیرمجموعه است. ledger{today['opening_ledger']}→{end}؛ دسته‌ها `{json.dumps(categories)}`. تاریخچه قبلی حفظ شد. پنل18001 همچنان بدون انتقال است؛ تکمیل کامل مرحله یا MVP اعلام نمی‌شود.\n"
doc.write_text(body,encoding='utf-8')
print(json.dumps(dict(result=summary['result'],today=today,current_build=latest,all_stage2=summary['all_stage2']),ensure_ascii=True))
