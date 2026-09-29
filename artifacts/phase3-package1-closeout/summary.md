# گزارش جامع بستن بستهٔ ۱ (Phase 3 Package 1 Closeout Summary)

## ۱. وضعیت اجرایی و دروازهٔ تحویل تشخیصی

این گزارش پایان رسمی بستهٔ ۱ از فاز ۳ پلتفرم دستیار و کنترلگر CRM لوناتک را بر مبنای آزمون‌های آفلاین، تفکیک صریح دو مجموعهٔ رگرسیون و پذیرش، ثبت بدون اغراق شواهد نقایص واقعی محصول، و اجرای مستقل از `pytest` با مفسر [`backend\.venv\Scripts\python.exe`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe) (Python 3.12.7) مستند می‌سازد.

- **وضعیت پذیرش محصول:** `FAIL (KNOWN PRODUCT FAILURES)` — به دلیل وجود نقایص واقعی محصول (D1..D4)، خروجی رانرهای مجموعهٔ پذیرش (`--suite acceptance`) با کد خروج غیرصفر (`1`) خاتمه یافتند و هیچ شکستی پنهان، دور زده یا skip نگردید.
- **وضعیت خط مبنای رگرسیون:** `PASS` — هر دو رانر در حالت `--suite regression` با کد خروج `0` و بدون شکست پاس شدند.
- **وضعیت ابزار آزمون و هارنس:** `PASS` — گارد آفلاین، حساسیت رانرها به موتاسیون واقعی، خودآزمایی‌های check/check_true و ایزولاسیون کامل حافظه با موفقیت تأیید شدند (`exit_code=0`).
- **وضعیت کدهای پروداکشن:** پوشه‌های `backend/app/` و `frontend/src/` کاملاً دست‌نخورده باقی مانده‌اند (`diff = 0`).

---

## ۲. خلاصه نتایج ۵ اجرای رسمی

| ردیف | فرمان رسمی | هدف | کد خروج واقعی | زمان اجرا | وضعیت |
| :---: | :--- | :--- | :---: | :---: | :---: |
| ۱ | `python backend/test_offline_guard.py` | آزمون گارد آفلاین و حساسیت رانرها | `0` | ۹.۳۷ ثانیه | **PASS** |
| ۲ | `python backend/test_router_fixes.py --suite regression` | رگرسیون روتر (۴۰ آزمون ثابت شامل تست identity) | `0` | ۴.۴۶ ثانیه | **PASS** |
| ۳ | `python backend/test_router_fixes.py --suite acceptance` | آزمون پذیرش دیسکاوری و ورودی‌های تک‌کاندیدا | `1` | ۴.۲۵ ثانیه | **FAIL (کشف نقص)** |
| ۴ | `python backend/test_golden_offline.py --suite regression` | رگرسیون دیتاست طلایی (۲۹ سناریو در ۳۶ نوبت) | `0` | ۴.۲۹ ثانیه | **PASS** |
| ۵ | `python backend/test_golden_offline.py --suite acceptance` | آزمون پذیرش سناریوهای کانتکست (کیس‌های ۲۸ و ۲۹) | `1` | ۴.۱۹ ثانیه | **FAIL (کشف نقص)** |

*تذکر Timeout:* timeout=60 از subprocess داخلی backend/test_offline_guard.py عمداً حذف شده است (تصمیم مالک پروژه، بهدلیل کندی سختافزار). اثر: اگر runner گیر کند، تست گارد بیپایان منتظر میماند؛ این امر صرفاً به زیرساخت تست مربوط است و روی رفتار محصول اثری ندارد. طبق commands.txt (خطوط 7، 15، 23، 31، 39: "Timeout: not applied")، پنج فرمان رسمی بدون timeout خارجی ثبت شدهاند. این شاهد، ثبت خود harness است، نه اندازهگیری مستقل.

---

## ۳. اجرای مکمل بدون سوئیچ `--suite` (مکمل و مستقل از ۵ اجرای رسمی)

جهت اثبات این که در اجرای عمومی هر دو مجموعهٔ رگرسیون و پذیرش اجرا می‌شوند و وجود نقایص پذیرش موجب خروج با کد غیرصفر می‌شود:
1. `backend/test_router_fixes.py`: اجرای هر ۴۳ آزمون (۴۰ رگرسیون پاس + ۳ پذیرش ناموفق شامل ۷ assertion مرتبط با D4) -> **exit_code=1** (زمان: ۴.۴۵s).
2. `backend/test_golden_offline.py`: اجرای هر ۳۱ کیس (۲۹ رگرسیون پاس + ۲ پذیرش ناموفق) -> **exit_code=1** (زمان: ۴.۳۴s).

---

## ۴. خلاصه آزمون حساسیت دستی (Mutation Witness)

آزمون موتاسیون پس از اعمال تمام اصلاحات رانرها اجرا شد و واکنش‌پذیری سیستم به خطای واقعی اثبات گردید:
1. **روتر ([`backend/test_router_fixes.py`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/test_router_fixes.py)):**
   - انتظار «سلام» موقتاً از `GENERAL` به `CLARIFY` تغییر یافت.
   - اجرای `--suite regression` بلافاصله با `exit_code=1` و شکست مشاهده‌شدهٔ `FAIL 'سلام'` متوقف شد. پیام موفقیت خط مبنا چاپ نگردید.
   - فایل بازگردانی شد و هش SHA-256 قبل و بعد دقیقاً مطابقت یافت (`eaeacc52...`).
2. **دیتاست طلایی ([`backend/golden_dataset.json`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/golden_dataset.json)):**
   - ارجاع به [`artifacts/phase3-package1-closeout/golden-mutation-manual.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/golden-mutation-manual.txt) با داده‌های مستند:
     - runner sha256 = `572cde08ce821b58d0a504a59a27affffe0663f011a9cfc1d0f5fdecd8b7aefc`
     - dataset before = `f4fdc691e5bf7ecab70c0142d6969496e391156e044b25e1f941a7a599b0a869`
     - dataset mutated = `47314c99acac9a697087c74a1edd875353b8b8af3d6d646e6dbd585d074449c8`
     - mutation exit = `1`، case 1 در «New or unexpected»، restored match = `True`
   - شاهد معتبر ارائهشده برای mutation گلدن: اجرای دستی مالک پروژه.

---

## ۵. اصلاحات اعمال‌شده در این دور

1. **حذف Timeout ثابت:** timeout=60 از subprocess داخلی `backend/test_offline_guard.py` عمداً حذف شده است (تصمیم مالک پروژه، بهدلیل کندی سختافزار). اثر: اگر runner گیر کند، تست گارد بیپایان منتظر میماند؛ این امر صرفاً به زیرساخت تست مربوط است و روی رفتار محصول اثری ندارد. طبق commands.txt (خطوط 7، 15، 23، 31، 39: "Timeout: not applied")، پنج فرمان رسمی بدون timeout خارجی ثبت شدهاند. این شاهد، ثبت خود harness است، نه اندازهگیری مستقل.
2. **اصلاح Monkeypatch:** انتساب سراسری در زمان import حذف شد و با context manager معتبر `patch_company_read` جایگزین گردید. بازگردانی مقدار اصلی در `finally` تضمین شد و آزمون `test_monkeypatch_restores_identity` جهت تطبیق identity به مجموعه اضافه شد.
3. **اعتبار عضویت Suite:** پیش از اجرای هر دو رانر، بررسی عدم تکرار شناسه، تهی‌بودن اشتراک رگرسیون و پذیرش، برابری دقیق اجتماع با موارد تعریف‌شده، و عدم وجود تست بدون suite پیاده‌سازی شد که هرگونه مغایرت باعث خروج با کد `2` می‌شود.
4. **شاهد محدود ask و stream_ask:** روی کیس ۲۸ با دو وضعیت مستقل اجرا شد؛ stream کامل مصرف شد؛ نوبت دوم stream به دلیل عدم ارائه فیلد route در رویداد meta به صورت «تأییدنشده» ثبت گردید و عبارت کلی قبلی حذف شد.
5. **اصلاح شمارش روتر:** هفت شکست روتر رسماً به عنوان «هفت assertion ناموفق مرتبط با D4» ثبت شدند.

---

## ۶. دفتر جامع نقایص محصول (Product Defect Ledger D1..D4)

| defect_id | observation | first_seen | evidence | related_tests | root_cause_status | root_cause_note |
| :---: | :--- | :---: | :--- | :--- | :---: | :--- |
| **D1** | از دست رفتن کانتکست تیکت‌های مشتری در نوبت دوم با عبارت «فقط بازها» و سقوط به پیام ابهام | Baseline Round 7 (Commit `34b172f`) | Case 28 Turn 2: خروج از مسیر `INCIDENT_CUSTOMER_SQL` و سقوط به `clarification` | `test_golden_offline::Case 28 Turn 2` | confirmed | `question_router.py:1345` (رد اسلات وضعیت) و `chat_service.py:575` |
| **D2** | عدم اتصال پرسش «لیست کن» به رکوردهای مشتری پس از شمارش تیکت‌های مشتری و سقوط به SQL_AGENT | unknown | Case 29 Turn 2 (شکست کنترل مثبت): رفتن به `SQL_AGENT` و عدم نمایش رکوردهای تیکت (در commit 34b172f، case 29 سناریوی متفاوتی برای ساتین بوده و سناریوی تیکت‌های نیرو فراب وجود نداشته است). | `test_golden_offline::Case 29 Turn 2` | hypothesis | خط ۶۶۹۸ فایل `chat_service.py` فقط مسیرهای شمارش عمومی را در `last_count` ذخیره می‌کند و `INCIDENT_OWNER_SQL` ذخیره نمی‌شود. ناسازگاری ثبتشده: سناریو مربوط به INCIDENT_CUSTOMER_SQL است ولی فرضیه به INCIDENT_OWNER_SQL اشاره دارد؛ نیازمند بررسی در بستهٔ ۲. |
| **D3** | سقوط عبارت تک‌کلمه‌ای مبهم («لیست کن») در گفت‌وگوی تازه بدون سابقه به SQL_AGENT به جای CLARIFY | Closeout Round 10 | Case 29 Turn 3 [29b]: ارسال به `SQL_AGENT` به جای `CLARIFY` در گفت‌وگوی خالی | `test_golden_offline::Case 29 Turn 3 [29b]` | confirmed | قواعد تصمیم‌گیری پیش‌فرض در `question_router.py` برای افعال ارجاعی مبهم |
| **D4** | انتخاب غیرمشروط تک‌کاندیدای دیسکاوری در غیاب شباهت رشته‌ای و هدایت به COMPANY_360 | Item 5 Round 8 | مرز Resolver و ورودی‌های روتر: ۷ assertion ناموفق (`resolver_single_cand_reject`, `router_single_cand`, `INP-2`, `INP-5..8`) | `test_resolver`, `test_router`, `test_eight_inputs` | confirmed | خط ۲۱۶ فایل `company_360.py` (`if len(candidates) == 1 and not overflow: return ...`) |

- **Pre-existing acceptance failures:** `[D1, D4 (شامل ۷ assertion ناموفق مرتبط با D4 در روتر و ۲ assertion در کیس ۲۸)]`
- **NEW-in-closeout / unexpected failures (طبقه‌بندی بر اساس زمان کشف):** `[D2 (کیس ۲۹ نوبت ۲ عدم اتصال به رکوردهای مشتری پس از شمارش تیکت‌ها)، D3 (کیس ۲۹ نوبت ۳ [29b] سقوط «لیست کن» در چت تازه به SQL_AGENT)]`

---

## ۷. موارد تأییدنشده و مرزبندی شواهد

- **روت نوبت دوم استریم در کیس ۲۸:** در نوبت دوم `stream_ask`، به دلیل عدم ارائه فیلد `route` در قرارداد رویداد `meta` در حالت clarification، وضعیت روت به صورت **«تأییدنشده (عدم ارائه route در قرارداد Event)»** ثبت شد.
- **استقلال گفت‌وگو در کیس ۲۹:** با شکست کنترل مثبت در نوبت ۲، عدم نشت متنی در نوبت ۳ رسماً به صورت **«استقلال اثبات‌نشده به علت شکست کنترل مثبت»** ثبت گردید.
- **ایزولاسیون در کیس ۳۰:** اجرای ۴ نوبت متقاطع مشتریان «نیرو فراب» و «ساتین» صرفاً اثبات **ایزولاسیون ترتیبی متناوب (Interleaved)** در حافظه سشن است و تست هم‌روندی موازی محسوب نمی‌شود.
- **پوشش ask و stream_ask:** صرفاً ناظر بر متدهای سطح سرویس پایتون است؛ لایه‌های شبکه HTTP، پروتکل SSE و رابط کاربری مرورگر تأیید نشده‌اند.

---

## ۸. موارد بک‌لاگ (Backlog)

- **B1:** در backend/test_golden_offline.py، شاهد ask/stream (حدود خط ۵۲۰) و بررسی 29b (حدود خط ۷۵۴) وقتی route نیست، به `kind` fallback میکنند، و 29b فقط وجود زیررشتهٔ "clarif" را چک میکند. خطر: احتمال نتیجهٔ غیردقیق برای D3 در بستهٔ ۲. پیش از اعلام رفع D3، این بررسی باید route واقعی را با تساوی دقیق بسنجد و متن هاردکد «falls back to SQL_AGENT» از پیام شکست حذف شود (برای مسیر فاقد route، route از kind حدس زده نمی‌شود و آن بررسی تأییدنشده است). محدودیت بررسی route؛ اثر دقیق بر نتایج فعلی نیازمند تطبیق با خروجی ثبت‌شده است. این تنها تغییر مجاز runner در بستهٔ ۲ است و بعد از آن mutation دوباره لازم است.
- **B2:** شکایت کاربر: «پاسخ وسط کار قطع میشود». timeoutهای محصول (کلاینت مدل، max_tokens، پروکسی/stream) بررسی نشدهاند. اولویت اول بعد از بستهٔ ۱.

---

## ۹. وضعیت Hash، Working Tree و Artifactهای تولیدشده

- **SHA-256 هش نهایی روتر:** `eaeacc5209e759566572d8566e1fc0c3620409196d4bcd4798c1304895df1e5d`
- **SHA-256 هش نهایی دیتاست:** `f4fdc691e5bf7ecab70c0142d6969496e391156e044b25e1f941a7a599b0a869`
- **شاخه و مبنا:** `fix/package-a-offline-harness` (Commit: `34b172f`)
- **یادداشت بایت‌های تهی و کدگذاری:** در بررسی گام ۱، در هیچ‌یک از ۲۰ فایل پوشهٔ artifacts بایت NUL مشاهده نشد (`NUL=False`).
- **فهرست Artifactهای تفکیکی تولیدشده در [`artifacts/phase3-package1-closeout/`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/):**
  - [`dataset-diff-vs-34b172f.patch`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/dataset-diff-vs-34b172f.patch)
  - [`product-diff-vs-34b172f.patch`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/product-diff-vs-34b172f.patch) (حجم: ۰ بایت — اثبات عدم تغییر کد پروداکشن)
  - [`closeout-working-tree-status.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/closeout-working-tree-status.txt)
  - [`new-files.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/new-files.txt) (شامل اعلام صریح عدم وجود snapshot تفکیکی ابتدای این دور)
  - [`commands.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/commands.txt)
  - [`exit-codes.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/exit-codes.txt)
  - [`complementary-runs.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/complementary-runs.txt)
  - [`sensitivity.stdout.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/sensitivity.stdout.txt)
  - [`guard.stdout.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/guard.stdout.txt)
  - [`router.stdout.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/router.stdout.txt)
  - [`golden.stdout.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/golden.stdout.txt)
  - [`scenario-matrix.md`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/scenario-matrix.md)
  - [`summary.md`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/summary.md)
  - [`golden-mutation-manual.txt`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/golden-mutation-manual.txt) (شاهد اجرای دستی موتاسیون گلدن توسط مالک پروژه)
  - [`git-diff.patch`](file:///c:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/phase3-package1-closeout/git-diff.patch) (git-diff.patch = diff نسبت به 34b172f بدون پوشهٔ artifacts)

---

## ۱۰. توقف کامل

بستهٔ ۱ در این نقطه به صورت قطعی متوقف شده است. هیچ کدی در پروداکشن دستکاری نشده، هیچ کامیت یا پوشی صورت نگرفته، و بستهٔ ۲ آغاز نخواهد شد.
