# Dynamics B — in progress; not accepted

Owner authorization: B message 2026-11-04. Worktree only; CRM SELECT only; no GRANT/admin/RAG. 18001 deployment authorized only after all three gates PASS.

Baseline HEAD 60c575729222f21911e1b88c88e3d5b6f02c1734; isolated worktree initially clean. Main HEAD 98c18a3; owner scope-comparison.json and scratch preserved. Baseline hashes: dynamics-sales-b-20261104/baseline-snapshot.json.

Known open: current-reference interpretation; greeting; pending completion; 08S01 cause unknown; document sources not executable; state shared across ports. Historical tests 189 backend/25 UI/build PASS are not new B results.

Acceptance contract and independent fixture recorded in isolated backend/owner_acceptance_25.v1.json and owner_acceptance_fixture.v1.json before product edits. Budget: at most 360 native SQL, 160 provider, two live cycles, including preflight/failed attempts; external cumulative acceptance-budget.json.

Next: targeted offline baseline, state-path isolation, effective reader permission probes. No live calls yet. Organizational authority/retention independently unverified; owner consent recorded, no new organizational claim. Exposed key not used/stored/revoked by this work.

Rollback proposal: no automatic rollback; stop 18004 officially, use separate worktree at recorded checkpoint; preserve main owner files and shared state. 00d664d is an available older candidate, not a known-good release; date contract differs.

Superseded: core-r1/r2 greeting and exact-role bypass PASS results do not establish the owner-approved LLM-first architecture. Subsequent results are separately named llm-first.

## 2026-11-05 owner-manual stabilization security
C-1 RED: forced GLOBAL_SQL_ANALYTICS reached general service constructor in owner fixture. GREEN: test_owner_delivery_contract 7/7 PASS, no network, continuation-targeted logs.
.env ACL before SDDL: O:BAG:S-1-5-21-3930597362-1951625867-2572429828-513D:AI(A;ID;0x1301bf;;;S-1-5-21-470952534-4113933386-4213555928-3308109914)(A;ID;0x1301bf;;;S-1-5-21-3930597362-1951625867-2572429828-1000)(A;ID;0x1301bf;;;S-1-5-21-3075395771-3622337854-1731811585-1049149175)(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;0x1200a9;;;BU)
Service process owner AI\Administrator matches current SID S-1-5-21-3930597362-1951625867-2572429828-500. Restricted to that SID + SYSTEM + Administrators, no key value read.
Rollback PowerShell: $restoreAcl=Get-Acl -LiteralPath 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\.env'; $restoreAcl.SetSecurityDescriptorSddlForm('O:BAG:S-1-5-21-3930597362-1951625867-2572429828-513D:AI(A;ID;0x1301bf;;;S-1-5-21-470952534-4113933386-4213555928-3308109914)(A;ID;0x1301bf;;;S-1-5-21-3930597362-1951625867-2572429828-1000)(A;ID;0x1301bf;;;S-1-5-21-3075395771-3622337854-1731811585-1049149175)(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;0x1200a9;;;BU)'); Set-Acl -LiteralPath 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\.env' -AclObject $restoreAcl


18004 scope updated: sha256:58dfe137f0b2b706ba5eda6009bc229ce56d93b1d93a23638643efc84912978b -> sha256:07a63c2b9acb97eaded6647acdac0e8a7996db5f44c207ffa680d35305e284e0; scope=a6e9c9eeadb6d7fb03d4b9bbb957143f4b6c1d1a9b2b77cc1055472d1dc9c58f; semantic=a33d76951538c51e3a936aec16a8ac353f2a5318b4d11f53d60198d0e65a9564; same enrollment and counters preserved. Logical metadata cached 20261017, current column permissions independently probed.

18004 scope updated: sha256:07a63c2b9acb97eaded6647acdac0e8a7996db5f44c207ffa680d35305e284e0 -> sha256:80d086934446511df65101e8529cd0ddc6af8abe95360dc8104234b5e0e9cdad; scope=2d4282292abb60708527f6dc96c4a3da48e4615991c6643d6829428087caf392; semantic=9598b58f8daf5ca076e596f58cae34f9442830fe7a3bfe38f4e125ecee7439b5; same enrollment and counters preserved. Logical metadata cached 20261017, current column permissions independently probed.

18004 scope updated: sha256:80d086934446511df65101e8529cd0ddc6af8abe95360dc8104234b5e0e9cdad -> sha256:f6ba3df9bfc228e4d0715c7a7ee50f3fcd43dee4d8005878baed4300b4861692; scope=04daca6112784db96ea14bfd85573b2de185ec2a6f4d08916cad0d3eaf78ce99; semantic=f6fdc9f7476431db4484ae67a6b975706694c97fda2ce73725d1323c4b8d6f4d; same enrollment and counters preserved. Logical metadata cached 20261017, current column permissions independently probed.

18004 scope updated: sha256:f6ba3df9bfc228e4d0715c7a7ee50f3fcd43dee4d8005878baed4300b4861692 -> sha256:6d7a49a0e8674e86cc9cc2007c90c9389776f83539558409adefce021601a622; scope=85c67591fbf08996f47ed045987aa86dc13929b2efbe17dfbcd766ba30b1b052; semantic=57a403f40343476dcfb42b164e565f0b1d8dc98b56a0551b60c14e65614ffc4f; same enrollment and counters preserved. Logical metadata cached 20261017, current column permissions independently probed.

## Final owner-manual stabilization 2026-11-05T07:26:18.720986+00:00
# تحویل تثبیت دستی — BLOCKED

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

Runtime18004: http://127.0.0.1:18004 build bdbdbb85e38a34b9 / PID10948؛ code=d55749b. تست زنده قبل از حذف self-edge روی build415f3bd147bfcb5b بود؛ policy نهایی بعد از آن فقط readiness و بررسی آفلاین دارد.
بودجه مأموریت: {'native_sql': 138, 'provider': 4, 'live_cycles': 1} از360SQL/160provider/3دور؛ تجمعی224/28/2؛ باقی {'native_sql': 222, 'provider': 156, 'live_cycles': 2}. همه preflightها، failureها وhealth درledger هستند.

ACL after: Administrator/SYSTEM/Administrators F only. Scope fingerprint loop: before snapshot1.212s/fingerprint0.887s, after0.424s/0.062s; same checks per snapshot, no cross-request cached authorization. Startup costs and all failed preflights counted. Final policy activity-only-parent actual offline validator RED/GREEN; no SQL or model used. Historical353-file metric replaced by noncache source comparison in attestation.
