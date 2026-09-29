# ماتریس سناریوها و ارزیابی تشخیصی بستهٔ ۱ (Phase 3 Package 1 Closeout)

این سند مرجع تشخیصی سناریوهای آزمون، جدول تطبیق حساب‌های تفکیکی کلیه Assertionها، دفتر جامع نقایص محصول (D1..D4)، شاهد آزمون محدود متدهای سرویس (ask vs stream_ask)، و ارزیابی شواهد مرزبندی بستهٔ ۱ را ارائه می‌دهد.

---

## ۱. جدول تطبیق حساب‌های تفکیکی Assertionها (Accounts Reconciliation)

| assertion_id | suite | case / test | turn | expected | actual | result | D# |
| :--- | :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| `guard_blocks_record` | regression | test_offline_guard | - | `blocked=True, recorded=1` | `blocked=True, recorded=1` | **PASS** | - |
| `guard_swallowed_exc` | regression | test_offline_guard | - | `recorded=1 in attempts` | `recorded=1 in attempts` | **PASS** | - |
| `guard_cleanup_ident` | regression | test_offline_guard | - | `identity restored` | `identity restored` | **PASS** | - |
| `guard_dotenv_block` | regression | test_offline_guard | - | `env blocked / fake loaded` | `env blocked / fake loaded` | **PASS** | - |
| `guard_check_sens` | regression | test_offline_guard | - | `exit=1, witness logged` | `exit=1, witness logged` | **PASS** | `[tautological]` |
| `guard_check_true_sens` | regression | test_offline_guard | - | `exit=1, witness logged` | `exit=1, witness logged` | **PASS** | `[tautological]` |
| `router_patch_identity`| regression | test_router_fixes | - | `patch restores identity` | `identity restored` | **PASS** | - |
| `router_reg_40_checks` | regression | test_router_fixes (40 tests) | - | ۴۰ آزمون بدون خطا (`failures=0`)| `failures=0` | **PASS** | - |
| `golden_reg_29_cases` | regression | test_golden_offline (29 cases)| ۳۶ نوبت | ۲۹ کیس موفق (`failures=0`)| ۲۹ کیس پاس شد (`exit_code=0`) | **PASS** | - |
| `resolver_single_cand_len` | acceptance | test_resolver_single_irrelevant_candidate | - | `len(candidates) == 1` | `1` | **PASS** | - |
| `resolver_single_cand_name`| acceptance | test_resolver_single_irrelevant_candidate | - | `name == 'شرکت مهندسی کاوشگران بی‌ربط'` | `'شرکت مهندسی کاوشگران بی‌ربط'` | **PASS** | - |
| `resolver_single_cand_reject`| acceptance| test_resolver_single_irrelevant_candidate | - | `status in ('none', 'ambiguous') & account is None` | `status='unique', account='شرکت مهندسی کاوشگران بی‌ربط'` | **FAIL** | **D4** |
| `router_single_cand` | acceptance | test_router_single_irrelevant_candidate | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp1_route` | acceptance | test_eight_previous_inputs | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp2_route` | acceptance | test_eight_previous_inputs | - | `route == SQL_AGENT` | `COMPANY_360` | **FAIL** | **D4** |
| `inp3_route` | acceptance | test_eight_previous_inputs | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp4_route` | acceptance | test_eight_previous_inputs | - | `route == SQL_AGENT` | `SQL_AGENT` | **PASS** | - |
| `inp5_route` | acceptance | test_eight_previous_inputs | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp6_route` | acceptance | test_eight_previous_inputs | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp7_route` | acceptance | test_eight_previous_inputs | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `inp8_route` | acceptance | test_eight_previous_inputs | - | `route == CLARIFY` | `COMPANY_360` | **FAIL** | **D4** |
| `28_turn1_route` | acceptance | golden_dataset / Case 28 | ۱ | `INCIDENT_CUSTOMER_SQL` | `INCIDENT_CUSTOMER_SQL` | **PASS** | - |
| `28_turn1_contains` | acceptance | golden_dataset / Case 28 | ۱ | `answer_contains ['نیرو فراب']` | شامل «نیرو فراب» | **PASS** | - |
| `28_turn1_not_contains`| acceptance | golden_dataset / Case 28 | ۱ | `answer_not_contains ['پیدا نشد']` | فاقد «پیدا نشد» | **PASS** | - |
| `28_turn2_route` | acceptance | golden_dataset / Case 28 | ۲ | `INCIDENT_CUSTOMER_SQL` | `clarification` | **FAIL** | **D1** |
| `28_turn2_contains` | acceptance | golden_dataset / Case 28 | ۲ | `answer_contains ['نیرو فراب']` | متن درخواست شفاف‌سازی | **FAIL** | **D1** |
| `29_turn1_route` | acceptance | golden_dataset / Case 29 | ۱ | `INCIDENT_OWNER_SQL` | `INCIDENT_OWNER_SQL` | **PASS** | - |
| `29_turn1_contains` | acceptance | golden_dataset / Case 29 | ۱ | `answer_contains ['نیرو فراب']` | شامل «نیرو فراب» | **PASS** | - |
| `29_turn1_count_gt` | acceptance | golden_dataset / Case 29 | ۱ | `meta_total_count_gt > 0` | `count > 0` | **PASS** | - |
| `29_turn2_route` | acceptance | golden_dataset / Case 29 | ۲ | `INCIDENT_CUSTOMER_SQL` | `SQL_AGENT` | **FAIL** | **D2** |
| `29_turn2_contains_name`| acceptance | golden_dataset / Case 29 | ۲ | `answer_contains ['نیرو فراب']` | پاسخ پیش‌فرض Agent | **FAIL** | **D2** |
| `29_turn2_contains_cas` | acceptance | golden_dataset / Case 29 | ۲ | `answer_contains ['CAS-03731-Q7K3P5']` | فاقد شماره تیکت | **FAIL** | **D2** |
| `29a_no_leak_cust` | acceptance | golden_dataset / Case 29 | ۳ | `answer_not_contains ['نیرو فراب']` | فاقد «نیرو فراب» | **PASS** (raw)* | - |
| `29a_no_leak_cas` | acceptance | golden_dataset / Case 29 | ۳ | `answer_not_contains ['CAS-']` | فاقد رکوردهای تیکت | **PASS** (raw)* | - |
| `29b_route_clarify` | acceptance | golden_dataset / Case 29 | ۳ | `CLARIFY` | `SQL_AGENT` | **FAIL** | **D3** |

*\*تذکر الزامی پیرامون ۲۹a:* اگرچه در داده‌های متنی نوبت ۳ هیچ نام یا رکوردی از مشتری A نشت نکرده است، اما چون کنترل مثبت در نوبت ۲ شکست خورده، وضعیت حقوقی این سناریو به صورت قطعی **«استقلال اثبات‌نشده به علت شکست کنترل مثبت»** ثبت می‌شود.

---

## ۲. دفتر جامع نقایص محصول (Product Defect Ledger D1..D4)

| defect_id | observation | first_seen | evidence | related_tests | root_cause_status | root_cause_note |
| :---: | :--- | :---: | :--- | :--- | :---: | :--- |
| **D1** | از دست رفتن کانتکست تیکت‌های مشتری در نوبت دوم با عبارت «فقط بازها» و سقوط به پیام ابهام | Baseline Round 7 (Commit `34b172f`) | Case 28 Turn 2: خروج از مسیر `INCIDENT_CUSTOMER_SQL` و سقوط به `clarification` بدون نمایش رکوردهای مشتری | `test_golden_offline::Case 28 Turn 2` | confirmed | `question_router.py:1345` (تابع `is_slot_fragment` عبارات فیلتر وضعیت را رد می‌کند) و `chat_service.py:575` |
| **D2** | عدم اتصال پرسش «لیست کن» به رکوردهای مشتری پس از شمارش تیکت‌های مشتری و سقوط به SQL_AGENT | unknown | Case 29 Turn 2 (شکست کنترل مثبت چت A): رفتن به `SQL_AGENT` و عدم نمایش رکوردهای تیکت (در commit 34b172f، case 29 سناریوی متفاوتی برای ساتین بوده و سناریوی تیکت‌های نیرو فراب وجود نداشته است). | `test_golden_offline::Case 29 Turn 2` | hypothesis | خط ۶۶۹۸ فایل `chat_service.py` فقط مسیرهای شمارش عمومی را در `last_count` ذخیره می‌کند و `INCIDENT_OWNER_SQL` ذخیره نمی‌شود. ناسازگاری ثبتشده: سناریو مربوط به INCIDENT_CUSTOMER_SQL است ولی فرضیه به INCIDENT_OWNER_SQL اشاره دارد؛ نیازمند بررسی در بستهٔ ۲. |
| **D3** | سقوط عبارت تک‌کلمه‌ای مبهم («لیست کن») در گفت‌وگوی تازه بدون سابقه به SQL_AGENT به جای CLARIFY | Closeout Round 10 | Case 29 Turn 3 [29b]: ارسال به `SQL_AGENT` به جای `CLARIFY` در گفت‌وگوی خالی | `test_golden_offline::Case 29 Turn 3 [29b]` | confirmed | قواعد تصمیم‌گیری پیش‌فرض در `question_router.py` برای افعال ارجاعی مبهم در غیاب کانتکست |
| **D4** | انتخاب غیرمشروط تک‌کاندیدای دیسکاوری در غیاب شباهت رشته‌ای و هدایت به COMPANY_360 | Item 5 Round 8 | مرز Resolver و ورودی‌های روتر: ۷ assertion ناموفق (`resolver_single_cand_reject`, `router_single_cand`, `INP-2`, `INP-5..8`) | `test_resolver_single_irrelevant_candidate`, `test_router_single_irrelevant_candidate`, `test_eight_previous_inputs` | confirmed | خط ۲۱۶ فایل `company_360.py` (`if len(candidates) == 1 and not overflow: return {"account": candidates[0], "status": "unique"}`) |

### طبقه‌بندی شکست‌های پذیرش:
- **Pre-existing acceptance failures:** `[D1, D4 (شامل ۷ assertion ناموفق مرتبط با D4 در روتر و ۲ assertion در کیس ۲۸)]`
- **NEW-in-closeout / unexpected failures (طبقه‌بندی بر اساس زمان کشف):** `[D2 (کیس ۲۹ نوبت ۲ عدم اتصال به رکوردهای مشتری پس از شمارش تیکت‌ها)، D3 (کیس ۲۹ نوبت ۳ [29b] سقوط «لیست کن» در چت تازه به SQL_AGENT)]`

---

## ۳. شاهد تفکیکی متدهای سرویس (ask vs stream_ask) روی کیس ۲۸

این آزمون برای مقایسه مستقیم رفتار دو متد در یک گفت‌وگوی چندنوبتی (کیس ۲۸) با دو وضعیت آغازین مستقل اجرا شد:

| مسیر اجرا | نوبت | پرسش | روت مورد انتظار | روت واقعی استخراج‌شده | وضعیت روت | وضعیت answer_contains | وضعیت answer_not_contains |
| :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| **`ask`** | ۱ | تیکت‌های مشتری نیرو فراب پاسارگاد را لیست کن. | `INCIDENT_CUSTOMER_SQL` | `INCIDENT_CUSTOMER_SQL` | **PASS** | **PASS** | **PASS** |
| **`ask`** | ۲ | فقط بازها | `INCIDENT_CUSTOMER_SQL` | `clarification` | **FAIL (D1)** | **FAIL (D1)** | **PASS** |
| **`stream_ask`** | ۱ | تیکت‌های مشتری نیرو فراب پاسارگاد را لیست کن. | `INCIDENT_CUSTOMER_SQL` | `INCIDENT_CUSTOMER_SQL` | **PASS** | **PASS** | **PASS** |
| **`stream_ask`** | ۲ | فقط بازها | `INCIDENT_CUSTOMER_SQL` | `None (در قرارداد Event وجود ندارد)` | **تأییدنشده** | **FAIL (D1)** | **PASS** |

### مرزبندی صریح شواهد:
- در نوبت دوم `stream_ask`، رویداد `meta` فاقد فیلد `route` است (صرفاً `kind: 'clarification'` ارائه شده است). به دلیل عدم وجود این فیلد در قرارداد رویداد جاری پروداکشن، این مورد رسماً به صورت **«تأییدنشده (عدم ارائه route در قرارداد Event)»** ثبت گردید و قرارداد کد پروداکشن دستکاری نشد.
- ادعای فوق منحصراً به کیس ۲۸ و سطح متدهای سرویس پایتون محدود است؛ لایه‌های شبکه HTTP، پروتکل SSE و رابط کاربری مرورگر تأیید نشده‌اند.

---

## ۴. مرزبندی آزمون ترتیبی کیس ۳۰

کیس ۳۰ به صورت ۴ نوبت متقاطع ترتیبی بین دو سشن مستقل مشتریان «نیرو فراب» و «ساتین» با موفقیت اجرا شد. این سناریو منحصراً ناظر بر **ایزولاسیون ترتیبی متناوب (Interleaved Execution)** در حافظه سشن است و ادعای هم‌زمانی موازی چندنخی سیستم‌عامل (Multithreading Concurrency) ندارد.
