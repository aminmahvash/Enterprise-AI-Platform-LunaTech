# بازبینی مرحلهٔ ۱ — Dynamics Assistant، فروش و تیکت

تاریخ بررسی: ۲۰۲۶-۱۱-۰۱، Asia/Tehran. منبع حقیقت این گزارش فایل‌ها، Git و خروجی‌های تازهٔ آفلاین است. حافظهٔ گفتگو فقط برای یافتن مسیر شواهد استفاده شد. گزارش‌های قدیمی، مجوز زنده یا پذیرش نسخهٔ فعلی محسوب نمی‌شوند.

**پیشنهاد تصمیم: `6d8af70` نیازمند بازگرداندن موضعی تغییر guard و اصلاح‌های محدود است؛ بازگرداندن کل commit پیشنهاد نمی‌شود.** حذف استخراج وضعیت برای تمام مسیرهای `INCIDENT_*` یک نقص واقعی را سبز کرده است: در Case 28، «فقط بازها» به SQL فاقد شرط وضعیت می‌رسد. در مقابل، اصلاح ستون شمارش Incident، formatter مشتری و بیشتر تغییرهای auth قابل حفظ‌اند. مسیر نصب‌شدهٔ Agent/semantic store نیز با قابلیت فروش و یادداشت ادعاشده هماهنگ نیست.

| اولویت | یافتهٔ مشاهده‌شده | اثر و پیشنهاد |
|---|---|---|
| ۱ | Case 28 سبز است ولی SQL شرط وضعیت ندارد | حذف عمومی guard بازگردانده شود؛ اصلاح واقعی باید predicate و پارامتر وضعیت را ثابت کند |
| ۲ | مجوز امن منقضی و fingerprint کاتالوگ با مجوز متفاوت است | اجرای زنده و startup تازه مبنای پذیرش نیست؛ pin یا سقف guard خودکار تغییر نکند |
| ۳ | semantic store، annotation را حذف و schema مکالمه را به incident محدود می‌کند | تست ابزار/router با قابلیت چت نصب‌شده برابر نیست؛ اتصال قابلیت‌های فعلی پیش از live اصلاح و آزموده شود |
| ۴ | mock ستون ناموجود و fixture خالی را به count غیرصفر تبدیل می‌کند | اصلاح fixture جدا از محصول؛ assertion روی SQL/params و نتیجهٔ صفر واقعی لازم است |
| ۵ | سند خارج Git، مجوز و آمادگی و شاخص مالی را بیش از شاهد اعلام می‌کند | سند فعلاً فقط ادعا؛ پس از تأیید مرحلهٔ ۲ اصلاح و به docs منتقل شود |

## ۱. وضعیت مخزن و حدود کار انجام‌شده

- branch: `fix/sales-ticket-stabilization`؛ HEAD: `6d8af7016681f7adfe31109dbcc9a558d9002edf`.
- رابطهٔ ancestry با `git merge-base --is-ancestor` برای هر دو گام، exit 0: `36c7c20 → 497a82f → 6d8af70`.
- `497a82f`: ۳۰۳۲ فایل، ۲۰۳۶۴۹ insertion و ۱۱۵ deletion؛ بخش بزرگی از آن ورود artifactهای تاریخی است، نه تغییر محصول تازه.
- `6d8af70`: ۱۰ فایل، ۲۶۱ insertion و ۵۵ deletion.
- وضعیت ورود و کنترل پایانی: فقط `?? scratch/`؛ نه diff tracked و نه staged diff وجود دارد. ۹ فایل untracked فقط فهرست شدند و محتوایشان خوانده نشد.
- worktreeهای موجود: checkout اصلی، `C:/Lunatech/lt-audit-8674108` روی `8674108`، `lt-audit-f685367` روی `f685367` و `lt-baseline` روی `3fcf097`؛ به آن‌ها دست زده نشد.
- مطابق استثنای صریح مأموریت، worktree جدید `C:/Lunatech/lunatech_baseline` با دستور `git worktree add --detach ..\lunatech_baseline 36c7c20` ایجاد شد؛ `.env` کپی نشد؛ وضعیت آن پس از تست خالی است.
- هیچ commit، checkout، reset، stash، merge، push، حذف فایل، تغییر محصول یا سند موجود انجام نشد. همهٔ خروجی‌های این بررسی در `C:/Lunatech/review_out/dynamics-stage1-20261101/` هستند.
- هیچ SQL زنده، provider، HTTP به سرویس جاری یا startup برنامه اجرا نشد. listenerهای 18001/18002 مشاهده نشدند. 8000 و 5173 به‌ترتیب PIDهای 10492 و 14372 داشتند؛ نسخهٔ بارشدهٔ آن‌ها احراز نشد و متوقف نشدند.

شاهد ماشین‌خوان: [repo-state.json](C:/Lunatech/review_out/dynamics-stage1-20261101/repo-state.json). این فایل hash بایت‌های فایل‌های منتخب و وضعیت Git را ثبت می‌کند؛ تفاوت CRLF با blob به‌تنهایی تغییر محتوایی Git تلقی نشده است.

## ۲. پیش‌بررسی ایمنی و اجرای suiteها

پیش از اجرا، `test_offline_guard.py`، importهای golden، harness پیش‌از-import در `test_phase3_step1_reproduce.py`، fixtureهای contract و auth و تنظیمات خروجی completion بررسی شدند. `test_golden.py` به‌تنهایی runner زنده است و **مستقیم اجرا نشد**؛ فقط توسط golden آفلاین با مرزهای I/O مصنوعی استفاده شد. contractهای جدید SqlExecutor را Mock می‌کنند؛ auth از TestClient درون‌پردازه استفاده می‌کند، نه listener واقعی.

bootstrap مستقل، پیش از import برنامه: محیط child را از تنظیمات runtime پاک می‌کند؛ loader فایل env را خنثی می‌کند؛ خواندن `.env` و فایل‌های `.bin` را رد می‌کند؛ pyodbc.connect، شبکه، subprocess و بازکردن فایل برای نوشتن بیرون پوشهٔ خروجی را مسدود می‌کند. فقط socketpair کنترل داخلی asyncio مجاز است. `PHASE3_MATRIX_JSON` و مسیرهای دادهٔ مصنوعی بیرون مخزن تنظیم شدند. این گاردهای تست جای مجوز تولید نیستند و منطق محصول را جایگزین نکرده‌اند.

فرمان قابل‌تکرار هر اجرا، با cwd همان revision:

```text
C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe -I -S -B C:/Lunatech/review_out/dynamics-stage1-20261101/offline_bootstrap.py <ROOT> <TEST_FILE> <OUTSIDE_OUTPUT_DIR>
```

فرمان‌های دقیق و exit هر فایل در [offline-results.json](C:/Lunatech/review_out/dynamics-stage1-20261101/py312/offline-results.json) هستند. خروجی خام هر مورد در پوشهٔ همان suite موجود است. در اجراهای معتبر هیچ تلاش ممنوعی در `REVIEW_GUARD_RESULT.denied` ثبت نشد؛ هیچ skip یا xfail تازه‌ای ایجاد نشد.

| suite / case | 36c7c20، اجرای تازه | 497a82f، گزارش مالک | 6d8af70، اجرای تازه | exit پایه / فعلی |
|---|---|---|---|---|
| backend/test_golden_offline.py | ۲۹/۳۱ case؛ ۳۹/۴۱ turn؛ ۸۲ assertion و ۲ شکست، Caseهای 28 و 29 | ۲۴/۳۱؛ ۳۳/۴۱؛ ۹ شکست assertion، شامل ۶ غیرمنتظره و ۳ known؛ فرمان و لاگ اصلی این اجرای مالک در شواهد بررسی‌شده موجود نبود | ۳۱/۳۱؛ ۴۱/۴۱؛ ۸۲ assertion، صفر شکست | 1 / 0 |
| backend/test_golden_questions_contract.py | فایل در این revision وجود ندارد؛ اجرا نشده | ۲۵/۲۵، گزارش مالک | ۲۵ تست، صفر failure/error/skip | N/A، probe وجود فایل exit2 / 0 |
| backend/test_sales_sql_package_contract.py | فایل در این revision وجود ندارد؛ اجرا نشده | ۱۷/۱۷، گزارش مالک | ۱۷ تست، صفر failure/error/skip | N/A، probe وجود فایل exit2 / 0 |
| backend/test_phase3_completion_suite.py | matrix:۳۰/۳۰، positive controls، sentinel و D1/D2: PASS | OK، گزارش مالک؛ تعداد روش unittest نیست | همان چهار کنترل PASS؛ matrix:۳۰/۳۰ | 0 / 0 |
| backend/test_local_auth_experience.py | فایل وجود ندارد؛ اجرا نشده | در 497a82f وجود ندارد | ۳ تست، صفر failure/error/skip | N/A / 0 |
| ریشه/test_golden_offline.py، بررسی اثر runner دوم | ۲۳/۳۱ case؛ ۳۰/۴۱ turn؛ ۱۴ شکست از ۸۲ assertion | نسخه با backend متفاوت است؛ نتایج مالک را بدون فرمان دقیق نمی‌توان به یکی منتسب کرد | ۳۱/۳۱؛ ۴۱/۴۱؛ صفر شکست | 1 / 0 |
| backend/test_sql_agent_local_owner_session.py، تکمیلی | این دور تکرار نشد | — | ۱۴ تست، صفر failure/error/skip؛ شامل negative auth | — / 0 |
| backend/test_owner_live_repairs.py، تکمیلی | این دور تکرار نشد | — | ۶ تست، صفر failure/error/skip؛ قراردادهای P3-X | — / 0 |

سه suite غایب به baseline کپی نشدند؛ ادعای اجرای آن‌ها روی 36c7c20 نمی‌شود. «چهار suite روی دو revision» فقط برای دو suite واقعاً مشترک مقایسهٔ اجرایی کامل دارد.

تلاش نخست این بررسی از Python 3.14 برای child استفاده کرد و پیش از ورود به تست با `pydantic_core._pydantic_core` شکست خورد؛ dependency موجود برای CPython 3.12 است. تمام آن لاگ‌ها و exit1ها در پوشهٔ اصلی حفظ‌اند و **شکست runner** محسوب می‌شوند. اجراهای معتبر با Python 3.12.7 موجود پروژه، بدون نصب dependency، در `py312/` ثبت شدند. probe نخست scope نیز با نام متد اشتباه در helper شکست خورد؛ در `scope-probes-6d/` حفظ است و شاهد محصول نیست. نسخهٔ دوم همان probe با مرز resolver صحیح اجرا شد. دو خطای صرفاً نمایش خروجی با encoding کنسول نیز از نتایج تست جدا هستند.

### طبقه‌بندی شکست‌های گزارش‌شدهٔ 497a82f

| case / assertion گزارش‌شده | طبقه‌بندی با شاهد | حد قطعیت |
|---|---|---|
| 1: count=0 | ناسازگاری mock با COUNT_BIG؛ branchهای fake در نسخهٔ 497 فقط COUNT(*) را می‌شناسند؛ SQLهای شمارش به COUNT_BIG تغییر کرده‌اند | مکانیزم در diff روشن است؛ انتساب assertion دقیق به فرمان مالک بدون لاگ اصلی قطعی نیست |
| 2: count=0 | همان ناسازگاری mock؛ شمارش Opportunity کل، در fake عدد ثابت دارد و در syntax جدید به branch غیر-count می‌رود | علت mock قابل مشاهده؛ صحت عدد SQL زنده اثبات نشده |
| 3: count=0 | همان ناسازگاری mock در Lead | مانند بالا |
| 15: count=0 | همان ناسازگاری mock در شمارش Lead با فیلتر | مانند بالا؛ fake پارامتر وضعیت را نیز تقریبی تفسیر می‌کند |
| 13: نام کوتاه مشتری / ادامهٔ درخواست | ناسازگاری runner و fixture هویت؛ root در 497 هنوز ACC-* و نام متنی را جای GUID به کار می‌برد، backend GUID و CustomerIdType دارد | baseline ریشه هم Case13 را رد می‌کند، baseline/backend رد نمی‌کند؛ شاهد محصول تازه برای تغییر نام کوتاه نداریم |
| 28، شکست‌های known | نقص قدیمی در انجام پیگیری وضعیت؛ baseline در turn2 fail-closed است | 6d guard را حذف کرده و اکنون SQL بی‌فیلتر اجرا می‌کند؛ این **رگرسیون محصول/guard** با وجود golden سبز است |
| 29، شکست‌های known | عمدتاً assertion متن formatter؛ baseline SQL به CustomerId/Type مقید است ولی formatter نام مشتری را ندارد | 6d formatter مناسب را انتخاب می‌کند؛ SQL scoped باقی مانده؛ استقلال Chat B و شکست resolver جدا بررسی شدند |

تعداد ۶ assertion غیرمنتظرهٔ مالک بین caseهای پنج‌گانه گزارش شده، ولی توزیع دقیق هر assertion در فایل قابل‌مشاهده موجود نیست؛ آن‌ها به‌صورت ساختگی بازسازی نشدند. علاوه بر mock، یک رگرسیون واقعی در 497 وجود دارد: شمارش Incident از OpportunityId استفاده می‌کرد و در یکی از توابع متغیرهای count_sql/id_col ناسازگار شده بودند؛ 6d آن‌ها را اصلاح کرده است. سبزشدن fake این نقص SQL را به‌تنهایی آشکار نمی‌کرد.

## ۳. حفظ P3-X و بازبینی diff

سه قرارداد اصلی دست‌نخورده‌اند: SYSTEM همچنان لفظ JSON دارد؛ response_schema با `strict=True`، `required` کامل و `additionalProperties=False` بسته است؛ reference و limit همچنان enum متنی بستهٔ `row:N/current/none` و `preserve/limit:N` و بازاثبات سمت سرور دارند. فایل‌های `conversational_agent.py`، `language_interpreter.py`، `semantic_request.py`، `conversation_flow.py`، `incident_natural.py`، `owner_provider.py`، `providers/openai.py` و تست‌های P3-X در diff 36c→6d تغییر ندارند. از این مجموعه فقط `chat_service.py` عوض شده است.

شاهد با diff کامل: [p3-x-preservation.diff](C:/Lunatech/review_out/dynamics-stage1-20261101/p3-x-preservation.diff). diff محصول و تست هر commit: [497a82f](C:/Lunatech/review_out/dynamics-stage1-20261101/497a82f-runtime-tests.diff)، [6d8af70](C:/Lunatech/review_out/dynamics-stage1-20261101/6d8af70-runtime-tests.diff). آزمون تکمیلی P3-X شش روش پاس شد؛ این شاهد آفلاین است.

### جدول فایل‌های محصول، launcher و تست

خط‌ها مربوط به HEAD فعلی‌اند؛ سابقهٔ تغییر هر path در CSV پیوست مشخص است.

| فایل / محل اصلی | خلاصهٔ تغییر در 497 و/یا 6d | نوع و عمومیت | پیشنهاد |
|---|---|---|---|
| backend/app/services/filter_coverage.py:117 | 6d برای تمام INCIDENT_*، namespaces=[] می‌گذارد | محصول؛ قاعدهٔ عمومی ولی guard وضعیت را تهی می‌کند | بازگرداندن همین حذف guard؛ جایگزین با قرارداد واقعی وضعیت تیکت |
| backend/app/services/chat_service.py:3615 | 497، exception برای چهار route فروش نسبت به chat_entities | محصول؛ عمومی، بدون حل schema Agent پیشین | اصلاح محدود و آزمون owner واقعی با provider مصنوعی؛ bypass تنها کافی نیست |
| همان:2030، 5810، 6485 | متن صفر نتیجه برای domain مناسب و تفکیک برنده/درجریان و disclaimer | محصول؛ عمومی | حفظ؛ با معنای تأییدشدهٔ وضعیت و تست SQL همراه باشد |
| همان:6172 و 6334 | انتقال state_code و has_qualifying_opportunity به count/list کل Lead | محصول؛ عمومی | حفظ مشروط؛ مسیر scoped customer و latest باید همان فیلترها را نیز حمل کنند |
| همان:8541، 9179 | خواندن note روی رکورد؛ fallback ticket notes؛ شمار sql_calls دستی | محصول؛ عمومی؛ hardcode کد نوع 3/4/112 | اصلاح: gate snapshot، مرجع current، قید polymorphic، شمار واقعی، خطا در برابر نبود note |
| همان:9825 | 6d در continuation مشتری از format_customer_answer استفاده می‌کند | محصول؛ formatter عمومی | حفظ؛ SQL/params مستقل scoped هستند |
| backend/app/services/incident_sql.py:1502 و 1647 | 497 ستون OpportunityId/متغیرهای نامعتبر در count Incident؛ 6d به IncidentId/count_sql اصلاح می‌کند | محصول؛ SQL عمومی، رگرسیون معرفی‌شده در 497 | اصلاح 6d حفظ؛ fixture باید ستون ناموجود را رد کند |
| همان:1544، 1567 | ابزار note پارامتری، ترتیب ID؛ حذف IsDocument=1 | محصول؛ عمومی؛ مسیر قدیمی مستقیم/بدون snapshot | ترتیب و پارامترها حفظ؛ تعریف «آخرین یادداشت» و دسترسی اصلاح شود |
| همان:1687، 1721، 1930، 1955 | COUNT_BIG کلید سند، فیلترهای Lead و شمارش Opportunity | محصول؛ عمومی | حفظ شمارش کلید؛ مقایسهٔ مرجع و صفر واقعی لازم |
| همان:1750 تا 2145 | projection نام Lead، ترتیب created+ID، سقف برخی listها 20، ساخت full_name در Python | محصول؛ عمومی | حفظ قسمت‌های معتبر؛ حد و نام رکورد در هر domain جدا تست شوند |
| backend/app/services/question_router.py:193، 923، 1125، 2181، 2457 | write refusal گسترده‌تر؛ note intent؛ latest همراه status؛ Lead→Opportunity disambiguation | محصول؛ واژگان عمومی، شرط مشتری خاص اضافه نشده | حفظِ intentهای معتبر؛ اتصال کل chain و محدودیت count/qualifier باید اثبات شود |
| backend/app/services/crm_vocabulary.py:164 و 198 | in_progress=[1] جدا از open=[1,2] | محصول؛ معنای عمومی ولی متکی به metadata tenant | حفظ با منشأ معنی؛ assertion قدیمی در router_fixes به همین قرارداد تغییر کرده |
| backend/app/sql_agent/executor.py:461 و 484 | note tool در مسیر validator و snapshot؛ fallback JOIN ticket→annotation | محصول؛ عمومی | اصلاح: snapshot حاوی annotation نیست؛ JOIN fallback فاقد discriminator=112 و canonical ticket proof است |
| backend/app/sql_agent/semantic_catalog.py:193 | dependencyهای opportunity/lead افزوده ولی chat_entities فقط incident و annotation همچنان حذف | محصول؛ gate عمومی ناسازگار با ادعای قابلیت | اصلاح محدود در دامنهٔ مصوب؛ منبع تازه فعال نشود |
| backend/app/schema_catalog.json:84، 112، 2396، 79698 | OptionSetها، ۱۳ edge، pendingها؛ ۹ table اجرایی و ستون‌هایشان ثابت‌اند | کاتالوگ فنی؛ دادهٔ سازمانی جدید تأیید نشده | metadata/pending حفظ؛ انتشار edgeها و scope pin بدون بازبینی انجام نشود |
| backend/app/sql_agent/owner_session.py:104 | 6d، peerهای loopback و Host/Origin localhost افزوده | auth؛ عمومی، نه مخصوص مشتری | اصل تغییر قابل حفظ؛ alias-origin و IPv6 gaps تست شوند |
| backend/run_owner_pilot.py:71 | readiness تا ۳۰ retry به‌جای یک تلاش | launcher؛ عمومی | حفظ مشروط به تست readiness موفق/ناکام؛ retry در SQL/provider اضافه نشده |
| launcher.bat:7 | wrapper تازه برای owner launcher، fallback به start_local.bat | launcher؛ عمومی | یک مسیر canonical؛ fallback به runtime متفاوت حذف/صریح شود، بعد از تأیید |
| backend/test_golden_offline.py:315، 350، 377، 600 | syntaxهای COUNT_BIG/COUNT و fallback مسیر dataset | test/mock | تشخیص syntax لازم است ولی mock فعلی برای درست‌بودن query کافی نیست؛ اصلاح fixture جدا |
| ریشه/test_golden_offline.py | 6d با backend بایت‌به‌بایت یکسان؛ GUID/type/status-parameter fixture همگام شد | test/runner؛ نگاشت مشتری‌های fixture فقط در تست است | runner canonical واحد؛ حذف/تبدیل نسخهٔ دوم فقط در مرحلهٔ ۲ با تأیید |
| backend/test_golden_questions_contract.py:34 | ۲۵ router/catalog/tool contract؛ هیچ ChatService.ask ندارد | تست؛ برخی فقط وجود key یا OTC | حفظ با نام‌گذاری سطح شاهد؛ جای پذیرش چت را نگیرد |
| backend/test_sales_sql_package_contract.py:23 | ۱۷ router/tool mock contract | تست؛ عمومی، executor مرز I/O است | حفظ؛ سناریوی Agent/HTTP افزوده شود |
| backend/test_opportunity_count_contract.py:23 | contract شمارش Opportunity با mock | تست؛ عمومی؛ این دور اجرا نشد | حفظ با بازبینی assertion SQL/params در مرحلهٔ ۲ |
| backend/test_router_fixes.py:986، 1023 | سه انتظار in_progress تغییر کرده‌اند | assertion معنایی، نه mock I/O | حفظ فقط همراه منشأ metadata؛ تغییر معنی باید صریح گزارش شود |
| backend/test_local_auth_experience.py:63، 94، 131 | ۳ روش lifecycle/clock/localhost | تست auth؛ عمومی | حفظ؛ دامنهٔ اثبات محدود آن در بخش ۶ آمده |
| backend/test_router_fixes.py.pre-gatea-router-sensitivity-20261010-110743263.bak | نسخهٔ backup قدیمی در WIP tracked شده | artifact، نه runtime | قرنطینه/خارج‌کردن از بستهٔ محصول بعد از تصمیم مالک؛ اکنون حذف نشد |

۹ سند/فایل metadata واردشده در 497: `NOTES_phase3.md` و `docs/AGENT_HANDOFF.md` تاریخچه/ادعاهای قبلی را حمل می‌کنند؛ `docs/PHASE3_STATUS.md:93` checkpoint قبلیِ درحال اجرا را افزوده که اکنون کهنه است؛ `docs/DECISIONS.md:43` دامنهٔ MVP کل سازمان را «تصمیم مالک» نامیده و منشأ تأیید آن باید جدا احراز شود؛ `docs/pilot-controller-assessment.md` تحلیل است، مجوز runtime نیست؛ دو CSV `docs/crm_metadata_LunaGroup_MSCRM*.csv` metadata هستند، نه شاهد مجوز رکوردی؛ دو SQL `docs/metadata_discovery*.sql` query فقط metadata هستند، اجرای آن‌ها در این دور انجام نشد. پیشنهاد برای همه: حفظ تاریخچه، اصلاح ادعا و منشأ در مرحلهٔ ۲؛ هیچ‌کدام اکنون تغییر نکردند.

هر یک از ۳۰۴۰ path تغییرکرده میان دو commit، نوع و commit تغییرش در [file-review-inventory.csv](C:/Lunatech/review_out/dynamics-stage1-20261101/file-review-inventory.csv) آمده است. ۳۰۰۷ path artifact تاریخی‌اند؛ وجود آن‌ها در HEAD، صحت یا اجرای تازهٔ محتوایشان را ثابت نمی‌کند. این inventory با بازبینی اجرایی تک‌تک تست‌های تاریخی اشتباه نشود.

## ۴. پاسخ صریح به ۴-الف تا ۴-هـ

**۴-الف: guard واقعاً ضعیف شده است.** `filter_coverage.py:117` تمام canonicalهای وضعیت Incident را حذف می‌کند. probe کنترل‌شده برای باز، بسته، لغوشده و وضعیت عددی بدون هیچ status plan، هیچ rejection از guard فعلی نگرفت. Case28/turn2 در service با route `INCIDENT_CUSTOMER_SQL` این شکل را اجرا می‌کند:

```sql
SELECT TOP 50 ... FROM [dbo].[Incident]
WHERE [CustomerId] = ? AND [CustomerIdType] = ?
ORDER BY [CreatedOn] DESC, [TicketNumber] DESC
```

دو پارامتر، شناسهٔ مصنوعی مشتری و type=1 هستند؛ هیچ predicate وضعیت وجود ندارد. `list_by_customer` در `incident_sql.py:1659` اصولاً ورودی status ندارد. baseline در همین turn با صفر data SQL روشن‌سازی می‌کند؛ نسخهٔ فعلی یک data SQL بی‌فیلتر می‌فرستد. این نتیجهٔ service آفلاین است؛ وضعیت مسیر نصب‌شدهٔ owner باید پس از رفع gateها جدا اثبات شود. شاهد: [probe فعلی](C:/Lunatech/review_out/dynamics-stage1-20261101/scope-probes-v2-6d/sql-scope-probes.json)، [probe baseline](C:/Lunatech/review_out/dynamics-stage1-20261101/scope-probes-v2-36c/sql-scope-probes.json).

**۴-ب: Case29 تغییر formatter است؛ scope آن پیش از تغییر نیز حفظ می‌شد.** SQL continuation در هر دو revision به CustomerId و CustomerIdType پارامتری مقید است؛ 6d فقط نام مشتری را با formatter مناسب در پاسخ می‌آورد. در probe تازهٔ resolver با None و exception، نتیجه `missing_customer_identity` و صفر فراخوانی `_execute` بود؛ fallback عمومی در این کنترل‌ها دیده نشد. completion matrix در هر دو revision نیز ۳۰/۳۰ پاس است. این نتیجه برای مسیرها و faultهای آزموده‌شده است، نه اثبات تمام ترکیب‌ها.

**۴-ج: mock صرفاً COUNT_BIG را قبول نمی‌کند.** شرط آن `COUNT(*) or COUNT_BIG or COUNT(` است؛ SQL غیر-count همچنان branch list دارد، پس «هر SQL غیرصفر می‌شود» دقیق نیست. بااین‌حال syntax/ستون یا bindها را اعتبارسنجی نمی‌کند: probe روی COUNT_BIG ستون ساختگی، count غیرصفر برگرداند؛ با fixture Incident کاملاً خالی، count مشتری به‌علت `len(rows) if rows else 3` برابر ۳ شد. شاخهٔ تاریخ نیز fallback غیرصفر دارد و شمارش کل Opportunity/Lead عدد ثابت است. این رفتار پیش‌تر نیز در بخش‌هایی وجود داشت؛ افزودن COUNT_BIG پوشش آن را گسترش داده است. شاهد: `test_golden_offline.py:315–331` و [catalog-mock-probes.json](C:/Lunatech/review_out/dynamics-stage1-20261101/catalog-probe/catalog-mock-probes.json).

**۴-د: دو نسخه در 497 متفاوت و در 6d یکسان‌اند.** نسخهٔ root در 497 شناسه‌های غیرGUID، نبود CustomerIdType و تشخیص نادرست اعداد type به‌عنوان status دارد؛ backend این قسمت‌ها را اصلاح کرده بود. 6d آن‌ها را همگام کرده است. تنها dataset tracked، `backend/golden_dataset.json` است و در 36c→6d تغییر نکرده. fallback جدید در `:600` برای root به backend/golden_dataset.json می‌رود؛ در نسخهٔ backend همان dataset کنار فایل انتخاب می‌شود. خطر دو منبع runner همچنان باقی است.

**۴-هـ: count_id_col اصلاح واقعی محصول است.** 497 در دو count مربوط به Incident، OpportunityId را به کار برده و در count-and-latest متغیر `count_sql` را دیگر تعریف نمی‌کرد. 6d در `incident_sql.py:1502` و `:1647`، IncidentId و نام متغیر درست را استفاده می‌کند. شمارش کلید اصلی غیرnull بدون JOIN، در grain سند است؛ mockهای فعلی به‌تنهایی درستی آن را ثابت نمی‌کنند. نتیجهٔ live/مرجع مستقل برای نسخهٔ فعلی اجرا نشده است.

## ۵. مجوز و شواهد SQL

`owner_runtime.py` و سقف چهار ساعت در `setup_config:139` در 36c→6d تغییر نکرده‌اند؛ TTL چهار ساعت `OwnerSessions:20` و session HTTP چهار ساعت `owner_runtime.py:227` نیز از قبل وجود دارند. session HTTP مجوز SQL نیست. `.env` خوانده یا hash نشد. هیچ تنظیم مجوز در Git در 6d تغییر ندارد.

فقط helper خالص DPAPI از AST فایل `cloud_connection.py:56` برای خواندن انتخابی **فایل مجوز فاقد credential** استفاده شد؛ app/runtime/config loader import نشد و profile/DSN خوانده نشد. تنها expiry، زمان فایل و نتیجهٔ مقایسهٔ scope خارج شدند:

- پایان فعلی ذخیره‌شده: `2026-10-31T10:42:11+00:00` = **`2026-10-31 14:12:11 Asia/Tehran`**؛ منقضی.
- زمان تغییر فایل owner.bin: `2026-10-31T07:14:19.584038Z`؛ این با مقدار قدیمی چت فرق دارد و به معنی تأیید مجدد آن مجوز نیست.
- scope_hash ذخیره‌شده با کاتالوگ 36c تطبیق دارد؛ با 6d و working tree فعلی تطبیق ندارد.
- `build_runtime:173–177` در این وضعیت `APPROVED_CONNECTION_OR_SCOPE_CHANGED` می‌دهد؛ این **استنباط از شرط قطعی کد و مقایسهٔ hash** است، startup برای اثبات آن اجرا نشد. حتی مسیر عمومی launcher نیز اکنون می‌تواند پیش از بالا آمدن در همین شرط متوقف شود.

شاهد: [authorization-audit.json](C:/Lunatech/review_out/dynamics-stage1-20261101/authorization-audit.json).

جست‌وجوی متن `2026-11-07` در تمام ۲۲۲ commit قابل‌دسترسی با `git rev-list --all` و `git grep`، صفر نتیجه داشت. در تمام فایل‌های tracked working tree نیز این تاریخ وجود ندارد چون diff tracked خالی است. untrackedها طبق دستور فقط فهرست شدند. تاریخ در **سند خارج مخزن، خط ۶** وجود دارد؛ budget «۱۱ از ۳۰» نیز ادعای همان سند است، نه شمارنده/مجوز امن. شاهد جست‌وجو: [date-search-all-commits.json](C:/Lunatech/review_out/dynamics-stage1-20261101/date-search-all-commits.json).

| شاهد اجرای زنده پس از ثبت 36c | زمان / حساب / هدف / نتیجه | نتیجهٔ ممیزی |
|---|---|---|
| private/live-verified-release.json | فایل در 2026-10-30 20:43:22Z ثبت شده؛ source=36c؛ readonly_verified=true؛ هویت حساب و زمان تک‌تک SQLها در این artifact نیست؛ هدف زنجیرهٔ تیکت normal/SSE | شاهد تاریخی منتخب معتبر با محدودیت بخش ۱۱؛ برای 497/6d یا زمان فعلی قابل تعمیم نیست |
| smoke روی AnnotationBase با reader در سند خارجی:257 به بعد | حساب/هدف/خروجی به صورت متن گزارش شده؛ timestamp و trace اجرایی مستقل همان درخواست در شواهد بررسی‌شده یافت نشد | **اجرای زنده تأیید نشد**؛ نوشتهٔ سند و وجود script اثبات اجرا نیست |
| smoke روی QuoteBase با حساب توسعه در همان سند | account و count در سند ادعا شده، بدون trace مستقل قابل انتساب به commit و مجوز | **اجرای زنده تأیید نشد**؛ یک count آمادگی Quote/Order/Invoice chat را ثابت نمی‌کند |
| ادعای ۱۱ query از ۳۰ | ledger زمان‌دار شامل تلاش ناموفق/lookup/reference موجود در شواهد بررسی‌شده نیست | مصرف یا باقی‌ماندهٔ بودجه احراز نشد |

metrics.jsonl فایل owner-pilot آخرین تغییر مشاهده‌شده در 2026-10-30 16:01:56Z داشت؛ به‌عنوان log تازهٔ 497/6d پذیرفته نشد. محتوای واقعی CRM و خروجی smoke در گزارش حاضر تکرار نشده است. این بررسی ادعا نمی‌کند هیچ query دیگری رخ نداده؛ فقط شاهد کافی آن مشاهده نشده است.

## ۶. auth و launcher

در `owner_session.py:104–114` علاوه بر Host، **peer واقعی ASGI** کنترل می‌شود: 127.0.0.1، ::1 و IPv4-mapped loopback؛ headerهای Forwarded/X-Forwarded-* رد می‌شوند. `run_owner_pilot.py:65` نیز `proxy_headers=False` و bind فقط IPv4 loopback دارد. Hostهای معتبر فقط 127.0.0.1:port و localhost:port هستند؛ `[::1]:port` معتبر نشده و listener روی IPv6 bind نمی‌شود.

Origin در `:115–120` هنوز allowlist محلی و برای non-GET اجباری است؛ Sec-Fetch-Site cross-site رد می‌شود. مجموعهٔ Origin نسبت به baseline به localhost گسترش یافته و به Host همان request تطبیق داده نمی‌شود؛ پس پذیرش دو alias محلی، معادل الزام دقیق تک-origin قبلی نیست. `HttpOnly`، `SameSite=strict`، cookie host-only و no-store در `:165`/`:142` حفظ شده‌اند؛ Secure=False مربوط به HTTP loopback قبلی است، تغییر تازه نیست.

| آزمون تازهٔ test_local_auth_experience.py | آنچه assert می‌کند | آنچه اثبات نمی‌کند |
|---|---|---|
| :63 lifecycle | bootstrap یک‌بارمصرف، cookie موجود، status با cookie، logout و لغو نشست | HttpOnly/SameSite، peer غیرمحلی، origin نامعتبر یا مرورگر refresh واقعی |
| :94 expiry | clock کنترل‌شده؛ bootstrap پس از ۹۵ ثانیه رد؛ session پس از expiry فاقد احراز | انقضای SQL زنده یا رفتار browser cookie |
| :131 localhost | ready و bootstrap با Host/Origin localhost و peer مصنوعی 127.0.0.1 | اتصال IPv6 واقعی یا ::1، invalid origin، CORS/CSRF مرورگر |

suite قدیمی `test_sql_agent_local_owner_session.py` در اجرای تازه ۱۴/۱۴ پاس شد؛ `:167` Host/Origin/forwarded/CSRF، `:195` peer غیرمحلی و `:153` cookie flags را کنترل می‌کند. این منفی‌ها coverage را بهتر می‌کنند، اما همچنان in-process TestClient هستند. سناریوی refresh مرورگر و readiness واقعی نسخهٔ فعلی NOT RUN است.

مسیر canonical پیشنهادی مالک: `launcher.bat → backend/.venv/Scripts/python.exe -B backend/run_owner_pilot.py → http://127.0.0.1:18001`، bootstrap عادی یک‌بارمصرف. خود run_owner_pilot همان runtime owner است. ولی `start_local.bat → scripts/start_local.ps1` مسیر متفاوتِ 8000/5173 و workerهای دیگری دارد؛ همهٔ launcherها به یک runtime نمی‌رسند. fallback launcher.bat در نبود فایل owner به این مسیر دیگر می‌رود. یک launcher قطعی باید در مرحلهٔ ۲ انتخاب/یکپارچه شود؛ اکنون هیچ‌کدام اجرا نشدند.

## ۷. مسیر فعلی چت و سیاست داده

- ورودی normal و SSE در `backend/app/api/chat.py:284` و `:421`، principal و مالکیت conversation را سمت سرور می‌بندند؛ history ارسالی client مرجع نیست (`:324`). normal به ask و SSE به stream_ask می‌رود.
- SessionStore در `chat_service.py:1691`، bind در `:1728` و commit مبتنی بر version در `:1908` است. `conversation_flow.py:76` plan مشترک را می‌سازد؛ TTL نوبتی و زمان ۹۰۰ ثانیه برای SQL/reference برقرارند.
- owner runtime، `OwnerProviderFactory(...conversational=True)` را در `owner_runtime.py:216` نصب می‌کند. `chat_service.py:3395` پیش از ابزار، prepare/admit/resolve مشترک را اجرا می‌کند؛ مدل tokens معنایی و context بدون مقدار رکورد می‌بیند (`conversational_agent.py:54`). schema و enum پاسخ همچنان بسته‌اند.
- deterministic/prepared tools در personal SQL path، snapshot را حمل می‌کنند؛ `CatalogIncidentSqlService._execute` در `executor.py:433` مجوز، validator و admission policy را دوباره بررسی می‌کند. درخواست‌های سازگار با incident_natural از query پارامتری و semantics proof استفاده می‌کنند. legacy golden عمدتاً همین مسیر نصب‌شدهٔ owner را طی نمی‌کند.
- fallback SQL Agent در `sql_agent/agent.py:730`، parse_request، generation، validate_and_bound، اجرای محدود و حداکثر یک correction را دارد؛ SQL/permission/security rejection مجوز repair نامحدود نیست. تولید history_text='ندارد' در `:221` و guardهای provider در owner_provider مانع تعمیم history خام در owner هستند.
- پاسخ‌های SQL formatter محلی دارند؛ policy B رکورد را محلی خلاصه و راهنمای عمومی را صریح برچسب‌گذاری می‌کند. public conversation فقط window عمومی مجاز را می‌برد؛ نگهداری note در state/history مجوز ارسال آن به provider نیست. مسیر note تازه، آزمون sentinel سرتاسریِ installed owner ندارد و نیازمند آن است.
- RAG/Hybrid در فایل‌های قدیمی chat_service/container باقی است، ولی owner runtime در `owner_runtime.py:203` برای pipelineهای فایل/RAG unavailable می‌گذارد؛ owner session فایل، history و image ورودی را رد می‌کند. این دور توسعه یا پذیرش RAG انجام نشد؛ مسیر 8000 با owner 18001 یکی فرض نشود.

**اختلاف gateها، مشاهدهٔ آفلاین:** semantic store پس از apply، منابع incident/account/contact/stringmap/systemuser/opportunity/lead را نگه می‌دارد ولی annotation را حذف می‌کند و `chat_entities=('incident',)` می‌گذارد (`semantic_catalog.py:193–197`). برای درخواست‌های مستقل Opportunity و Lead، contract ارسالی به Agent فقط schema incident دارد؛ برای «آخرین یادداشتش چیست؟» بدون زمینه، local route=CLARIFY و vocabulary note در schema عملیات وجود ندارد. این probe بی‌زمینه به‌تنهایی تمام حالت‌های note با current را ثابت نمی‌کند؛ ولی حذف annotation و قرارداد بستهٔ mode/operation، عدم اتصال انتهابه‌انتهای ادعاشده را نشان می‌دهد. شاهد [catalog probe](C:/Lunatech/review_out/dynamics-stage1-20261101/catalog-probe/catalog-mock-probes.json). اجرای واقعی روی نسخهٔ فعلی انجام نشد.

## ۸. مصرف کاتالوگ، روابط و GQ-01 تا GQ-25

`catalog.py:26` schema_catalog.json را تعیین می‌کند؛ `load_catalog:214` با تغییر content دوباره بارگذاری می‌کند؛ `get_active_sources:149` سقف tables/columns، config انتخاب منابع، ستون‌های اتصال و polymorphic type را اعمال می‌کند. `ActiveSourcesSnapshot:100` فقط pilot_enabled را نگه می‌دارد. validator همان snapshot را در `validator.py:519` و graph JOIN را در `:158` مصرف می‌کند؛ agent در `agent.py:803` snapshot را می‌گیرد و به generation/repair می‌برد. question_router.py روتر زبانی است؛ تمام ۲۵ سؤال را خودش با DB پاسخ نمی‌دهد. prepared executor نیز snapshot همان درخواست را مصرف می‌کند.

در HEAD: **۹ table در سقف اجرایی پایه**، ۱۰ pending entity (با overlap با metadata)، و ۲۲ metadata_only entity وجود دارند. ۹ table و ستون‌های اجرایی نسبت به baseline تغییر نکرده‌اند. پس عدد ۱۶ در سند را نباید شمار موجودیت فعال فرض کرد. Quote/quotedetail/salesorder/salesorderdetail/invoice/invoicedetail/opportunityproduct/product/transactioncurrency disabled/pending هستند؛ contract هم pending قدیمی است. metadata_only دسترسی داده نمی‌سازد.

| رابطهٔ تازه | شاهد metadata موجود | وضعیت اجرایی/ابهام |
|---|---|---|
| opportunity_lead | CRM relationship و SQL FK opportunity_originating_lead | OriginatingLeadId در ستون‌های فعال Opportunity نیست؛ edge در انتخاب فعال حذف می‌شود |
| lead_qualifying_opportunity | CRM و SQL FK هم‌نام، از جمله schema_catalog.json:2171 و :21508 | ستون‌ها در سقف‌اند؛ اجازهٔ کسب‌وکاری انتشار و مسیر owner باید جدا بررسی شود |
| annotation_object_opportunity / annotation_object_lead | Opportunity_Annotation / Lead_Annotation در metadata برنامه | typeهای 3/4 در تعریف edge آمده؛ semantic store منبع annotation را حذف می‌کند |
| ۹ edge زنجیرهٔ Quote/Order/Invoice و OpportunityProduct | تمام ۹ مورد در relationships metadata_only شاهد دارند؛ نام registry گاهی با Name واقعی فرق دارد | pilot_enabled=false و endpointها pending؛ query فعال نیستند |

شاهد دقیق هر ۱۳ edge، نام witness و وجود ستون در سقف: [relationship-witnesses.json](C:/Lunatech/review_out/dynamics-stage1-20261101/relationship-witnesses.json). witnessهای ذخیره‌شده قدیمی‌اند؛ freshness و permission فعلی محیط از آن‌ها استنباط نشده. کد OTC ثابت را فقط وقتی metadata همان سازمان شاهد دارد معتبر بدانید. fallback جدید `get_ticket_annotations` در executor:491 روی ObjectId=IncidentId JOIN می‌کند ولی ObjectTypeCode=112 را نمی‌افزاید؛ validator polymorphic می‌تواند آن را رد کند. validator برای سبزشدن این مسیر نباید ضعیف شود.

تمام موارد جدول بعد **`pending_owner_approval`** هستند. «چت اثبات‌نشده» یعنی تست فعلی از ChatService/API عبور نمی‌کند؛ به معنی اثبات خرابی تمام آن قابلیت‌ها نیست.

| GQ | دامنه | شاهد واقعی در suite ۲۵تایی | دستهٔ قابل اتکا / وضعیت |
|---|---|---|---|
| 01 | تعداد کل Opportunity | router + count tool با Mock؛ COUNT_BIG و نبود JOIN | unit ابزار؛ پاسخ چت اثبات‌نشده؛ pending_owner_approval |
| 02 | Opportunity برنده | router وضعیت 3 + count tool با Mock | unit ابزار؛ چت اثبات‌نشده؛ pending_owner_approval |
| 03 | Opportunity باز | router و کدهای [1,2] | router فقط؛ چت اثبات‌نشده؛ pending_owner_approval |
| 04 | Opportunity درجریان | router و [1] | router فقط؛ چت اثبات‌نشده؛ pending_owner_approval |
| 05 | Opportunity معلق | router و [2] | router فقط؛ چت اثبات‌نشده؛ pending_owner_approval |
| 06 | تعداد Lead | router + ابزار Mock | unit ابزار؛ چت اثبات‌نشده؛ pending_owner_approval |
| 07 | Lead جدید | router و [1] | router فقط؛ چت اثبات‌نشده؛ pending_owner_approval |
| 08 | Lead qualified | router و [3] | router فقط؛ چت اثبات‌نشده؛ pending_owner_approval |
| 09 | Lead مشتری | فقط route و پارامتر نام در router | SQL/params مشتری assert نشده؛ pending_owner_approval |
| 10 | تعداد Quote | disabled و runtime_status در pending؛ mapping exception | guard عدم پشتیبانی در سطح ابزار، نه پاسخ چت؛ pending_owner_approval |
| 11 | Quote draft | وجود key و object_type/attribute در optionset | فقط قرارداد کاتالوگ؛ خود کد draft assert نشده؛ pending_owner_approval |
| 12 | SalesOrder | OTCهای order/detail | فقط قرارداد کاتالوگ؛ pending_owner_approval |
| 13 | Invoice financial grain | وجود سه ستون در pending invoice | فقط قرارداد کاتالوگ؛ نه محاسبهٔ مالی یا grain؛ pending_owner_approval |
| 14 | Invoice paid | وجود invoice_state و object_type | فقط قرارداد کاتالوگ؛ cash collected ثابت نشده؛ pending_owner_approval |
| 15 | ایجاد Invoice | route=WRITE_REFUSAL | guard روتر؛ executor صفر در کل chat assert نشده؛ pending_owner_approval |
| 16 | تعداد Incident | router + count tool Mock | unit ابزار؛ پاسخ چت اثبات‌نشده؛ pending_owner_approval |
| 17 | Incident فعال | StringMap و count پاسخ Mock | unit ابزار؛ SQL/params کامل وضعیت assert نشده؛ pending_owner_approval |
| 18 | Incident resolved | وجود incident_state | فقط قرارداد کاتالوگ؛ pending_owner_approval |
| 19 | Incident مشتری | route یکی از سه گزینه | router فقط؛ scope SQL ثابت نشده؛ pending_owner_approval |
| 20 | شماره دقیق تیکت | route و regex شماره | router فقط؛ lookup چت اثبات‌نشده؛ pending_owner_approval |
| 21 | OpportunityProduct fan-out | وجود relation و cardinality | فقط قرارداد کاتالوگ؛ چندبارشماری محاسبه نشده؛ pending_owner_approval |
| 22 | مشتری چندنوعی | CustomerIdType و mapping 1/2 | فقط قرارداد کاتالوگ؛ pending_owner_approval |
| 23 | SalesOrder→Quote | وجود edge و ستون‌هایش | فقط قرارداد کاتالوگ؛ pending_owner_approval |
| 24 | آخرین annotation | ابزار مستقیم Mock؛ TOP1/order/IsDocument | unit ابزار، نه current-record chat؛ pending_owner_approval |
| 25 | «آخرین یادداشتش» | route followup و intent=notes | router فقط؛ نگاشت current و SQL اجرا نشده؛ pending_owner_approval |

## ۹. خطاهای سند خارج مخزن؛ بدون تغییر سند

سند بررسی‌شده: `C:/Users/Administrator/.gemini/antigravity/brain/e9f2b8fd-b6ea-4e0c-8b3d-5b75f4639edf/SALES_TICKET_SEMANTIC_CATALOG_20261031.md`.

| محل سند | مشکل | اصلاح پیشنهادی بعد از تأیید |
|---|---|---|
| :6–7 | مجوز تا 11-07 و budget ۱۱/۳۰ با فایل امن و سقف سازوکار سازگار نیست | expiry واقعی، منشأ اجازه و ledger query شامل failure؛ صفر ادعای بودجهٔ ذخیره‌شده بدون شاهد |
| :5، جدول readiness، :257 به بعد | contract25/25 و یک count به آمادگی chat/live تعمیم یافته‌اند؛ ادعای دو smoke از اجرای واقعی مستقل قابل احراز نیست | سطوح catalog/router/tool/service/HTTP/SSE/browser/live جدا |
| جدول موجودیت‌ها و :294 | metadata_only/pending به قابلیت آماده یا کشف ۱۰۰٪ تبدیل شده | هر مرحلهٔ metadata، allowlist، DB permission و chat activation جدا ثبت شود |
| :182 | ExchangeRate=1 یا حضور IRR به‌تنهایی شاهد رسمی ارز پایهٔ سازمان نیست | تأیید سازمان/metadata معتبر Organization.BaseCurrency؛ فعلاً unknown |
| :185–193 | استفادهٔ همیشگی *_Base به «مبنای رسمی درآمد» و مبلغ Invoice به recognized revenue یا cash collected تبدیل شده | تعریف شاخص با تصمیم مالک؛ مبلغ سند، وصول و تحقق درآمد جدا؛ receipt source هنوز تأیید نشده |
| :193 | Invoice StateCode=2 به مبلغ وصول‌شده تعبیر شده | یک label وضعیت، ledger پرداخت/مانده نیست؛ محاسبهٔ وصول بدون منبع معتبر انجام نشود |
| جدول OTC و codeهای ثابت | بعضی شاهدهای tenant در metadata ذخیره‌شده موجودند، ولی سند provenance/freshness هرکدام را نشان نمی‌دهد | mapping هر OTC به evidence همان سازمان، نه فرض عمومی؛ چیزی که شاهد ندارد unverified |
| :206، :212 | IsDocument=0 به جلوگیری از خواندن binary تعبیر شده | DocumentBody اصلاً در projection نیست؛ حذف IsDocument=1، متن یادداشتی را هم که پیوست دارد حذف می‌کند و تعریف «آخرین» را تغییر می‌دهد |
| :315–323 | پیشنهاد GRANT روی ۹ Base table برای فعال‌سازی | خارج این مأموریت؛ SELECT مستقیم Base، ACL رکورد/فیلد Dynamics را اجرا نمی‌کند؛ حتی یک view معمولی الزاماً filtered-security نیست |
| محل سند خارج Git | نسخه/تغییرات/ارجاع‌ها در پروژه قابل بازبینی مشترک نیستند | فقط نسخهٔ پالایش‌شده پس از مرحلهٔ ۲ به docs منتقل شود؛ اصل فعلاً دست‌نخورده |

Filtered view می‌تواند گزینهٔ طراحی با رفتار هویت CRM باشد؛ دسترسی حساب SQL به آن باید جدا ارزیابی شود. صرف تغییر نام جدول یا اعطای SELECT، مسئلهٔ ACL را حل نمی‌کند. هیچ GRANT، ارتقای runtime به حساب توسعه یا فعال‌سازی pending پیشنهاد اجرایی این گزارش نیست.

## ۱۰. اسکریپت‌های موقت و artifactها

جدول تک‌مسیر با ۳۸۴۱ ردیف در [temporary-artifact-inventory.csv](C:/Lunatech/review_out/dynamics-stage1-20261101/temporary-artifact-inventory.csv) است: ۳۰۴۰ path تغییرکردهٔ tracked، ۹ untracked و ۷۹۲ فایل بیرون Git در پوشهٔ ایجنت دیگر، شامل نسخه‌ها/metadataهای همراه. این شمار فایل است، نه شمار اسکریپت. در scratch بیرونی ۲۵ فایل .py در سطح اول دیده شد. همه فقط نگهداری شدند.

| مسیر / گروه | tracked / ورود به commit | credential/token یا دادهٔ مشتری | پیشنهاد |
|---|---|---|---|
| artifacts/*، ۳۰۰۷ path | در 497 وارد Git؛ در HEAD حاضر؛ جزء patch 6d نیست | اسکن محدود token شکل‌دار در متن کاندید نداد؛ نبود secret یا واقعی‌نبودن کل داده اثبات نمی‌شود؛ field/ticket marker در بعضی فایل‌ها هست | provenance و داده جدا بررسی؛ artifact تاریخی پذیرش فعلی نیست؛ حذف نشد |
| ۱۲ فایل .py زیر artifacts | snapshotهای source/test و helperهای run_checks، inspect_q096، inspect_reports؛ tracked از 497 | اجرای خودکار نشد؛ دادهٔ embedded تأیید نشده؛ اسکن محدود credential literal کاندید نداد | از runtime/discovery تست جدا بمانند؛ پاک‌سازی بعد از تصمیم مالک |
| ریشه/chat_service.py و incident_sql.py | snapshotهای قدیمی tracked در 497؛ جزء 6d نیستند | source کپی‌شده؛ marker داده هست ولی واقعی‌بودن داده اثبات نشده | import canonical فقط backend/app؛ قرنطینه در مرحلهٔ ۲، بدون حذف فعلی |
| resolve_output.txt، routing_output.txt، temp_today.txt | tracked در 497؛ جزء patch 6d نیستند | خروجی/تاریخ تاریخی؛ اسکن محدود secret کاندید نداد | نگهداری برای provenance، نه شاهد تازه |
| scratch/apply_sql_fixes.py | untracked، در هیچ‌کدام از commitهای هدف نیست | محتوا طبق دستور خوانده نشد؛ UNKNOWN | اجرا/حذف نشود |
| scratch/fix_incident_sql.py | همان | UNKNOWN | همان |
| scratch/fix_offline_mock.py | همان | UNKNOWN | همان |
| scratch/patch_c29.py | همان | UNKNOWN | همان |
| scratch/patch_filter_cov.py | همان | UNKNOWN | همان |
| scratch/patch_local_auth.py | همان | UNKNOWN | همان |
| scratch/sync_dataset_path.py | همان | UNKNOWN | همان |
| scratch/trace_c28.py | همان | UNKNOWN | همان |
| scratch/trace_c29.py | همان | UNKNOWN | همان |
| .gemini/.../scratch/update_*, patch_*, fix_*, inspect_*, apply_*, discover_*, live_*, test_connections.py و test_live_smoke.py | خارج repository؛ commit نشده در 6d | محتوا/اجرای script به‌عنوان شاهد پذیرفته نشد؛ secret/data UNKNOWN | private بماند؛ هیچ اجرای خودکار یا انتقال به Git |
| sales_details.json، discovery_results.json، catalog_parsed*.txt و نسخه‌های همراه گزارش بیرونی | خارج Git، نام‌ها در CSV ثبت‌اند | content/data این گروه بررسی نشده | بدون پالایش وارد Git یا گزارش نشوند |

«کاندید پیدا نشد» فقط نتیجهٔ regex محدود روی فایل‌های tracked تغییرکرده است، تضمین secret-free نیست. untrackedها و scratch بیرونی content scan نشدند. هیچ‌یک از فایل‌های موقت و artifactهای موجودِ فهرست‌شده حذف، بازنویسی یا اجرا نشد؛ helperهای تازهٔ همین بازبینی فقط در پوشهٔ خروجی اجرا شدند.

## ۱۱. وضعیت واقعی SSE قبلی

artifact موجود [live-verified-release.json](C:/LunatechBackup/sql-agent-live-20261027-114535/final-owner-20261030/live-verified-release.json) برخلاف checkpoint درحال اجرا، **status=complete** دارد و source آن `36c7c20` است. ۲۸ مشاهده شامل هر ۹ turn، بررسی first پس از sort و دو variant برای هرکدام از سؤال‌های ۸ و ۹ در normal/SSE ثبت شده است؛ در هر mode، ۱۱ accept و ۳ correct_clarification. محدودیت پاسخ‌دهندهٔ تیکت به شمارش ساختگی تبدیل نشده است.

- برای ۱۴ مشاهدهٔ SSE، terminal_once/history_once/state_committed=true؛ normal و SSE sessionهای مستقل دارند و normal_state_unchanged_by_sse=true ثبت است.
- ۴۲ reference read مستقل و ۳۶ تماس مدل واقعی در summary آمده؛ payload audit و finish=stop و source_unchanged=true ثبت‌اند.
- primary=20 و lookup=0 در summary فقط مجموع caseهای ثبت‌شده است؛ queryهای seed context در این primary total منظور نشده‌اند. از آن **تعداد کل SQL اجراشده** ساخته نمی‌شود.
- browser_proof=false است؛ شاهد API/HTTP SSE، آزمون مرورگر نیست. تحویل نهایی سرویس همان نسخه اثبات نشده؛ `live-handoff.json` و `docs/SQL_AGENT_OWNER_LIVE_FINAL_20261031.md` در محل مورد انتظار مشاهده نشدند.
- این artifact مربوط به مجوز و داده و source تاریخی است؛ نتیجه به 497/6d، current grant، service روی 8000 یا قابلیت note/sales تازه تعمیم ندارد. این دور هیچ live جدیدی برای تکمیل آن اجرا نشد.

## ۱۲. برنامهٔ مرحلهٔ ۲ و مجوز پیشنهادی

**اکنون توقف؛ هیچ بند این بخش اجرا نشده است.** طبق بند ۳ فایل مأموریت جدید، ادامهٔ اصلاح و live فقط بعد از تأیید مالک است.

1. از 6d روی branch جدا با prefix `codex/` ادامه؛ حفظ P3-X، count_id_col، formatter و auth قابل‌حفظ. حذف عمومی guard وضعیت به‌صورت موضعی بازگردانده شود؛ محصول باید open predicate واقعی را همراه customer/type/date/order/limit حمل کند. اصلاح محصول و اصلاح mock دو commit جدا باشند.
2. runner canonical واحد و fixture صفر واقعی؛ mock باید ستون ناموجود/SQL unsupported را رد کند. یک سند چندحالت با open/closed/null، scope مشتری و failed resolver، SQL/params را اثبات کند؛ assertion متن جای آن را نگیرد. guard و validator ضعیف نشوند.
3. قابلیت فعلی Opportunity/Lead/note با plan مشترک، snapshot، current record و policy B هماهنگ شود؛ هیچ pending فروش فعال نشود. annotation با gate قبلی و discriminator درست بررسی شود؛ «بدون یادداشت» از error/permission جدا بماند؛ query count از مرز اجرا اندازه‌گیری شود. payload sentinel شامل history/repair در هر دو mode بررسی شود.
4. چهار suite اصلی، auth جدید و منفی‌های قدیمی؛ هر شکست بدون حذف assertion اصلاح شود. یک launcher قطعی انتخاب شود. بخش مالی و readiness سند پالایش و نسخهٔ قابل‌ردیابی به docs منتقل شود؛ اصل بیرونی بی‌اجازه حذف نشود.
5. سپس پذیرش normal، HTTP SSE و مرورگر واقعی: تعداد/فهرست تیکت مشتری → فقط بازها → sort → ردیف دوم → آخرین note → سؤال Opportunity → refresh. unit/service/HTTP/SSE/browser/liveSQL/liveModel جدا ثبت؛ دادهٔ واقعی یا token وارد artifact/Git نشود. fresh catalog/permission admission و reference مستقل در همان دامنه لازم است. توقف یا timeout شکست محسوب می‌شود، نه empty result.

پیشنهاد **مجوز محدود زندهٔ مرحلهٔ ۲**، نیازمند تأیید تازه و مستقل از اجازهٔ منقضی:

- حساب runtime پیشنهادی همان `lunatech_local_reader` روی `LunaGroup_MSCRM`؛ نام حساب از قرارداد/سند قبلی است و هویت واقعی اتصال جاری در preflight مجاز باید دوباره احراز شود. credential/DSN تغییر نکند؛ حساب توسعه `LunaTech` مجاز نیست.
- فقط SELECT در ستون‌های قبلاً مجاز منابع Incident، Account، Contact، SystemUser، StringMapBase، OpportunityBase، LeadBase و AnnotationBase؛ ActivityPointerBase فقط اگر اثبات سناریوی فعلی لازم باشد و قبلاً در همان grant باشد. نه ستون جدید، نه Base جدید، نه Quote/Order/Invoice یا pending دیگر، نه GRANT/DDL/DML.
- حداکثر **۶۰ تلاش SQL** شامل preflight، permission/identity check، metadata ضروری، lookup، query محصول، query مرجع و تمام تلاش‌های ناموفق؛ سقف مشترک، نه ۶۰ query موفق. شمارش پیش از ارسال؛ با رسیدن به سقف یا deadline توقف، بدون افزایش خودکار.
- بازهٔ پیشنهادی: از تأیید و ثبت صریح تازه تا **`2026-11-01T18:30:00+03:30` (Asia/Tehran)**، و در هر حال حداکثر چهار ساعت از ثبت. اگر تأیید پس از این زمان برسد، این بازه قابل استفاده نیست و زمان تازه باید صریح تعیین شود. provider موجود فقط در policy قبلیِ payload حداقلی؛ بدون محتوای CRM به مدل خارجی.
- fingerprint ناسازگار فعلی یک blocker مستقل است. ابتدا diff کاتالوگ و سقف همان منابع بررسی و روش ثبت امن pin با تأیید مالک مشخص شود؛ نه دستکاری خام owner.bin، نه حذف کنترل fingerprint، نه تبدیل یک مجوز قدیمی به scope تازه. این گزارش مجوز تغییر pin یا گسترش دامنه ایجاد نمی‌کند.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| Git/ancestry، baseline واقعی، دو runner، suiteهای منتخب، SQL/params مصنوعی، auth، catalog witness و artifact SSE بررسی شد | اصلاح Case28، fixture، gateهای note/sales فعلی، launcher و سند؛ پذیرش لایه‌به‌لایهٔ نسخهٔ تازه | توقف صریح مرحلهٔ ۱؛ SQL منقضی و scope pin متفاوت؛ live مدل/مرورگر این دور مجاز نبود | تأیید مالک برای مرحلهٔ ۲ و در صورت انتخاب live، تأیید مجوز محدود فوق یا بازهٔ تازه |

این مرحله هیچ فایل مخزن یا سند موجود را اصلاح نکرد؛ commit جدیدی ندارد. یافته‌های قطعی، استنباط کد و موارد NOT RUN در متن جدا نگه داشته شدند.

