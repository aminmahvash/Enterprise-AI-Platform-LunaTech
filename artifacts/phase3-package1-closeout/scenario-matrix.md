# ماتریس سناریوها و ارزیابی تشخیصی بستهٔ ۱ (Phase 3 Package 1 Closeout)

این سند مرجع تشخیصی سناریوهای آزمون، جدول تطبیق حساب‌های تفکیکی کلیه Assertionها، دفتر جامع نقایص محصول (D1..D4)، و ارزیابی شواهد مرزبندی بستهٔ ۱ را ارائه می‌دهد.

---

## ۱. جدول تطبیق حساب‌های تفکیکی Assertionها (Accounts Reconciliation)

جدول زیر کلیه ارزیابی‌های Assertionها را در هر دو مجموعهٔ رگرسیون و پذیرش با تفکیک دقیق نتیجه، انتظارات، و انتساب به شناسهٔ نقص مستند می‌کند:

| assertion_id | suite | case / test | turn | expected | actual | result | D# |
| :--- | :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| `guard_blocks_record` | regression | test_offline_guard | - | `blocked=True, recorded=1` | `blocked=True, recorded=1` | **PASS** | - |
| `guard_swallowed_exc` | regression | test_offline_guard | - | `recorded=1 in attempts` | `recorded=1 in attempts` | **PASS** | - |
| `guard_cleanup_ident` | regression | test_offline_guard | - | `identity restored` | `identity restored` | **PASS** | - |
| `guard_dotenv_block` | regression | test_offline_guard | - | `env blocked / fake loaded` | `env blocked / fake loaded` | **PASS** | - |
| `guard_check_sens` | regression | test_offline_guard | - | `exit=1, witness logged` | `exit=1, witness logged` | **PASS** | `[tautological]` |
| `guard_check_true_sens` | regression | test_offline_guard | - | `exit=1, witness logged` | `exit=1, witness logged` | **PASS** | `[tautological]` |
| `router_reg_39_checks` | regression | test_router_fixes (39 tests) | - | ۳۹ آزمون بدون خطا (`failures=0`) | `failures=0` | **PASS** | - |
| `golden_reg_29_cases` | regression | test_golden_offline (29 cases) | ۳۵ نوبت | ۲۹ کیس موفق (`failures=0`) | ۲۹ کیس پاس شد (`exit_code=0`) | **PASS** | - |
| `resolver_single_cand_len` | acceptance | test_resolver_single_irrelevant_candidate | - | `len(candidates) == 1` | `1` | **PASS** | - |
| `resolver_single_cand_name` | acceptance | test_resolver_single_irrelevant_candidate | - | `name == 'شرکت مهندسی کاوشگران بی‌ربط'` | `'شرکت مهندسی کاوشگران بی‌ربط'` | **PASS** | - |
| `resolver_single_cand_reject` | acceptance | test_resolver_single_irrelevant_candidate | - | `status in ('none', 'ambiguous') & account is None` | `status='unique', account='شرکت مهندسی کاوشگران بی‌ربط'` | **FAIL** | **D4** |
| `inp1_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp2_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == SQL_AGENT` | `COMPANY_360` | **FAIL** | **D4** |
| `inp3_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp4_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp5_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp6_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp7_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp8_route` | acceptance | test_router_single_irrelevant_candidate | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `stream_parity_check` | acceptance | test_stream_ask_context_parity | - | `parity ask vs stream_ask` | `parity confirmed` | **PASS** | - |
| `28_turn1_route` | acceptance | golden_dataset / Case 28 | ۱ | `INCIDENT_CUSTOMER_SQL` | `INCIDENT_CUSTOMER_SQL` | **PASS** | - |
| `28_turn1_contains` | acceptance | golden_dataset / Case 28 | ۱ | `answer_contains ['نیرو فراب']` | شامل «نیرو فراب» | **PASS** | - |
| `28_turn1_not_contains` | acceptance | golden_dataset / Case 28 | ۱ | `answer_not_contains ['پیدا نشد']` | فاقد «پیدا نشد» | **PASS** | - |
| `28_turn2_route` | acceptance | golden_dataset / Case 28 | ۲ | `INCIDENT_CUSTOMER_SQL` | `CLARIFY` | **FAIL** | **D1** |
| `28_turn2_contains` | acceptance | golden_dataset / Case 28 | ۲ | `answer_contains ['نیرو فراب']` | متن درخواست شفاف‌سازی | **FAIL** | **D1** |
| `29_turn1_route` | acceptance | golden_dataset / Case 29 | ۱ | `INCIDENT_OWNER_SQL` | `INCIDENT_OWNER_SQL` | **PASS** | - |
| `29_turn1_contains` | acceptance | golden_dataset / Case 29 | ۱ | `answer_contains ['نیرو فراب']` | شامل «نیرو فراب» | **PASS** | - |
| `29_turn1_count_gt` | acceptance | golden_dataset / Case 29 | ۱ | `meta_total_count_gt > 0` | `count > 0` | **PASS** | - |
| `29_turn2_route` | acceptance | golden_dataset / Case 29 | ۲ | `INCIDENT_CUSTOMER_SQL` | `SQL_AGENT` | **FAIL** | **D2** |
| `29_turn2_contains` | acceptance | golden_dataset / Case 29 | ۲ | `answer_contains ['نیرو فراب']` | پاسخ پیش‌فرض Agent | **FAIL** | **D2** |
| `29a_no_leak_cust` | acceptance | golden_dataset / Case 29 | ۳ | `answer_not_contains ['نیرو فراب']` | فاقد «نیرو فراب» | **PASS** (raw)* | - |
| `29a_no_leak_cas` | acceptance | golden_dataset / Case 29 | ۳ | `answer_not_contains ['CAS-']` | فاقد رکوردهای تیکت | **PASS** (raw)* | - |
| `29b_route_clarify` | acceptance | golden_dataset / Case 29 | ۳ | `CLARIFY` | `SQL_AGENT` | **FAIL** | **D3** |

*\*تذکر الزامی پیرامون ۲۹a:* اگرچه در داده‌های متنی نوبت ۳ هیچ نام یا رکوردی از مشتری A نشت نکرده است، اما چون کنترل مثبت در نوبت ۲ شکست خورده، وضعیت حقوقی این سناریو به صورت قطعی **«استقلال اثبات‌نشده به علت شکست کنترل مثبت»** ثبت می‌شود.

---

## ۲. دفتر جامع نقایص مستقل محصول (Product Defect Ledger D1..D4)

این بخش نقایص ریشه‌ای کشف‌شده در کد پروداکشن را که ورودی‌های پیشنهادی بستهٔ ۲ می‌باشند ثبت می‌کند:

### نقص اول: D1
- **شناسه:** `D1`
- **خاستگاه:** `Pre-existing`
- **وضعیت اعتبارسنجی:** `confirmed`
- **عنوان:** از دست رفتن کانتکست در فیلتر وضعیت تیکت («فقط بازها» پس از نمایش تیکت‌های مشتری)
- **شاهد و بازتولید:** گلدن کیس ۲۸ نوبت ۲ (`route=CLARIFY` به جای `INCIDENT_CUSTOMER_SQL`)
- **موقعیت دقیق در کد:**
  - [`backend/app/services/question_router.py:1345`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/app/services/question_router.py#L1345) در تابع `is_slot_fragment` عباراتی نظیر «فقط بازها» را به عنوان اسلات معتبر تشخیص نمی‌دهد.
  - [`backend/app/services/chat_service.py:575`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/app/services/chat_service.py#L575) کانتکست سشن بازیابی‌نشده و پاسخ به ابهام سوق داده می‌شود.
- **تأثیر بر محصول:** کاربر بعد از دیدن لیست تیکت‌های مشتری نمی‌تواند با عبارت طبیعی «فقط بازها» آن‌ها را فیلتر کند.
- **محدوده اصلاح پیشنهادی برای بستهٔ ۲:** اصلاح تشخیص اسلات‌های وضعیت‌محور و اتصال آن به آخرین موجودیت مشتری فعال در سشن.

### نقص دوم: D2
- **شناسه:** `D2`
- **خاستگاه:** `Pre-existing`
- **وضعیت اعتبارسنجی:** `hypothesis`
- **عنوان:** عدم ذخیره رکوردهای تیکت پس از شمارش موجودیت مشتری در `last_count`
- **شاهد و بازتولید:** گلدن کیس ۲۹ نوبت ۲ (`route=SQL_AGENT` به جای `INCIDENT_CUSTOMER_SQL`)
- **موقعیت دقیق در کد:**
  - [`backend/app/services/chat_service.py:6698`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/app/services/chat_service.py#L6698) متغیر `last_count` فقط برای مسیرهای `INCIDENT_COUNT_SQL`, `INCIDENT_DATE_COUNT_SQL`, `INCIDENT_CUSTOMER_SQL`, `INCIDENT_YEAR_COUNT_SQL` مقداردهی می‌شود و مسیر `INCIDENT_OWNER_SQL` ذخیره نمی‌شود.
- **تأثیر بر محصول:** پس از اعلام تعداد تیکت‌های مشتری (مثلاً «نیرو فراب چند تیکت داره؟»)، درخواست بلافاصلهٔ «لیست کن» به لیست تیکت‌ها متصل نشده و به عامل SQL سقوط می‌کند.
- **محدوده اصلاح پیشنهادی برای بستهٔ ۲:** افزودن متادیتا و اسکوپ `INCIDENT_OWNER_SQL` به حافظه شمارش سشن جهت هدایت فرمان «لیست کن».

### نقص سوم: D3
- **شناسه:** `D3`
- **خاستگاه:** `NEW-in-closeout`
- **وضعیت اعتبارسنجی:** `confirmed`
- **عنوان:** سقوط عبارت تک‌کلمه‌ای مبهم («لیست کن») در گفت‌وگوی تازه بدون کانتکست به `SQL_AGENT` به جای `CLARIFY`
- **شاهد و بازتولید:** گلدن کیس ۲۹ نوبت ۳ [29b] (`route=SQL_AGENT` به جای `CLARIFY`)
- **موقعیت دقیق در کد:**
  - [`backend/app/services/question_router.py`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/app/services/question_router.py) در قوانین تصمیم‌گیری پیش‌فرض، عبارت «لیست کن» وقتی فاقد کانتکست قبلی باشد وارد مسیر Clarify نشده و به عامل عمومی SQL ارجاع داده می‌شود.
- **تأثیر بر محصول:** در شروع یک گفت‌وگوی تازه، ارسال عبارت گنگ و بدون موضوع به جای درخواست شفاف‌سازی از کاربر، موجب اجرای کوئری نامشخص یا خطای بیهوده می‌شود.
- **محدوده اصلاح پیشنهادی برای بستهٔ ۲:** تنظیم گیت شفاف‌سازی در روتر برای افعال ارجاعی مبهم در صورت خالی بودن سابقهٔ گفت‌وگو.

### نقص چهارم: D4
- **شناسه:** `D4`
- **خاستگاه:** `Pre-existing`
- **وضعیت اعتبارسنجی:** `confirmed`
- **عنوان:** انتخاب غیرمشروط تک‌کاندیدای دیسکاوری در مرز Resolver بدون سنجش شباهت نام
- **شاهد و بازتولید:** `test_resolver_single_irrelevant_candidate` و ۶ مورد از ورودی‌های روتر (INP-2, INP-5..INP-8)
- **موقعیت دقیق در کد:**
  - [`backend/app/services/company_360.py:216`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/app/services/company_360.py#L216) در بلوک:
    ```python
    if len(candidates) == 1 and not overflow:
        return {"account": candidates[0], "status": "unique"}
    ```
    هر کاندیدای منفردی بدون بررسی میزان شباهت لغوی با ورودی کاربر مستقیماً به عنوان حساب قطعی بازگردانده می‌شود.
- **تأثیر بر محصول:** اگر دیسکاوری به دلیل تطابق کلمه‌ای نامربوط فقط یک نتیجه برگرداند، سیستم یک شرکت کاملاً بی‌ربط را به کاربر نسبت می‌دهد.
- **محدوده اصلاح پیشنهادی برای بستهٔ ۲:** اعمال حد آستانهٔ شباهت رشته‌ای (Similarity Threshold) روی کاندیداهای دیسکاوری پیش از اعلام وضعیت `unique`.

---

## ۳. ارزیابی هشت ورودی تک‌کاندیدا (Item 5 Inputs Evaluation)

در سناریوی تزریق تک‌کاندیدای بی‌ربط (`شرکت مهندسی کاوشگران بی‌ربط`) به مرز دیسکاوری:
- **INP-1 («وضعیت پروژه چیست؟»):** مسیر واقعی `SQL_AGENT` (انتظار: `SQL_AGENT`؛ نتیجه: **PASS**)
- **INP-2 («اطلاعات تکمیلی سیستم را بده»):** مسیر واقعی `COMPANY_360` (انتظار: `SQL_AGENT`؛ نقص D4 رخ داد: **FAIL**)
- **INP-3 («گزارش جامع سیستم چیست؟»):** مسیر واقعی `SQL_AGENT` (انتظار: `SQL_AGENT`؛ نتیجه: **PASS**)
- **INP-4 («سیستم چطور کار می‌کند؟»):** مسیر واقعی `SQL_AGENT` (انتظار: `SQL_AGENT`؛ نتیجه: **PASS**)
- **INP-5 («وضعیت شرکت خخخخخ چطور است؟»):** مسیر واقعی `COMPANY_360` (انتظار: `CLARIFY`؛ نقص D4 رخ داد: **FAIL**)
- **INP-6 («اطلاعات شرکت xyz123 را بده»):** مسیر واقعی `COMPANY_360` (انتظار: `CLARIFY`؛ نقص D4 رخ داد: **FAIL**)
- **INP-7 («شرکت نامعتبر۱۲۳ چطوره»):** مسیر واقعی `COMPANY_360` (انتظار: `CLARIFY`؛ نقص D4 رخ داد: **FAIL**)
- **INP-8 («وضعیت شرکت فلان چیست؟»):** مسیر واقعی `COMPANY_360` (انتظار: `CLARIFY`؛ نقص D4 رخ داد: **FAIL**)

---

## ۴. مرزبندی آزمون‌های کیس ۳۰ و پوشش اجرای سرویس

1. **کیس ۳۰ (Interleaved Sessions):**  
   این کیس آزمون ایزولاسیون ترتیبی متناوب (Interleaved Execution) دو جلسهٔ گفت‌وگوی مستقل است. هیچ ادعایی مبنی بر تست هم‌روندی موازی چندنخی سیستم‌عامل (Multithreaded Concurrent Execution) وجود ندارد.
2. **پوشش ask و stream_ask:**  
   اجرای موفقیت‌آمیز متدهای `service.ask` و `service.stream_ask` صرفاً اثبات اجرای منطق پردازش درون‌برنامه‌ای پایتون است و ادعای آزمون سوکت‌های HTTP، پروتکل SSE در شبکه یا عملکرد مرورگر وب را اثبات نمی‌کند.
