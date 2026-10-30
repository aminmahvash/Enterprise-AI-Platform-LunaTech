# Phase 3 Status Tracking (حافظهٔ کار)

## Git Baseline & Branching
- **BASE_COMMIT اولیه:** `f1845dd` (p3l1)
- **HEAD واقعی مخزن:** `f49128c` (sth - Amin Mahvash Mohammadi, 2026-09-28 12:56:12)
- **شاخهٔ کاری فعال:** `phase3-closure` (انشعاب ایمن از `f49128c`)
- **تاریخچه گیت:** بدون هیچ‌گونه rebase/amend/reset؛ تمام تغییرات به صورت پچ‌های اتمیک ثبت می‌شوند.

## شبکهٔ تست رگرسیون آفلاین گلدن (Golden Offline)
- ایجاد فایل `backend/test_golden_offline.py` منطبق با تمام ۲۷ مورد `backend/golden_dataset.json` بدون نیاز به ارتباط دیتابیس یا سرور واقعی.
- فایل مرجع `golden_dataset.json` ۱۰۰٪ دست‌نخورده باقی ماند.
- نتیجه اجرای تست: **۲۷/۲۷ PASS (Exit code 0)**.

## وضعیت بسته‌های فاز ۳ (Phase 3 Packages)

### ۱. P3-S (امنیت / هویت / مجوز رکوردهای CRM) — وضعیت: BLOCKED-security
- **ممیزی:** در لایه وب FastAPI (`backend/app/api/chat.py`) هیچ مکانیسم احراز هویت (Auth) و اعتبارسنجی مالکیت سشن وجود ندارد. صرف ارائه یک UUID تصادفی برای `session_id` به کلاینت دسترسی کامل به داده‌ها، پیام‌ها و کانتکست سشن دیگر را می‌دهد (اثبات‌شده با تست W1 در `test_phase3_verify.py`).
- **مجوز رکوردهای CRM:** اجرای مستقیم SQL Agent روی پایگاه‌داده CRM مجوزهای سطحی مایکروسافت داینامیکس (Record-level Security / Business Units) را دور می‌زند.
- **نتیجه:** هرگونه ادعای رفع کامل P3-S با تغییرات پایتونی بدون پیاده‌سازی زیرساخت احراز هویت و RBAC داینامیکس رد می‌شود. مسدود با برچسب `BLOCKED-security`.

### ۲. P3-G و P3-A (سشن، کانتکست، اردینال و لید) — وضعیت: PASS
- **فیکسچر لید:** فیکسچر دوم لید شرکت آلفا (`GUID_LA2`) به فیکسچرهای ساختگی در `backend/test_phase3_verify.py` اضافه شد.
- **تکمیل تست پذیرش:** پیاده‌سازی آزمون‌های `A-lead-cross-company` برای هر دو حالت ask و stream در `backend/test_acceptance_ordinal.py`.
- **اسلات‌فیلینگ (E-fill):** پوشش کامل آزمون `E-fill` برای حالت stream در `backend/test_acceptance_ordinal.py`.
- **نتیجه اجرای `test_acceptance_ordinal.py`:** تمام سناریوهای A تا F در هر دو حالت ask و stream با **PASS ۱۰۰٪ و صفر NOT RUN** سپری شدند.

### ۳. P3-B و P3-C (هم‌ارزی ask و stream، چرخه حیات و لغو 9a72) — وضعیت: PASS-local / BLOCKED-env
- **لغو کلاینت (9a72):** در لایه اپلیکیشن و وب، قطع ارتباط کلاینت به موقع شناسایی شده، رویداد `done.cancelled` صادر گردیده و از فراخوانی مراحل بعدی RAG/Provider یا رونویسی کانتکست با خروجی‌های دیرهنگام جلوگیری می‌شود (اثبات در `test_step0_owner_bugs.py` و `test_phase3_stream.py` و `test_request_lifecycle.py`).
- **محدودیت محیطی:** سوکت‌های بلاک‌شده در سطح pyodbc/SQL Server حین اجرای کوئری از بیرون قابل Kill شدن نیستند (`BLOCKED-env`).

### ۴. P3-D (مرزهای SQL Agent و رفع رگرسیون روتر) — وضعیت: PASS
- **محدودیت LLM و فرمت‌بندی:** نتایج اجرای SQL هرگز به LLM تحویل داده نمی‌شوند و خروجی مستقیماً با فرمت‌کننده ایمن کدنویسی‌شده پایتون قالب‌بندی می‌شود (حداکثر ۲ تماس LLM برای تولید و بازبینی ساختار JSON).
- **رفع خطای رگرسیون در `question_router.py`:** علت شکست تست‌های قدیمی `test_sql_agent.py:253` و `test_routing_safety.py:30` این بود که عبارت «وضعیت پروژه چیست؟» به دلیل گارد ناقص `q.startswith(("وضعیت ", "اطلاعات "))` به اشتباه به `CLARIFY` هدایت می‌شد. با اصلاح این شرط به `q.startswith(...) and any(t in q for t in ("چطور", "چطوره"))` طبق کامنت صریح کد، عبارت «وضعیت پروژه چیست؟» به مسیر درست `SQL_AGENT` هدایت شد.
- **نتایج تست:**
  - `backend/test_sql_agent.py`: **ALL PASS (Exit code 0)**.
  - `backend/test_routing_safety.py`: **ALL PASS (Exit code 0)**.
  - `backend/test_router_fixes.py`: **ALL PASS (Exit code 0)**.
  - `backend/test_coverage_guard.py`: **ALL PASS (Exit code 0)**.

### ۵. P3-H و P3-E (ماسکینگ و عدم نشت اطلاعات) — وضعیت: PASS-local / BLOCKED-decision
- **ماسکینگ بازگشتی:** ماسک کلمات عبور، نام‌های کاربری و مقادیر حساس در لایه استریم و خروجی‌ها در تمام سطوح اعمال می‌شود (`test_phase3_verify.py:V9,W4` و `test_request_lifecycle.py:T6`).
- **طبقه بندی آزاد:** تعریف لیست کامل کلمات حساس متن آزاد نیازمند مصوبه کسب‌وکار است (`BLOCKED-decision`).

### ۶. P3-F (قراردادهای باز) — وضعیت: BLOCKED-decision
- قراردادهای Seen، C (ابطال اسنپ‌شات در لغو دیرهنگام) و سطح تساهل leniency نیازمند مستندسازی رسمی کارفرما هستند.

## خلاصه آخرین اجرای تست‌ها در شاخه `phase3-closure`
| نام فایل تست | وضعیت | تعداد موارد / نتیجه |
| :--- | :--- | :--- |
| `backend/test_golden_offline.py` | PASS | ۲۷ از ۲۷ مورد سبز |
| `backend/test_acceptance_ordinal.py` | PASS | تمام موارد سبز، صفر NOT RUN |
| `backend/test_phase3_verify.py` | PASS | V1 تا V14 و W1 تا W5 کاملاً سبز (0 failures) |
| `backend/test_sql_agent.py` | PASS | ALL PASS |
| `backend/test_routing_safety.py` | PASS | ALL PASS |
| `backend/test_router_fixes.py` | PASS | ALL PASS |
| `backend/test_coverage_guard.py` | PASS | ALL PASS |
| `backend/test_request_lifecycle.py` | PASS | ALL PASS |
| `backend/test_step0_owner_bugs.py` | PASS | 0 failures |
| `backend/test_phase3_stream.py` | PASS | 0 failures |
| `backend/test_phase3_closure.py` | PASS | ALL PHASE3 CHECKS PASSED |

## پیگیری owner GENERAL_CHAT — ۲۰۲۶-۱۰-۲۹
BASE_COMMIT=ee8f9ce، branch=feature/crm-user-panel. دو اصلاح مستقل:97e36c4 بودجه عمومی/finish_reason،7d873f7 نمایش مدل واقعی در برابر انتخاب SQL. گزارش و وضعیت تفصیلی: docs/GENERAL_SQL_OWNER_ACCEPTANCE_20261029.md و checkpoint append در docs/AGENT_HANDOFF.md. سه تغییر tracked قبلی مالک حفظ‌اند؛ GENERAL فقط Groq/پیام جاری است، هیچ inference محلی یا SQL کسب‌وکاری برای این پیگیری برنامه‌ریزی نشد. تست هدف ۴۱ method/۸۲ subtest و UI: ۹ تست پاس؛ رگرسیون نهایی general-completion-final-20261029 روی7d873f7 در حال اجراست. قدم بعد: پایان شاهد زنده و رگرسیون، reload عادی launcher شناخته‌شده، ثبت نتایج واقعی و توقف.

پیگیری کامل شد: نسخه اجرایی آزموده7d873f7؛ ۵۸ فایل/۵۰۸ unittest/۱۰۸۷ subtest، صفر failure/error/skip؛ UI: ۹ تست، simulated26، build46module پاس. normal/SSE عمومی واقعی با stop معتبر و صفر SQL پاس؛ Groq با درخواست انتخاب local نیز تأیید شد. ارزیابی ناقص خواننده اولیه SSE حفظ و در گزارش جداست. هیچ businessSQL تازه اجرا نشد؛ تاریخ و منابع تغییر نکردند. مرحله بعد فقط مشاهده نسخه تازه در پنل توسط مالک است؛ قابلیت بعدی خودکار شروع نمی‌شود.

## تداوم امن گفتگو — ۲۰۲۶-۱۰-۳۰
BASE_COMMIT=b05c81c، branch=feature/crm-user-panel؛ کد699bce7 وprompt8925da0. رگرسیون نهایی8925da0:59فایل یکتا/528unittest/1087subtest،0failure/error/skip،همهguard_ok/exit0؛ استانداردunittestمستقیم20تست جدیدپاس؛Node11/simulated26/Vite46moduleپاس. اجرای واقعی عمومی8تماسGroq درnormal/SSE،پاسخ کوتاه135/145کلمه،پاسخ مفصل‌تر ودوپیگیریهمانconversationپسازتغییرانتخابمدل،همهstopوSQL0. دوکنترل واقعی انقضامجوز هم مدل0/SQL0 پاس‌اند؛ این‌ها اجرای SQL یا پذیرش زنده داده نیستند. SQLزندهblockedauthorization(انقضایruntime2026-10-29T20:41:09Z)،تمدیدخودکارانجامنشد. حافظههمانSessionStoreباdialogue_v1ومراجعprovenance،بدونpersistجدید. تغییرهایowner3محفوظ. قدمبعد:بارگذاریlauncherمعمول،تأییددستی چک‌لیست مالک؛ برایSQLفقطپسازتمدیدصریح،بازآزمایی منتخب بامرجمستقل. گزارشSQL_AGENT_CONVERSATION_CONTINUITY_20261030.md/checkpoint docs/AGENT_HANDOFF.md. RAGشروعنشود.


## تکمیل پاسخ مالک و SQL زنده — ۲۰۲۶-۱۰-۳۰، ۱۱:۲۳Z

BASE_COMMIT=aa087f5، branch=feature/crm-user-panel، executable آزموده8925da0؛ این پیگیری فقط مستندات را تغییر داد. مالک زنجیره عمومی پنل و حفظ موضوع را تأیید کرد؛ «چرا؟» روشن‌سازی معتبر چند محور فروش بود. تمدید صریح همان SQL با پایان15:08Z/18:38تهران اعمال و مجوزهای مؤثرreadonly تأیید شد؛ بدون تغییر اتصال/credential/منابع/grant. پذیرش زنده تازه۲۱/۲۱ HTTP normal/SSE پاس با مرجع مستقل،۶تماسGroq(۲SQLgeneration+۴عمومی)،۱۴SQLمحصول و۱۷مرجع جدا،history/terminalیک‌بار،QA18002logout/closed. executable8925da0 همان نسخه رگرسیون کامل موجود528unittest/1087subtest،صفرfailure/error/skip است؛ کد عوض نشد و suite کامل تکرار نشد. launcher قبلی شناخته‌شدهCtrl+C و launcher عادی جدید آماده127.0.0.1:18001/tabsecureopened؛ حافظه اجرای قبلی پایان یافت. گزارشSQL_AGENT_CONVERSATION_CONTINUITY_20261030.md. تغییرهای مالک و.env محفوظ؛ handoff فقطappend/untracked. فقط قدم بعد:مالک زنجیره SQL منتخب را در تب تازه بررسی کند؛ فراتر از پذیرش منتخب یا RAG خودکار شروع نشود.


## Natural Incident + semantic catalog/admin round started 2026-10-30T12:25Z
Base6d538a1/indexempty/feature-crm-user-panel; onlyowner3 tracked modifications, no relevant unfinished source edit; onlyroot agent active/noGitlock. OrdinaryownerlauncherPID10304/PTY56710 onloopback18001 loaded8925da0,SQLconfigdeadline15:08Z/18:38Tehran unchanged. Eight-hour work ceiling20:25Z; last hour reserved19:25Z; SQL doesNOTinherit thatwindow. Noautoextension. Historical ordinal provider payload unavailable in reviewed artifacts (metadata only), so HISTORICAL_UNVERIFIED. Current actualHTTP/service/adapter synthetic marked-CRM boundary PASS: no marker automatically egressed; initial16method run included15inheritedtests, NOT16new. Customload_tests now7newmethods:1boundaryPASS+6behaviorRED/0errors, exact questions reproduced. Logs private semantic-catalog-20261030. No real CRM/provider reproduction of suspect path before gate.
Owner explicitly assigns current authenticated tester/owner ADMIN for this local panel, with Englishsource+Persianguide names. Role must bind server-side protected ownerSID, notclientflag. Work inprogress UNCOMMITTED: semantic_catalog.py/versionedIncidentseed, sharedexecutionadmission guard andboundedmetadata reader; natural parser/rowrefs/adminAPI/UI notyetimplemented. Existingpermissions/sourceceiling/catalog JSON NOTchanged. Plan:store CAS/atomic + sharedsnapshot tests; naturalgrammar/importantpending/resultordinal local; protectedadminAPI+realpanel; boundedlive metadata/SQL acceptance ONLYbefore15:08Z thenfinalfullsafe/build. Preservecurrent changes iflimit; doNOTclaimready/commitpartial. No subagents, noRAG/newSQLsource, no rawpayload/CRMdata saved. Next:finish source overlay andrequest-bound provider snapshot, targeted unit tests, then naturalhandlers + adminrole binding/UI.

## Natural/catalog final checkpoint — 2026-10-30T14:15Z
BASE_COMMIT6d538a1/branchfeature-crm-user-panel; executable7b7fc07, backendbyte-identicaled2e688. Core0d91e42, snapshot8b2522e/ba1fc7b, stale-extractd5099d1, realUI2d1bc2c, preparedparams5b04533, tests4d2d100, adminfailclosedc81f250, humanstatused2e688, pagesearch7b7fc07. HistoricalwireUNVERIFIABLE/currentmarkedboundaryPASS; observed3finaladaptercallsallpayloadverified/allstop, noCRMpayloadsaved. RealAPIed24/24PASS sixnormalSSE+importantyes/samefirstID/order/ref30/disablerollbackdurable/logout; previousba1batch24/24preserved; firstpartialharnesserror+secondpipelinefailurepreserved/corrected, noterased.
Finalsafe59files528unittest1087subtests0failure/error/skip/allguard_okexit0; new2files29methods9subtests0failure/error/skip=>61files557unittest1096subtests. Firstfull3failures1error retained, fixedwithoutweakeningassertions. Frontend14tests+26simulated+auth/modelchecks+build48PASS on7b; backendunchangedaftered. OrdinarylauncherPTY34292/PID6600 ready127.0.0.1:18001/newsecuretab; QA18002closed. Nativebrowsertextobservedadmin+inputwithoutCRM screenshot; inputclicktwiceAccessDeniedGetCursorPos0x80070005 evenfreshwindowrecovery. Browserautomationinventoryonlyiab/mcpapp,notnativeEdgetabs; no workaround/bypass. BrowserworkflowNOTVERIFIED;ownerasyncmanualcheckpending. DoNOTclaimallgatesdelivered/UIaccepted.
Activecataloghashceb16dff63c6d8167fde8cadf00954578dfebea3c6d6afb660393ad59577fb3b epoch7; realmetadataIncident+Accountdraft/review/onlyIncidentpublish persisted. Otherentitiesdraftonly; noallowlist/basecatalog/DSN/grantchange;sourceCreatedOntimebasisunknown/dateblocked. SQLfixeddeadline15:08Z=18:38Tehran; noautorenew. Owner3/env/basecataloghashesunchanged,handofforiginalprefixpreserved,all2229initialuntrackedretained,indexemptybeforefinaldocsstage. ReportSQL_AGENT_NATURAL_CATALOG_20261030.md. NextONLYmanualowner5stepacceptance/currentwindow;outsideitneedexplicitSQLrenewal,notautomatic. Docs-onlycommit+finalintegritythenSTOP. NoRAG/newentities.
## SQL Agent Context / sales metadata — checkpoint 2026-10-30

BASE_COMMIT=2197dab; branch=feature/crm-user-panel. Independent code commits: a2b8b29 (retain successful context/list/current after public/failure), 8b06ea0 (installed owner runtime shared guarded LLM coordinator), 9a8b92d (official metadata adapter and scoped drafts in the existing Store). No base catalog/data grant/config/owner changes staged. Owner files NOTES_phase3.md/resolve_output.txt/routing_output.txt and untracked docs/AGENT_HANDOFF.md preserved. Other same-checkout chat observed idle; no coordination messages sent.

Targeted context: 37methods/4subtests PASS. Shared-agent latest7methods PASS. Metadata/admin/session final40methods/5subtests PASS; publicstream4 PASS. Final guarded regression on9a8b92d completed: batch sales-final-regression-20261030 has65validcommands exit0/592unittest1101subtests0F0E0skip, plus one incorrect wrapper filename test_owner_public_stream.py exit1/0tests (batch exit1, NOT claimed green). Correct test_owner_public_streaming.py separately passed4tests/exit0 in sales-stream-final-20261030 on identical source. Composite valid coverage66files/596unittest/1101subtests0F0E0skip/allguards. No executable changes after this run. No frontend change/build/live calls/restart.

No live CRM/provider calls; previous checkpoint SQL deadline passed before this round and current secure authorization not reverified or renewed. No restart of running panel; do not attribute source commits to an already running process. No sales entity/relationship activated: official endpoint/build, exact metadata/data scope and connector mapping still unconfirmed. Receipt/payment source not identified or verified. Current deliverable report docs/SQL_AGENT_SALES_CONTEXT_20261030.md; CEO list docs/SQL_AGENT_ENTITY_DECISION_LIST_20261030.md. Overall requested sales acceptance remains INCOMPLETE. Next: finish regression and integrity, then the metadata/authorization-dependent activation work; no RAG or arbitrary table count.

Final integrity COMPLETE: owner3 + original untracked handoff + base schema catalog hashes unchanged; every initially untracked path retained/untracked. Final summary artifacts/sql-agent-sales-20261030/final-summary.json. Code tested9a8b92d; following documentation commit has no executable changes. Remaining work is explicitly the blocked/unverified sales scope described in the report, not a completed acceptance claim.
