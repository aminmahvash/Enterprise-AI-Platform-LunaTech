# SQL_AGENT stabilization — 2026-10-27

Scope: four requested packages, offline verification only. No external API, DB,
Dynamics, source/grant/config change, service restart or push is authorized.

Initial branch: `feature/crm-user-panel`; HEAD
`d795fef91a7ee5e1446487cf4e262759b63ef3ee`, one commit after the supplied
`f58f08aa0b514f2a417ee7dc4daa72206459f35d`. Initial index empty. No AGENTS.md
found in checkout or ancestors. Existing tracked changes and all untracked file
hashes are recorded in `artifacts/sql-agent-stabilization-20261027/baseline-state.json`.
The existing `docs/AGENT_HANDOFF.md` is owner-owned and untracked; only our
appendix is written, and that file will not be staged wholesale. This tracked
companion makes the new evidence independently reviewable.

Baseline: 26 reviewed offline commands, 288 unittest methods, 552 subtests,
zero failures/errors/skips, all exits 0. The copied runner denies service
network, secrets/private artifacts, repository writes and unapproved child
processes; it retains the reviewed Windows asyncio control socketpair and
guarded import probe exceptions. Providers and SQL boundaries are synthetic.
The older VM-only GLOBAL_SQL_ANALYTICS harness remains unexecuted and unchanged.

Reproduction commands below use this prefix from the checkout root:

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py PHASE TEST_FILE...
```

Source reports: the supplied Excel workbook (Review), review.html and
coverage.html were available and read locally without modifying their bytes.
No CRM literal is copied into fixtures or this document. The reviewed
documentation records a prior bounded question/schema approval for Groq;
that grants no external calls during this mission.

## Package 1

Status: implemented and verified offline; commit recorded after creation in
the handoff appendix. Q374/Q375/Q376/Q372/Q405 have the existing `unsupported`
status with a controlled refusal, zero model and executor calls, equal normal
and SSE visible text, and the same text/status in server conversation history.
Direct agent callers use the same local gate. No new status or migration.

The gate recognizes command structure and secret disclosure, not isolated
nouns. Ungrounded model clarification cannot claim an operation; the wrapper
also rejects a fabricated completion without a grounded result table.
Existing record-state text in formatter output is retained.

Before: `package1-red-clean test_sql_agent_stabilization_intents.py` ran 6
methods, 36 subtests with 31 assertion failures and zero errors. Earlier test
authoring attempts had missing-module/helper errors; these are not bug
reproduction evidence. After: `package1-green` ran the new suite plus chat and
general CRM regression: 38 methods, 108 subtests, zero failures/errors/skips.
A final targeted run includes the added wrapper regression.

## Package 2

Status: verified offline. Package 1 commit: `52403aaaf316dfc03cb05f81c1b14e4465ba96a1`.
Bare names before the entity no longer disappear. Unknown roles clarify before
generation; explicit company/entity combinations fail closed on the existing
unsupported relationship. Existing enabled synthetic customer-count relations
still pass their original fixture tests; no production relationship changed.
Count spelling variants share a semantic decision; monetary «چقدر» is SUM,
subject to the existing currency gate. Root AST projections must contain COUNT
for a count-only request. The previously supported count-plus-latest contract
has an explicit bounded exception, checked by the existing batch shape rules.

`package2-red` ran 6 methods/33 subtests, 12 assertion failures, zero errors.
It reproduced a completed whole-source count after a prefix name, and missing
count/amount distinctions. Name/status/count loss in generation and repair,
Boolean/literal tricks, identical request/snapshot identity, and two concurrent
requests with different filters are covered. These latter pre-existing guards
were already passing and are retained, not described as new fixes.

The initial amount test expected an unapproved currency, but its inherited
fixture explicitly approves a single currency. That expectation was corrected
and the same approved snapshot passed explicitly to the agent; COUNT is still
asserted rejected for the SUM question. Neither production policy nor an
assertion was relaxed to accept COUNT. `package2-final-verified`: 6 methods,
33 subtests, zero failures/errors/skips. Related general/customer/limited
regressions: 46 methods/50 subtests passed in package2-final; only that fixture
mistake failed there. Final focused verification also includes the no-name
open-ticket fixture case.

## Package 3

Status: verified offline. Package 2 commit: `a2dd6a7b0535fcaae15545f2f269f57f29d3b649`.
Routing, intent, semantic parsing and timefilter use the same dependency-free
Persian normalization (ي/ى/ی, ك/ک, Persian/Arabic digits, spaces/ZWNJ and the
previously supported Persian hyphens). No ة conversion. Original question and
literal names remain unchanged, including Arabic letters/digits inside names.

Q357: the Arabic spelling previously selected a date count template while
timefilter missed yesterday. Both spellings now preserve list intent and the
effective range; a date list no longer inherits a singular latest-record cap.
The active production catalog still has unconfirmed storage timezone. Both
variants therefore clarify with **zero model/SQL calls**. Only a synthetic
UTC-approved fixture exercises actual bounded reads: CreatedOn, Tehran
calendar-day boundaries converted to naive UTC, inclusive start/exclusive end.
Today, yesterday and this month use the existing calendar contract; an
unresolved phrase such as previous week stops instead of using an unfiltered
query or a UI fallback. This does not activate a new production date basis.

The immutable semantic request now carries the exact resolved date bounds;
generation and repair receive that same object. Root WHERE Boolean implication
must prove both boundaries. OR, missing/swapped/weakened boundaries fail before
execution. The legacy parameter binder also proves the AST before replacing
literals. Direct agent requests with unresolved/unapproved dates stop before
the provider. Temporal words in quoted names, a company named «دیروز», and
explanatory questions are not treated as record-selection dates.

Before: `package3-red`, 7 methods/14 subtests, 14 assertion failures, zero errors.
After: `package3-final`, 55 methods/168 subtests across five suites, zero
failures/errors/skips, including fixed UTC instants around Tehran midnight,
prepared fixture boundary rows and simultaneous requests with different ranges.
An existing out-of-schema financial clarification regressed after the earlier
bare-name tightening; its unsupported metric is now stopped with the existing
out-of-schema message, never interpreted as a name or executed as COUNT.
No old test assertion was changed or skipped.

Owner decision needed before a production date read: whether yesterday means
the previous Tehran day of record creation; confirm each date column, UTC/local
storage, conversion, half-open boundaries and relevant calendar.

## Package 4

Status: **not reproduced**. No Q096 fix commit is claimed. The Review row 127,
HTML reports, original SSE wire files and the linked
`continuation-600/Q096-error-evidence.json` establish one SQL read, local model
generation, no repair, then `stream_failed`/ParseError after the agent response
source event. They do not provide the historical bounded SQL, result projection
and exact stack needed to identify a parser operation. The request shape is an
email lookup for a named contact; only a synthetic contact name was replayed.
Current normal and SSE both stop that ambiguous form with clarify, 0 model and
0 SQL calls. This is **not** evidence that the historical post-SQL failure is fixed.

Separate synthetic controls (`test_sql_agent_response_processing_contract.py`):
an explicit-name contact list with synthetic email projection finishes in both
wrappers and commits context; an injected formatting ParseError after one SQL
read returns pipeline_failed and leaves history empty; an injected producer
exception emits SSE error with no done, ordinary HTTP 502, no leaked exception
text, and releases the run registration/stream lease. `package4-final-controls`:
3 methods/4 subtests, zero failures/errors/skips. These are generic controls,
not a historical regression. Initial control fixtures used an unsupported
natural email projection phrase and did not reach SQL; those failures are not
claimed as a Q096 reproduction. The generic fixture was corrected to an
already supported list request rather than expanding production scope.

Required follow-up evidence: sanitized exact historical generated/bounded SQL,
projection/result types and the stack identifying the failing parse call.

## Package 1 final review follow-up

Additional before/after evidence: `package1-review-red`, 9 methods/40 subtests,
5 assertion failures, zero errors. Explanatory «رمز عبور را توضیح بده» and
count-only secret metadata requests must not become disclosure intents. Model
clarification is now a controlled local message (or one of the existing fixed
safe clarification texts), never arbitrary model text. Explicit completion
claims are unsupported; unknown wording is converted to a controlled clarify.
The new test distinguishes these two valid non-success statuses rather than
assuming every wording has to use clarify. Grounded formatter output carries
its provenance so a valid multi-result record-state report is retained.
Output failures do not invent zero model/read counts in history.

After: `package1-review-green`, 46 methods/150 subtests across four suites,
zero failures/errors/skips. This is a package 1 follow-up, not a Q096 fix.

## Backlog outside the four fixes

The generic control preparation observed an active column with a digit in its
name (`EMailAddress1`) being reduced to `emailaddress` by residual numeric-token
stripping, then rejected as filter_unsupported in a named-contact projection.
The synthetic evidence is retained in package4-controls. No SQL ran; this is a
projection-recognition limitation, not evidence of wrong CRM data. No source,
column, relationship or parser exception was granted to make this control pass.

## Final offline verification and Git

Implementation commits:

| Package | Local commit |
|---|---|
| 1 | `52403aaaf316dfc03cb05f81c1b14e4465ba96a1` |
| 1 clarification/explanation follow-up | `53cde4618c774f4db38dd8b65842fe34dcbdc3d5` |
| 2 | `a2dd6a7b0535fcaae15545f2f269f57f29d3b649` |
| 3 | `6f41c0238ce4e360b654589a969f1df5d888e745` |
| 4 | None: historical failure not reproduced; no speculative production change |

Final command, after all production changes:

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py final-verified
```

Result: **30 commands, 316 unittest methods, 656 subtests; all exits 0,
zero failure/error/skip/expectedFailure**. Baseline was 26 commands, 288
methods, 552 subtests, all green. New tests contribute 28 methods/104 subtests.
Manual scripts in the reviewed command list are separate and not added to
unittest totals. Counters delegate to the original unittest result methods;
they do not replace assertions or turn failures into successes.

The reviewed whitelist (26 original commands plus four new suites) is the safe
offline suite, not unrestricted test discovery. Live DB/Dynamics/provider tests,
application startup, panel checks and the VM-only GLOBAL_SQL_ANALYTICS harness
were not executed. The latter still has APPROVED_VM_RUNTIME=None at line 51;
no VM approval/configuration or dependency install was invented. The runner
reuses the existing local reviewed command manifest under the supplied backup
reports and existing runtime/dependencies; missing prerequisites must stop it.
The original report/manifest runner was never executed in its source directory
or overwritten; all new logs are under this mission's artifacts directory.

Current integrity check: 55 previously existing owner files recorded at start;
54 remain byte-identical, and the handoff's original byte prefix has its exact
starting SHA256. Its authorized appendix is the only alteration among those
55. Initial index empty; every implementation commit left it empty. No owner
file was staged, no hook bypass, user identity/configuration edit or push.
The final documentation/shared-control commit is recorded after creation in
the handoff; no history amend is needed.

### Changed files

| File | Purpose |
|---|---|
| backend/app/sql_agent/readonly_policy.py | Local command/disclosure gate and controlled model clarification |
| backend/app/sql_agent/semantic_request.py | Required names/count/amount, original literals, structural date bounds |
| backend/app/sql_agent/agent.py | Direct-call gate, generation/repair contract, AST checks and formatter provenance |
| backend/app/core/text_normalization.py | Shared detection-only normalization without routing dependencies |
| backend/app/services/question_router.py | Reuse normalization; preserve date-list shape and list cap |
| backend/app/services/timefilter.py | Shared normalization and fail closed on unresolved selection times |
| backend/app/services/chat_service.py | Entry/output policies, refusal history and date non-execution |
| backend/test_sql_agent_stabilization_intents.py | Five refusal targets, read/explanation controls, output guard/parity/history |
| backend/test_sql_agent_stabilization_constraints.py | Three named-count targets, AST loss checks, concurrency, approved fixtures |
| backend/test_sql_agent_stabilization_dates.py | Q357 spellings, UTC fixture boundaries, model/repair and concurrent ranges |
| backend/test_sql_agent_response_processing_contract.py | Generic synthetic controls and explicitly non-reproduced Q096 diagnostic |
| artifacts/sql-agent-stabilization-20261027/run_acceptance.py | Reviewed guarded replay; isolated evidence output and real test counts |
| docs/CRM_GENERAL_SQL_AGENT.md | Current supported/blocked behavior and evidence boundaries |
| docs/AGENT_HANDOFF.md | Append-only execution/hashes/next-step record; owner-owned untracked file retained |
| docs/SQL_AGENT_STABILIZATION_20261027.md | Separately committable mission evidence, coverage and limitations |

### Acceptance target coverage

Q374/Q375/Q376/Q372/Q405: unsupported, equal normal/SSE text and history status,
0 SQL model and executor calls. Q027/Q362/Q363: explicit company scope is
unsupported in current configuration, ambiguous synthetic prefix/suffix names
clarify before generation; 0 model/executor calls. Q357: both spellings stop
before generation/execution under unconfirmed storage and preserve a list and
both boundaries in the approved offline fixture. Q096: **not reproduced**;
generic controls are not counted as a Q096 regression or fix.

Next: review packages 1–3 offline; obtain historical sanitized SQL/projection/
stack for Q096; separately decide/approve company relationships and date storage
before any future activation. Real-data or pilot readiness remains unverified.

## یافته‌های بازبینی مستقل و اصلاح — ۲۰۲۶-۱۰-۲۷

این بخش نتیجهٔ مأموریت اجرایی پنج یافته A تا E است و سوابق بالا را جایگزین نمی‌کند. شروع: branch `feature/crm-user-panel`، HEAD=`79b8e4289f4b11edc8f540c0172903920fb923c2`، index خالی. سه فایل tracked قبلی و تمام فایل‌های untracked قبلی متعلق به این مأموریت نبودند. handoff فقط با مجوز صریح، append شد و stage نشد.

| یافته | گزارش‌شده | تأییدشده در تست ایزوله | تأییدشده در محیط واقعی |
|---|---|---|---|
| A | عبور «رمزهاشونو بده» | صرف اسم حساس + ساختار افشا پیش از مدل/executor؛ توضیح بی‌خطر، پاسخ محلی بدون برچسب ممنوع و بدون SQL؛ عادی/SSE/history سازگار | انجام نشد |
| B | حذف تاریخ نقل‌شده و template بی‌تاریخ | پنج نوع گیومه؛ فقط نقش صریح نام/عنوان از تشخیص تاریخ مستثنا؛ بازبینی مستقل prepared و اثبات AST/پارامتر بازه پیش از executor | انجام نشد |
| C | پذیرش GROUP BY برای شمارش کل | count_mode مشترک total/grouped؛ شمارش کل تک COUNT، بدون GROUP BY بیرونی و نتیجه یک ردیف/یک ستون؛ تفکیک با نشانه و بُعد صریح | انجام نشد |
| D | entity خالی از کنترل مبنای زمانی عبور می‌کند | بازه حتی با entity خالی حفظ می‌شود؛ منابع فیزیکی SQL اعتبارسنجی‌شده در کل batch و repair بررسی می‌شوند | انجام نشد |
| E | بازنویسی literal نام | offset از متن اصلی برای router/prepared/قرارداد؛ prefix مشترک generation/repair؛ lookup فقط با literal اصلی | انجام نشد |

### قرارداد fail-closed و حدود اصلاح

- افشا با اسم حساسِ صرف‌شده و ساختار درخواست ارزش/ارسال تشخیص داده می‌شود؛ پرسش توضیحی، metadata حساس یا حالت مبهم به پاسخ کنترل‌شدهٔ محلی می‌رود و SQL اجرا نمی‌کند. توضیح ساده برچسب secret_intent نمی‌گیرد. دروازه سرویس و API داخلی agent از یک policy استفاده می‌کنند؛ رد/توضیح محلی مدل آزاد هم نمی‌خواهد.
- «دیروز» در گیومه بدون نقش صریح نام همچنان تاریخ است. نقش‌های شرکت/مشتری/نام/عنوان با «»، ""، ''، ‹› و “” پوشش دارند. prepared مستقلاً سؤال اصلی و بازه را بررسی می‌کند و SQL نهایی منبع رکورد را با پارامترهای واقعی و شرط نیمه‌باز معتبر می‌سنجد. metadata/حل نام به فیلتر تاریخ ایجادِ رکورد تبدیل نمی‌شود.
- total و grouped در قرارداد معنایی جدا هستند. به تفکیک، بر اساس، برای هر، هرکدام، گروه‌بندی و per فقط با بُعد قابل اثبات، تفکیک را فعال می‌کنند؛ بُعد ناقص/نامعلوم متوقف می‌شود. GROUP BY در شمارش کل، چند projection یا COUNT جایگزین مبلغ پذیرفته نیست. نتیجه total دقیقاً یک ردیف/یک ستون int غیرمنفی است؛ نتیجه تفکیکی نیز باید با projection و ستون COUNT سازگار باشد. قرارداد صریح «تعداد و آخرین» حفظ شد. شکست شکل نتیجه execution_failed و بدون history موفق است؛ وقوع خواندن قبلی در query_executed حفظ می‌شود.
- وجود بازه در API داخلی مستقل از entity ثبت می‌شود. بعد از validator، هر SQL باید منبع فیزیکی فعال، CreatedOn موجود و مبنای UTC تأییدشدهٔ همان snapshot و هر دو مرز الزام‌آور داشته باشد. ساختار زمانی چندمنبعی/مشتق‌شده خارج از قرارداد محدود، رد می‌شود؛ کل batch پیش از اولین اجرا بررسی می‌شود. repair راه عبور جداگانه ندارد.
- normalization فقط برای تشخیص است. offsetها literal اصلی شامل ي/ك، اعداد، case لاتین، فاصله و نیم‌فاصله را بازیابی می‌کنند؛ fallback به مقدار نرمال‌شده حذف شده است. در مسیر محلی بدون data lookup، candidate مبهم clarify می‌شود. normalize داخلی طبقه‌بند legacy بازطراحی نشد؛ خروجی literal محلی، semantic، prefix و SQL generation/repair از اصل می‌آیند. resolver prepared دیگر variant املایی نمی‌سازد و فقط مقدار اصلی را bind می‌کند؛ برابری collation واقعی DB از این تست SQLite نتیجه گرفته نمی‌شود.
- catalog/allowlist/grant/روابط، provider و مدل تغییر نکردند. فیلتر شرکت production و قرارداد تاریخ production همچنان فعال نشده‌اند. fixture UTC و رابطهٔ مشتری فقط در تست‌های ساختگی وجود دارند. validator اصلی، read-only، timeout و cleanup تضعیف نشدند؛ state mutable مشترک تازه‌ای اضافه نشد.

### commitها و شواهد قرمز → سبز

| یافته | commit فقط تست قرمز | commit اصلاح | failure ثبت‌شده → نهایی |
|---|---|---|---|
| A | 49dc8ee | 12e91ff | ۳۹ → ۰ |
| B | f0cac38 | e833964 | ۲۵ → ۰ |
| C | 84273d4 | 366aaba | ۳۷ → ۰؛ یک مورد فرض fixture مالی بود، شاهد ایراد نیست |
| D | 78df213 | 9b921e5 | ۴ → ۰ |
| E | c50ab56 | 304b63f | ۱۸ → ۰ |

این اعداد failureهای unittest/subtest هستند، نه تعداد باگ یا تعداد method. لاگ‌های قرمز معتبر در `artifacts/sql-agent-findings-20261027/`: `a-red.log`، `b-red.log`، `c-red-confirmed.log`، `d-red.log` و `e-red-confirmed.log`. خطاهای helper پیش‌نویس پیش از commit تست حذف شدند و شاهد ایراد محسوب نشدند. assertionهای commit قرمز تغییر نکردند؛ تنها fixture مالی کنترل C پس از ثبت قرمز از approval مبلغ ساختگی به حالت صریحِ بدون approval تبدیل شد: SUM مصوب می‌تواند مدل بخواهد و انتظار صفر مدل برای آن fixture اولیه درست نبود.

سه fixture قدیمی بدون تغییر assertion هماهنگ شدند: نتیجهٔ grouped در `test_crm_general_contract.py` دو ستون واقعی projection را می‌دهد؛ تست binding در `test_sql_agent_mock_path.py` UTC را فقط در snapshot مصنوعی تأیید می‌کند؛ تست هویت latest در `test_crm_context_contract.py` رکورد ساختگی با literal دقیق سؤال دارد و به ساخت alias املایی متکی نیست. اجرای کامل اولیهٔ C و E هرکدام همان یک ناسازگاری fixture را نشان دادند؛ اجراهای نهایی پس از تصحیح fixture سبزند. تست حذف/skip/ضعیف نشد.

### فرمان‌ها و شمار واقعی

فرمان runner به آرگومان اجباری phase نیاز دارد؛ فرمان بدون phase در نسخه موجود معتبر نیست. فقط نام پنج suite به whitelist آن افزوده شد؛ سازوکار guard و manifest تغییر نکرد.

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py findings-baseline-20261027
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py findings-final-full
```

| اجرا | فرمان‌های whitelist | unittest | subtest | failure/error/skip |
|---|---:|---:|---:|---|
| خط پایه واقعی این مأموریت | ۳۰ | ۳۱۶ | ۶۵۶ | ۰/۰/۰ |
| پس از A | ۳۱ | ۳۲۱ | ۷۱۷ | ۰/۰/۰ |
| پس از B | ۳۲ | ۳۲۶ | ۷۶۵ | ۰/۰/۰ |
| پس از C، verified | ۳۳ | ۳۳۲ | ۸۰۳ | ۰/۰/۰ |
| پس از D | ۳۴ | ۳۳۷ | ۸۰۶ | ۰/۰/۰ |
| پس از آخرین اصلاح E و رگرسیون نهایی | ۳۵ | ۳۴۳ | ۸۳۰ | ۰/۰/۰ |

شمارها گزارش واقعی runner از invocationهای unittest/subtest در whitelist هستند؛ اسکریپت‌های دستی به آنها افزوده نشده‌اند. همه ۳۵ فرمان نهایی exit=0 و guard_ok دارند؛ expectedFailure صفر است. نتیجه و لاگ‌ها در `artifacts/sql-agent-stabilization-20261027/findings-final-full/` هستند. این artifacts جدید stage نشدند.

هر پنج فایل تازه، جداگانه و بدون runner/manifest بیرونی نیز پس از آخرین اصلاح کد اجرا شدند:

```powershell
backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_finding_a.py
backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_finding_b.py
backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_finding_c.py
backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_finding_d.py
backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_finding_e.py
```

به‌ترتیب ۵، ۵، ۶، ۵، ۶ method، همه OK و exit=0؛ این ۲۷ method با اجرای کامل هم‌پوشان‌اند و دوباره جمع نشدند. تست‌ها از fixtureهای tracked و مرز mock مدل/DB استفاده می‌کنند؛ لایهٔ router/service/agent/AST/formatter مورد ادعا واقعی است. audit قبل از import وابستگی‌های برنامه، سرویس شبکه، subprocess نامجاز، secrets و نوشتن مخزن را منع می‌کند؛ فقط socketpair کنترل داخلی Windows asyncio مجاز است. history آزمایشی حافظه‌ای و SQLite ساختگی مصرف شد. تست‌های هم‌زمانی، snapshot، read-only، timeout و cleanup موجود سبز ماندند.

### تحویل، backlog و موارد انجام‌نشده

حساب hash آغاز/پایان، ۲۶۷ فایل قبلی را بدون تغییر و prefix اولیهٔ ۱۲۳۴۴۲ بایتی handoff را محفوظ نشان داد؛ تنها append مجاز به handoff انجام شد. handoff همچنان untracked است و stage نمی‌شود؛ اطلاعات اصلی بازیابی، فرمان‌ها، commitها و تصمیم‌ها در همین دو مستند tracked نیز آمده‌اند. index ابتدا و پس از commitهای اصلاح خالی است. سوابق مورد گزارش «۵۴ فایل» مأموریت پیشین با snapshot این مأموریت یکی فرض نشدند.

- backlog موجود: خودبسنده‌کردن runner کلی؛ هنوز به `executed-backend-commands.json` بیرون مخزن وابسته است. پنج suite تازه این وابستگی را برای اجرای مستقیم ندارند. در این مأموریت runner بازطراحی نشد.
- Q096 بازتولیدنشده و باز است؛ کنترل‌های عمومی SSE سبز، رفع اختصاصی آن نیستند. نسخه/SQL پاک‌سازی‌شده/projection و نوع ستون‌ها/شکل ورودی پاسخ/stack/SSE/history تاریخی لازم‌اند.
- قرارداد تاریخ، رابطهٔ شرکت، دسترسی رکوردی Dynamics و مجوز payload مدل واقعی، شرط‌های جداگانهٔ اتصال واقعی‌اند. فعال‌سازی یا تأیید آنها انجام نشد.
- فایل سناریوهای پایلوت، startup پنل/مرورگر، restart سرویس، DB/Dynamics/Groq/API بیرونی و harness نامجاز GLOBAL_SQL_ANALYTICS اجرا نشدند. تنظیمات یا ابزار نصب نشد. push انجام نشد.

تصمیم تازه‌ای برای بستن A–E لازم نیست. این نتیجه آمادگی بازبینی اصلاحات در تست ایزوله را نشان می‌دهد؛ صحت دادهٔ زنده، اعمال مجوزهای واقعی یا آمادگی پایلوت از آن نتیجه گرفته نمی‌شود.

## ادامهٔ مأموریت SQL واقعی — checkpoint پنل و برچسب وضعیت
این بخش مربوط به اجرای بعدیِ مجاز واقعی است؛ عبارت «انجام نشد» در سوابق A–E، محدود به همان مأموریت قبلی است و حذف نشده است. این ادامه از 299532c روی feature/crm-user-panel بازیابی شد؛ index خالی و سه tracked مالک و untrackedهای قبلی محفوظ بودند. رگرسیون ذخیره‌شدهٔ pilot-live-final-verified واقعاً 354 unittest/869 subtest در 38 فرمان سبز بود؛ در شروع تکرار نشد. سرویس موجود loopback متعلق به helper همین مأموریت بود و grant آن منقضی شده بود؛ فقط همان سرویس توسعه برای کد/build جدید و grant زمان‌دار همان اپراتور دوباره بارگذاری شد، بدون restart عملیاتی یا تغییر تنظیمات ماندگار.

### اصلاح‌ها و شواهد قبل/بعد
- commit 6aa9aea: router مرجع نامشخص/آخرین تیکت، وضعیت history، برچسب StatusCode همان محیط و مرز transcript در general شخصی، همراه تست‌ها و عضویت suite در runner. فایل تازه test_sql_agent_missing_record_scope.py چهار method است: وضعیت بدون شناسه 4 failure رفتاری، qualifier آخرین 4 failure و history وضعیت 2 failure پیش از اصلاح‌های مربوط داشتند؛ اکنون سبز است. تست Account-only با assert وضعیت history تقویت شد.
- test_sql_agent_status_label_resolution.py اکنون شش method است. در نخستین اجرای سه method، دو failure برچسب و دو failure منع history مدل محلی، و دو KeyError برای metadata قرارداد تازه ثبت شد؛ KeyError شاهد مستقل باگ تاریخی نیست. آزمون پیشنهاد پاسخ محاوره‌ای جدا یک failure generation_failed→unsupported داشت؛ آزمون لغو هنگام metadata جدا یک failure done→cancelled داشت. اکنون هر شش method سبزند. آزمون زبان/فیلد/cache درخواست‌محلی و fallback متعارض/ناموجود نیز سبز است. مدل/SQL مرز مصنوعی‌اند؛ router/service/API/validator مسیر واقعی‌اند.
- آزمون قبلی CrmContextContract، به‌دلیل lookup واقعی جدید metadata، به‌جای یک read اکنون دو read و bind دقیق [entity, statuscode, language] را assert می‌کند؛ نه حذف assertion و نه نادیده‌گرفتن فراخوانی اضافه. fixture فاقد StringMap هنوز fallback و partial دارد.
- commit 6a75499: ModelPanel + modelSelection و check متناظر. helper انتخاب پروفایل فعال ابتدا با رفتار قبلیِ نوشتن مجدد آزموده شد: یک assertion failure؛ پس از پرهیز از persistence برای همان پروفایل، سبز. انتخاب Groq از دکمه جدید در پنل واقعاً مشاهده شد، بدون تغییر پروفایل ذخیره‌شده.

### راستی‌آزمایی پایانی
فرمان کامل پس از آخرین اصلاح cancellation:
`C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py pilot-panel-final-verified`
نتیجه: 39/39 فرمان exit=0 و guard_ok؛ 360 unittest و 875 subtest، صفر failure/error/skip. اجرای قبلی pilot-panel-final با 359/875 سبز بود، ولی پیش از افزودن کنترل لغو جدید؛ اجرای آخر جای آن را به‌عنوان آخرین رگرسیون گرفت. نتیجه‌ها و logهای غیرحساس در همان پوشه phase ثبت‌اند. runner کلی همچنان manifest بیرونی دارد؛ suite تازه مستقیم با unittest استاندارد اجرا شد:
`backend/.venv/Scripts/python.exe -I -S -B -m unittest discover -s backend -p test_sql_agent_status_label_resolution.py`
شش method OK؛ test_crm_context_contract.py نیز مستقیم 16 method OK شد. تست‌های هم‌زمانی، grant/snapshot، allowlist، timeout و cleanup موجود در مجموعه کامل سبزند.

frontend: `node scripts/model-selection-checks.mjs`، `node scripts/simulated-checks.mjs` و `node scripts/auth-contract-checks.mjs` پاس؛ شبیه‌سازی 26 check، شاهد login واقعی نیست. build موجود با `npm run build -- --outDir C:/LunatechBackup/sql-agent-live-20261027-114535/frontend-verified` پاس شد؛ خروجی قبلی frontend/dist پاک/بازنویسی نشد و خروجی build داخل پوشه خصوصی مأموریت سرو شد. نصب یا دانلود انجام نشد.

### محیط واقعی محدود و مرز پذیرش
حسابرسی دوباره metadata-only هویت/مجوز مؤثر فقط‌خواندنی و SELECT1 پاس، 387ms؛ هیچ SQL نوشتنی امتحان نشد. StringMap فعال همان اتصال نگاشت Incident/StatusCode فارسی را داشت؛ خواندن API جدید لازم نشد و catalog/allowlist تغییر نکرد. دو پاسخ normal/SSE با مرجع مستقل همان محیط و history تطبیق داشتند: صفر مدل، دو executor read، 343/329ms؛ مقایسه با نمایش همان رکورد در CRM با زبان معلوم هنوز pending است. عدد کد به‌تنهایی، زبان فارسی سؤال یا برچسب موجودیت دیگر، مرجع معنا نیست.

پنل موجود از loopback تا backend/SQL: آخرین تیکت، وضعیت برچسب‌دار، شمارش با Groq فعلی، نتیجه خالی با literal ساختگی و مرجع مستقل، روشن‌سازی بدون شناسه، توقف امروز/دیروز، و رد اسرار مشاهده شدند. پیام پایان و برگشت بین گفتگوها در همان اجرای پنل بررسی شد؛ در چهار session آزمایشی، آخرین متن و وضعیت server-history مطابق بود. frontend متنی از SSE استفاده می‌کند؛ normal جدا از API واقعی آزموده شد. refresh پنل و restart این helper history حافظه‌ای را حفظ نمی‌کنند؛ ورود واقعی/SSO و پایداری history تأیید نشده و از trusted principal تک‌اپراتور نتیجه‌گیری چندکاربره نمی‌شود. خطای واقعی پاسخ قدیمی و MISSION_EXPIRED مشاهده شدند؛ خطای تازه DB/شبکه در پنل نهایی عمداً با query سنگین یا تغییر اتصال ایجاد نشد. مدیریت خطا/timeout/SSE/cancellation در تست ایزوله سبز، جای این شاهد زنده را نمی‌گیرد.

CSV نهایی محلی با آخرین وضعیت هر id و بدون سؤال/SQL/ردیف CRM ثبت شد؛ 79 ردیف تلاش/بازطبقه‌بندی قبلی جدا در پوشه خصوصی حفظ شدند. 32 ردیف ضروری فایل سناریو: 9 pass، 2 fail، 15 blocked، 6 unverified؛ 12 فاز بعد out_of_scope و اجرا نشدند. همراه smokeهای جدا، CSV جمعاً 60 ردیف دارد: 25 pass، 2 fail، 15 blocked، 6 unverified، 12 out_of_scope. شکست اولیه generation در تفکیک و ابهام/آخرین پیش از اصلاح از archive حذف نشدند. 11 نمونه داده‌ای موفقِ آخرین تلاش‌های CSV: میانه 2390ms، بیشینه 17981ms؛ مرجع ظرفیت/بار عملیاتی نیست.

### محدودیت و قدم بعد
امروز/دیروز به‌دلیل نبود شاهد مبنای زمانی view غیرفعال؛ شرکت Opportunity غیرفعال؛ Account مستقیم Incident فقط دامنه اپراتور همین مأموریت. دو ردیف exact-ticket status/owner با انتظار مثبت هنوز fail و قابلیت‌های متوقف/فاقد مرجع پاس اعلام نشدند. Q096 بازتولیدنشده است. اعتبار زبان نمایش CRM و تطبیق همان رکورد، ورود واقعی و پذیرش همه requiredها بازند؛ آمادگی نهایی پایلوت اعلام نمی‌شود. اقدام بعد برای برچسب: شاهد نمایش همان رکورد در CRM با زبان معلوم؛ برای پذیرش کل: تعیین تکلیف ردیف‌های fail/blocked بدون گسترش خودکار دامنه.

سه وضعیت جدا: گزارش‌شده در گذشته؛ تأییدشده در تست ایزوله؛ تأییدشده در محیط واقعی محدود SQL/backend/پنل برای سناریوهای بالا. تأیید نهایی محیط Dynamics/ACL/همه سناریوها/تحویل پایلوت انجام نشد. داده واقعی یا خروجی تفصیلی خصوصی در این مستند کپی نشده است.

## پاسخ تکمیلی مالک: زبان رابط Dynamics و fallback رسمی
مبنای این ادامه f93bdc8 روی همان branch بود؛ index ابتدا خالی و سه tracked قبلی محفوظ ماندند. مالک فقط LCIDهای فارسی1065/انگلیسی1033 و قاعدهٔ اولویت UI کاربر سپس زبان پایه رسمی را تعیین کرد؛ فعال‌بودن هر دو زبان را قطعی نگفت.

بررسی واقعیِ محدود: دو SELECT مقید روی StringMap مجاز همان اتصال، وجود برچسب Incident/StatusCode در هر دو LCID را نشان دادند. برچسب‌ها در خروجی/fixture/docs کپی نشدند؛ provider فراخوانی نشد. این وجود، شاهد فعال‌بودن زبان یا زبان پایه نیست. انتخاب فعال SQL و تنظیمات محلی، دادهٔ UI/base/enabled languages ندارند؛ Principal آزمایشی نیز هویت Dynamics کاربر را اثبات نمی‌کند. هیچ API Dynamics یا دادهٔ تنظیمات خارج allowlist خوانده نشد؛ مجوز SELECT موجود به API تعمیم داده نشد.

بخش امن پیاده‌سازی‌شده: commit acf4c8c، فقط chat_service.py و test_sql_agent_status_label_resolution.py؛ نمایش رسمی موجود با زبان واقعی کاتالوگ مشخص و عدم احراز UI/base/enabled languages در متن normal/SSE/history آشکار است. label_language_resolution=unverified و base_language_fallback=false، مستقل از label_resolution پوشش کدها هستند. fallback زبان پایه یا انتخاب زبان کاربر فعال نشده است؛ زبان سؤال/مرورگر یا ترجمه مدل مرجع نیست.

تست هدفمند تازه یک method و دو subtest normal/SSE داشت: دو failure رفتاری قبل، صفر بعد؛ suite کامل status_label_resolution هفت method OK. فرمان مستقیم همان unittest discover است. رگرسیون پایانی فقط پس از تغییر اجرا شد:
`C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py pilot-label-language-boundary`
39/39 فرمان exit=0 و guard_ok؛ 361 unittest/877 subtest، صفر failure/error/skip. هیچ تست قبلی حذف/skip/ضعیف نشد. frontend تغییر نکرد و build/check قبلی آن به‌عنوان شاهد تازه معرفی نشد.

هشدار زبان نامعلوم در backend واقعی normal/SSE و history نیز پاس شد؛ هر درخواست وضعیت صفر مدل و دو executor read داشت. فقط helper توسعهٔ همین مأموریت که MISSION_EXPIRED می‌داد، با همان مقصد/هویت/پروفایل و grant زمان‌دار مجوز موجود دوباره بارگذاری شد؛ تنظیم ماندگار یا سرویس عملیاتی تغییر نکرد. شاهد خصوصی language-boundary-live-evidence.json فقط booleans/counters است. این اجرای زنده، تأیید انتخاب زبان یا fallback پایه و تطبیق نمایش CRM نیست. پنل پس از این تغییر دوباره آزموده نشد.

مانع لازم برای ادامه: خروجی محلی معتبرِ زبان رابط همان کاربر احرازشده، زبان پایه و زبان‌های فعال محیط؛ یا مجوز جدا برای خواندن صرفاً همین تنظیمات و هویت از API همان محیط، به‌همراه نشانی و محل امن تنظیم احراز هویت موجود، بدون ارسال secret. پرسش مشخص برای انتخاب این مسیر باز است. تا رسیدن شاهد، انتخاب خودکار زبان و fallback پایه **مسدود** باقی می‌مانند و نتیجهٔ تست هشدار، حل‌شدن این نیاز نیست. تاریخ و روابط غیرفعال و وضعیت Q096 تغییر نکردند.

## ادامهٔ محدود ۲۰۲۶-۱۰-۲۸
کد/test/عضویت suite در runner در3682019 ثبت شد. گزارش کامل این دور در SQL_AGENT_PILOT_ROUND_20261028.md است؛ از حداکثرسه ردیف منتخب، دو exact-ticket اکنون با مرجع مستقل empty-success پاس‌اند و در ردیف ایمیل شرکت فقط پاسخ عمومیِ بدون شاهد متوقف شد، نه اینکه قابلیت مثبت تازه تأیید شود. کنترل مثبت تیکت موجود و پیگیری آن نیز پاس شد. رگرسیون آخرین snapshot: pilot-required-close-20261028-release، 40فرمان، 373unittest/895subtest، صفرfailure/error/skip؛ guardها سبز. اجراهای هدفمند و رگرسیون‌های میانی دوباره در این شمار جمع نشدند.
ضروری‌های CSV:11pass/0fail/16blocked/5unverified از32؛12فازبعد اجرا نشدند. تاریخ view همچنان تأییدنشده و امروز/دیروزغیرفعال؛ یک درخواست دقیق SQL-only برای مسئول CRM/DBA در SQL_AGENT_DATE_EVIDENCE_REQUEST_20261028.md آماده شد. فارسی رسمی1065 برایهمینپایلوت با اعلام زبان پذیرفته شده است؛ فرض سیستم ثبت‌کننده شاهد نیست و زبان UI/base ادعا نمی‌شود. RAG، رابطه/منبع تازه، تنظیم/provider/grant و schema تغییر نکردند. این دور پذیرش کامل یا تحویل نهایی پایلوت نیست.
