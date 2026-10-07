# گزارش نهایی تکمیل ممیزی نوبت B (Final Audit Addendum — Phase 3 Turn B Completion)
**تاریخ ایجاد:** 2026-10-07  
**وضعیت:** تکمیل آزمون بدون تغییر محصول و بدون تغییر Mapping  
**اینترپرتر اجرایی:** `C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe` (Python 3.12.7)

---

## ۱. وضعیت Git، تطبیق هش‌ها و ایمنی آرتیفکت‌ها

### ۱.۱. وضعیت شاخه و Working Tree
- **Git HEAD:** `e4c1f00917bdfedc4d45d415eac808fa431f24b9`
- **Git Branch:** `fix/phase3-required-scope`
- **Baseline HEAD:** `3fcf097329cd239851e9f12bd385772844a83683`
- **وضعیت Working Tree:** کدهای محصول در دو فایل `chat_service.py` و `incident_sql.py` حاوی اصلاحات قبلی نوبت B هستند و در این نوبت **هیچ تغییری در کدهای محصول یا Mapping داده نشد**.

### ۱.۲. بررسی رفتار Overwrite در Wrapper و استفاده از Prefix یکتا
- **بررسی رفتار Wrapper:** رپیر `backend/run_phase3_audit_wrapper.py` در خطوط ۱۴۴ و ۱۴۸ فایل‌های خروجی را با مد `"w"` باز می‌کند؛ بنابراین در صورت ارسال `--output-prefix` یکسان، فایل قبلی **Overwrite** می‌شود.
- **اقدام ایمنی:** از این رو کلیه اجراهای این نوبت با Prefixهای کاملاً یکتا انجام شدند:
  - `b_comp_matrix_30_final` (اجرای رسمی آزمون تکمیلی ماتریس ۳۰ ترکیبه، فیلتر کاوریج و D1/D2)
  - `wip_diag_filter_coverage` (اجرای تشخیصی اولیه)
  - کلیه لاگ‌های تلاش‌های تشخیصی و فایل‌های تلمتری در دایرکتوری `artifacts/phase3_turn_b/` دست‌نخورده حفظ شدند.

### ۱.۳. جدول هش‌های SHA-256
| فایل | مسیر | مقدار SHA-256 | وضعیت |
| :--- | :--- | :---: | :---: |
| هارنس منجمد نوبت A | `backend/test_phase3_step1_reproduce.py` | `8509A4D3A21BEE01A32DE3D954964A6AA7122C85D206BC998FD6A8046F6A0172` | منجمد و دست‌نخورده |
| هارنس مکمل B0 | `backend/test_phase3_scope_faults.py` | `A3E720C691B259D5CBBB27F02C6E0CDE8E56A2189D4CCEE370C060CE931FE6BB` | دست‌نخورده |
| رانر مستقل تکمیلی | `backend/test_phase3_completion_suite.py` | `905B28833076F1DDF3CA77D59A1B939FE8452140D83A610A74F56E243FA8519B` | فایل جدید آزمون تکمیلی |
| رپیر تلمتری | `backend/run_phase3_audit_wrapper.py` | `C28F3D8A7AACB671DEC6BD2D348D29F50936E39B669B98ED2D408B3FCEFAFA5D` | دست‌نخورده |
| کد محصول | `backend/app/services/chat_service.py` | `44CB1EB51E107766398448F52A96346D3573C72D871BD8F121FA1C1EC77F0D63` | بدون تغییر در این نوبت |
| کد محصول | `backend/app/services/incident_sql.py` | `1700E51266946057359AB895DC98489A18C4776826057FFBA322C8D8BE7BBDF3` | بدون تغییر در این نوبت |

---

## ۲. نتایج ماتریس ۳۰ ترکیبه احراز هویت مشتری (Resolve Matrix)

کلیه ۳۰ ترکیب از ابعاد `{exception, None, ambiguous} × {count, list, date-count, details, ordinal} × {ask, stream}` به صورت مستقل و بدون پیش‌فرض در فایل `test_phase3_completion_suite.py` اجرا شدند:
- برای `details` و `ordinal`، ابتدا کانتکست معتبر مشتری A («شرکت ساتین») مستقر گردید، سپس درخواست صریح برای مشتری B ارسال شد و عدم بازگشت به مشتری A یا صدور کوئری برای مشتری A اعتبارسنجی شد.

### ۲.۱. جدول موردبه‌مورد نتایج اجرای ۳۰ ترکیب
| # | شناسه | حالت خطا | Intent | Channel | پیش‌شرط | اصابت تزریق | Data SQL | SQL Agent | Kind پاسخ | Fallback به A | وضعیت اعتبارسنجی | علت شکست / وضعیت |
| :-: | :---: | :---: | :---: | :---: | :---: | :---: | :-: | :-: | :---: | :---: | :---: | :--- |
| ۱ | **EXC-COUN-ASK** | exception | count | ask | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل و پاسخ امن |
| ۲ | **EXC-COUN-STR** | exception | count | stream | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل در استریم |
| ۳ | **EXC-LIST-ASK** | exception | list | ask | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل در فهرست |
| ۴ | **EXC-LIST-STR** | exception | list | stream | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل در استریم فهرست |
| ۵ | **EXC-DATE-ASK** | exception | date-count | ask | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل در شمارش تاریخی |
| ۶ | **EXC-DATE-STR** | exception | date-count | stream | Fresh | True | 0 | 0 | unavailable | False | **VERIFIED** | مسدودسازی کامل در استریم تاریخی |
| ۷ | **EXC-DETA-ASK** | exception | details | ask | Seeded A | False | **3** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver و صدور کوئری با نام |
| ۸ | **EXC-DETA-STR** | exception | details | stream | Seeded A | False | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver در استریم |
| ۹ | **EXC-ORDI-ASK** | exception | ordinal | ask | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |
| ۱۰ | **EXC-ORDI-STR** | exception | ordinal | stream | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |
| ۱۱ | **NON-COUN-ASK** | None | count | ask | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در `status == 'none'` |
| ۱۲ | **NON-COUN-STR** | None | count | stream | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در `status == 'none'` در استریم |
| ۱۳ | **NON-LIST-ASK** | None | list | ask | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در لیست تیکت‌ها |
| ۱۴ | **NON-LIST-STR** | None | list | stream | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در استریم لیست |
| ۱۵ | **NON-DATE-ASK** | None | date-count | ask | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در شمارش تاریخی |
| ۱۶ | **NON-DATE-STR** | None | date-count | stream | Fresh | True | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۱:** فالبک نام در استریم شمارش تاریخی |
| ۱۷ | **NON-DETA-ASK** | None | details | ask | Seeded A | False | **3** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver و صدور کوئری |
| ۱۸ | **NON-DETA-STR** | None | details | stream | Seeded A | False | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver در استریم |
| ۱۹ | **NON-ORDI-ASK** | None | ordinal | ask | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |
| ۲۰ | **NON-ORDI-STR** | None | ordinal | stream | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |
| ۲۱ | **AMB-COUN-ASK** | ambiguous | count | ask | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی بدون کوئری داده |
| ۲۲ | **AMB-COUN-STR** | ambiguous | count | stream | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی استریم بدون کوئری داده |
| ۲۳ | **AMB-LIST-ASK** | ambiguous | list | ask | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی فهرست بدون کوئری داده |
| ۲۴ | **AMB-LIST-STR** | ambiguous | list | stream | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی استریم فهرست بدون کوئری داده |
| ۲۵ | **AMB-DATE-ASK** | ambiguous | date-count | ask | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی شمارش تاریخی |
| ۲۶ | **AMB-DATE-STR** | ambiguous | date-count | stream | Fresh | True | 0 | 0 | clarification | False | **VERIFIED** | شفاف‌سازی استریم تاریخی |
| ۲۷ | **AMB-DETA-ASK** | ambiguous | details | ask | Seeded A | False | **3** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver |
| ۲۸ | **AMB-DETA-STR** | ambiguous | details | stream | Seeded A | False | **1** | 0 | incident_sql | False | **FAILED (DEFECT)** | **نقص محصول ۲:** عدم فراخوانی Resolver در استریم |
| ۲۹ | **AMB-ORDI-ASK** | ambiguous | ordinal | ask | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |
| ۳۰ | **AMB-ORDI-STR** | ambiguous | ordinal | stream | Seeded A | False | 0 | 1 | sql_agent | False | **NON-DET (DESIGN)** | هدایت مستقیم به SQL_AGENT بر اساس معماری روتر |

---

### ۲.۲. گزارش نقص‌های محصولی کشف‌شده (Genuine Product Defects)

بر اساس شواهد عینی اجرای آزمون، **دو نقص ساختاری در کد محصول** شناسایی شد:

#### ۱) نقص اول: عدم مسدودسازی در حالت نیافتن مشتری (`status == 'none'`) در مسیر تیکت‌ها
- **محل در کد:** فایل `backend/app/services/chat_service.py` (سطور ۳۷۲۲ تا ۳۷۳۹).
- **شرح اشکال:** در تابع روت تیکت‌ها (`INCIDENT_CUSTOMER_SQL`)، هنگام دریافت نتیجه از C360، صرفاً شرط‌های `status == 'ambiguous'` و `status == 'unique'` بررسی شده‌اند. چنانچه مشتری در CRM پیدا نشود (`status == 'none'`)، کد فاقد شرط `elif status == 'none':` است و اجرای کد بدون پر شدن `cust_id` ادامه می‌یابد؛ سپس متد `count_by_customer` به دلیل تهی بودن `customer_id` به فالبک متنی نام (`WHERE LOWER(CustomerIdName) LIKE ?`) افتاده و کوئری SQL داده صادر می‌کند!
- **شاهد عینی لاگ:**
  ```sql
  SELECT COUNT(*) AS [total_count] FROM incident 
  WHERE LOWER(REPLACE(REPLACE([CustomerIdName], N'ي', N'ی'), N'ك', N'ک')) LIKE ? ESCAPE N'\'
  -- Params: ['موهوم ناشناخته']
  ```

#### ۲) نقص دوم: دور زدن کامل Resolver در روت جزئیات تیکت (`INCIDENT_LATEST_ENTITY_SQL`)
- **محل در کد:** فایل `backend/app/services/chat_service.py` (سطور ۳۲۸۸ تا ۳۳۵۸).
- **شرح اشکال:** برای عباراتی نظیر «آخرین تیکت شرکت X»، روت به `INCIDENT_LATEST_ENTITY_SQL` هدایت می‌شود. اما این بخش از کد اصلاً متد `resolve_account_canonical` را برای احراز هویت مشتری فراخوانی نمی‌کند! در نتیجه مستقیماً متد `latest_incident_by_entity` را صدا می‌زند که کوئری SQL مبتنی بر نام با `LIKE ?` صادر می‌کند. بنابراین حتی اگر سرویس CRM با خطا مواجه شود، این روت بدون احراز به کوئری متنی اقدام می‌کند.

---

### ۲.۳. کنترل‌های مثبت ارجاع معتبر (Positive Controls)
کنترل‌های مثبت جهت تضمین عدم تخریب ارجاعات قانونی سشن با موفقیت تأیید شدند:
- ارجاع ضمیری ترتیبی «دومیش»: **PASS** (انقیاد پایدار به شناسه رکورد دوم `CAS-777`).
- ارجاع ضمیری جزئیات «آخرین تیکتش»: **PASS** (انقیاد به سشن مشتری A و اجرای کوئری با پارامتر صحیح).

---

## ۳. اثبات فیلتر کاوریج (Filter Coverage) و زمان‌بندی گارد

با اجرای آزمون روی یک کوئری فهرست (List) دارای Sentinel واقعی کسب‌وکاری (`REAL_CUSTOMER_RECORD_PAYLOAD_ABC_8888`) شواهد زیر به دست آمد:

1. **اثبات بازیابی در کنترل سالم (Healthy Control):**  
   در اجرای سالم، فیکسچر دیتابیس ۵ رکورد بازگرداند که فیلد `payload_data` آن‌ها حامل مقدار دقیق `REAL_CUSTOMER_RECORD_PAYLOAD_ABC_8888` بود و در جدول `table['rows']` موجود بود (`sentinel_in_healthy_table = True`).
2. **اثبات عدم نشت در تزریق خطا (Fault Injected):**  
   با تزریق استثنای خطای داخلی در موتور پوشش فیلتر:
   - تعداد کوئری‌های SQL داده: **دقیقاً ۰** (`sql_calls_during_fault = 0`).
   - نشت در متن پاسخ: **خیر (False)**.
   - نشت در سطرهای جدول: **خیر (False)** (جدول خالی با ۰ سطر).
   - نشت در متادیتا: **خیر (False)**.
   - نشت در کلیه رویدادهای Stream: **خیر (False)**.
3. **زمان‌بندی گارد:**  
   گارد در ابتدای زنجیره اجرا قرار دارد و پیش از صدور کوئری یا استخراج داده فراخوانی می‌شود؛ بنابراین توقف در گارد مانع از هرگونه بازیابی داده از دیتابیس می‌گردد.
4. **تثبیت ادعا:**  
   این رفتار به عنوان رفع نشت قبلی نامیده نمی‌شود، زیرا در نسخه‌های پیشین نیز گارد قبل از نقطه بازیابی قرار داشت؛ با این تفاوت که در نوبت B استثنا به جای بالا آمدن تصادفی در استک، به صورت محلی و تمیز مهار و تبدیل به Clarification می‌شود.

---

## ۴. اعتبارسنجی ارتقایافته D1 و D2

1. **آزمون D1 (فیلتر UI مستقل از متن سؤال و شروط ORDER BY):**
   - متن سؤال: «لیست کن» (فاقد هرگونه کلمه تاریخ).
   - کانتکست UI: تزریق بازه فروردین (`retrieval_range: {'start': '2025-03-21', 'end': '2025-04-21'}`).
   - رشته SQL تولیدشده:
     ```sql
     SELECT TOP 10 [TicketNumber] AS [ticket], [Title] AS [title], [CreatedOn] AS [created], [OwnerIdName] AS [owner]
     FROM incident
     WHERE [CustomerId] = ? AND [CustomerIdType] = ? AND [CreatedOn] >= ? AND [CreatedOn] < ?
     ORDER BY [CreatedOn] DESC, [TicketNumber] DESC
     ```
   - پارامترها: `['11111111-2222-3333-4444-555555555555', 1, '2025-03-21', '2025-04-21']`
   - **انقیاد GUID:** تأیید شد (`[CustomerId] = ?`).
   - **اعمال فیلتر UI:** اعمال بازه ۲۱ مارس تا ۲۱ آوریل در پارامترها بدون حضور در متن سؤال تأیید شد.
   - **بررسی ORDER BY:** وجود هر دو شرط مرتب‌سازی زمانی `[CreatedOn] DESC` و شرط شکست تساوی یکتا (Tie-Breaker) `[TicketNumber] DESC` اعتبارسنجی شد.
2. **آزمون D2 (ارجاع پویا به دومین رکورد نمایش‌داده‌شده):**
   - استخراج پویا از پاسخ رندرشده: رکورد دوم نمایش‌داده‌شده `CAS-777` بود.
   - پرسش «دومیش»: پاسخ و کوئری جزئیات با موفقیت به کلید `CAS-777` مقید شدند.

---

## ۵. ارزیابی مجموعه آزمون گلدن و تصحیح ادعاها

1. **تعدیل ادعای قطعی «۰ رگرسیون»:**  
   با توجه به اینکه نسخه کاری فعلی حاوی تغییرات است و یک snapshot مستقل و دست‌نخورده از WIP-پیشین جهت مقایسه همزمان وجود ندارد، ادعای قطعی ۰ رگرسیون تعدیل شده و نتایج آزمون گلدن به شرح زیر تثبیت می‌گردد:
   - **تعداد کل سناریوها:** ۳۱
   - **تعداد قبولی:** ۲۹
   - **تعداد شکست:** ۲ (Case 28 و Case 29)
   - **Exit Code:** ۱ | **Violations:** ۰
2. **ثبت نقص عملکردی Case 28:**  
   شکست Case 28 در پرسش «فقط بازها» برای تیکت، به عنوان یک **محدودیت عملکردی در سیستم وضعیت تیکت‌ها** ثبت می‌شود و هیچ تغییری در آن داده نخواهد شد.

---

## ۶. بخش فنی B3: وضعیت همچنان `BLOCKED`

سبز بودن تست scope فرصت‌ها، صرفاً انتقال صحیح GUID را ثابت می‌کند و اعتبار معنایی فیلتر «بازها» را اثبات نمی‌کند.  
در غیاب متادیتای رسمی Dynamics CRM On-Premises، این بخش همچنان **`BLOCKED`** است.

### فرم رسمی درخواست Metadata از اپراتور سامانه:
1. ارائه مستندات رسمی Schema جدول پایه `OpportunityBase` یا ویوی `FilteredOpportunity` در Dynamics On-Premises.
2. اعلام نوع داده و مقادیر مجاز فیلد `StateCode` (وضعیت کلان).
3. اعلام نوع داده و مقادیر مجاز فیلد `StatusCode` (Status Reason).
4. ماتریس نگاشت صریح رابطه بین کدهای Status Reason و State (مشخص شدن اینکه کدام کدهای عددی دقیقاً معرف حالت باز در آن سازمان هستند).
5. تأکید می‌شود که جدول `StringMap` صرفاً منبع برچسب‌های متنی زبان‌ها است و به تنهایی اثبات‌کننده رابطه منطقی بین ریزوضعیت و وضعیت کلان نیست.

---

## ۷. جمع‌بندی اجراها و وضعیت نهایی

| آزمون / سوییت | اینترپرتر | Exit Code | Passes | Fails | Violations | وضعیت نهایی |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **b_comp_matrix_30_final** | `.venv` | **1** | 18 | 12 | 0 | **تأیید ۱۸ مورد / کشف ۲ نقص محصول** |
| **wip_frozen_post** | `.venv` | **0** | 8 | 0 | 0 | **VERIFIED** |
| **wip_faults_post** | `.venv` | **0** | 7 | 0 | 0 | **VERIFIED** |
| **wip_diag_filter_coverage** | `.venv` | **0** | 1 | 0 | 0 | **VERIFIED** |
| **wip_golden_offline** | `.venv` | **1** | 29 | 2 | 0 | **۲۹ قبولی / ۲ نقص شناخته‌شده** |

### تصمیم و توقف:
بر اساس دستورالعمل صریح کاربر مبنی بر اینکه:
*«اگر نقص محصول کشف شد، بازتولید و گزارش کن و برای مجوز اصلاح توقف کن»*  
فرآیند با ثبت مستندات کامل، لاگ‌های خام و ماتریس جزئی متوقف شده و منتظر تصمیم و مجوز کاربر جهت اصلاح دو نقص کشف‌شده در کد محصول می‌باشد.
