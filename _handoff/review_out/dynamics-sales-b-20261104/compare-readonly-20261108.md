# گزارش بررسی امکان بازگشت کم‌ریسک (فقط‌خواندنی، بدون اصلاح)
**تاریخ بررسی:** ۲۰۲۶-۱۱-۰۸ (۱۸ آبان ۱۴۰۵) — ساعت ۲۱:۱۵ به وقت تهران  
**هدف:** تعیین نسخهٔ قبلی قابل مقایسه برای تحلیل دو باگ ارجاع ترتیبی و نقش مالک/مشتری بدون تغییر در وضعیت سیستم.

---

## ۱. انجام‌شده با شاهد

### ۱) وضعیت فعلی مخزن و مقایسه با سرویس فعال 18004
- **وضعیت مخزن (Worktree):** `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree`
  - شاخه: `codex/dialogue-time-stage2-20261103`
  - وضعیت: کاملاً پاک (`working tree clean`)؛ خروجی `git status -s` خالی است و هیچ تغییر commitنشده‌ای وجود ندارد.
  - HEAD فعلی مخزن: `2b9b981` (`fix(badge): add executed_model and executed_provider to TurnPlan dataclass`).
- **وضعیت سرویس فعال 18004:**
  - وضعیت سرویس: **روشن و پاسخگو** (`running: true`, `ready: true`, PID: `7180`).
  - شناسه بیلد فعال روی سرور: `f72df3719937dd85` (`loaded_code_verified: true`).
  - متادیتا و مانیفست بیلد لودشده: بر اساس فایل `builds/f72df3719937dd85.json`، سرور با کامیت مبنای `4ec2e59` راه‌اندازی شد و فایل‌های تغییریافته برای نمایش مدل روی دیسک قرار داشتند که بلافاصله پس از راه‌اندازی در کامیت `2b9b981` ثبت شدند. بنابراین HEAD مخزن دقیقاً یک کامیت جلوتر از شناسهٔ ثبت‌شده در مانیفست راه‌اندازی است، اما کد لودشده در حافظه سرور دارای همان منطق `2b9b981` می‌باشد.
- **وضعیت پورت‌ها:**
  - پورت **18004**: در حالت **LISTEN** توسط پردازش PID `7180` (سرویس داینامیکس فعال).
  - پورت **18005**: **کاملاً آزاد و خاموش** (هیچ پردازشی روی این پورت شنود نمی‌کند).
- **۲۰ کامیت اخیر مخزن (`git log --oneline -20`):**
  ```text
  2b9b981 fix(badge): add executed_model and executed_provider to TurnPlan dataclass
  4ec2e59 fix(groq): stabilize gpt-oss-120b execution and error reporting
  1765236 fix(budget): isolate interactive owner session from acceptance ceiling
  9e00125 fix(badge): show true executed provider and model with fallback indicators
  0fd92df fix(errors): unmask provider and contract errors with truthful user messages
  1620a17 fix(routing): use selected model across turn, remove silent local fallback for cloud, and match profile by id
  08d5d2b docs: update HANDOFF with incident fix and running server PID 14844
  083c9a1 fix(budget): activate fix-20261107d mission allowance and return truthful error on exhaustion
  0f66d4d docs: update HANDOFF with build f92684623511a712 on 18004
  be4391a fix(owner): bind default local model to provider factory and fallback invalid stored profiles without 403
  85995c4 docs: update HANDOFF for fix-20261107d with running server 18004
  cdb685d fix(dialogue): local default model, midsession model comparison and full list resolution
  c4f63a5 owner-authorized budget delta fix-20261107d
  d6cbb6c fix(dialogue): validate status_choices in proposal to catch AGENT_STATUS_ENTITY_INVALID
  ce1d2a6 fix(dialogue): constrain date_period enum to none when no temporal phrase in question
  694f805 fix(dialogue): prevent unwarranted date_period assumption and bypass expensive local repair on invalid proposal
  fafdd8f fix(dialogue): validate semantic invariants in proposal to enable graceful fallback and remove debug trace
  119b98c fix(dialogue): initialize inactive before show_all branch
  3849f7d fix(dialogue): ensure coordinator_snapshot and prev_sql fallback for full list followup
  71a69e2 fix(dialogue): propagate UI model, support layout transliteration, preserve followup filters, and clarify zero-doc results
  ```

---

### ۲) بررسی دو نامزد مقایسه: `eb10741` و `d6cbb6c`

| شاخص | نامزد ۱: `eb10741` | نامزد ۲: `d6cbb6c` |
| :--- | :--- | :--- |
| **تاریخ و زمان ثبت** | شنبه ۱۷ آبان ۱۴۰۵، ساعت ۱۲:۳۵:۴۷ (+0330) | شنبه ۱۷ آبان ۱۴۰۵، ساعت ۱۵:۰۱:۳۳ (+0330) |
| **عنوان کامیت** | `fix(dialogue): safe float comparison and sum formatting, remove tuple return, and add typo tolerance` | `fix(dialogue): validate status_choices in proposal to catch AGENT_STATUS_ENTITY_INVALID` |
| **فاصله تا HEAD فعلی** | **۲۱ کامیت قبل از HEAD** | **۱۳ کامیت قبل از HEAD** |
| **شاهد مالک از قبل** | زنجیرهٔ «دومیه» در مرورگر درست کار می‌کرد. | نتایج «۹ تیکت باز» و «ساتین ۰ فاکتور» با SSMS تطبیق داشت. |
| **گزارش یا تست ثبت‌شده** | فایل `HANDOFF.md` در کامیت `c6cc317` (اجرای زنده ۱۵ سناریوی گیت پذیرش روی 18004: ۱۳ سناریو done، ۲ clarify، ۰ خطای SQL). | فایل `live-report-fix.md` روی بیلد `9f43bd7d4a17201b` (پاس شدن آزمون‌های اعتبارسنجی وضعیت موجودیت‌ها). |
| **ارزیابی سلامت سایر بخش‌ها** | **نامزد مقایسه؛ سلامت احراز نشده** (فاقد فیکس‌های بعدی مسیریابی مدل، رفع خطای 403 پروفایل و جداسازی بودجه). | **نامزد مقایسه؛ سلامت احراز نشده** (فاقد فیکس‌های تفکیک بودجه مالک، پایدارسازی Groq و خطایابی صریح). |

---

### ۳) کالبدشکافی کد و شواهد قطعی Trace برای دو باگ گزارش‌شده

#### باگ اول: ارجاع ترتیبی («اولی» به ردیف نهم وصل شد، و «دومی» خطا داد یا context را گم کرد)
1. **فهرست نمایش‌داده‌شده و ترتیب IDها کجا ذخیره می‌شود؟**
   - در فایل `backend/app/sql_agent/incident_natural.py` تابع `result_reference(result, snapshot, turn)`:
     شناسه‌های یکتای GUID رکوردهای برگشتی دقیقاً به همان ترتیبی که در `table['rows']` هستند در فیلد `row_ids` ذخیره می‌شوند و یک شناسهٔ یکتای `result_id` برای آن نوبت تولید می‌شود.
   - در فایل `backend/app/services/chat_service.py` متد `commit_owner_turn` (خطوط ۱۹۱۵ تا ۱۹۱۹):
     این متادیتا درون `state['row_reference']` و `state['last_list']` در کانتکست سشن (`_contexts[session_id]['dialogue_v1']`) ثبت می‌شود.
2. **اوردینال چطور حل می‌شود؟**
   - به دو شیوه:
     - در لایهٔ قوانین زبانی (`incident_natural.py:ordinal`): کلمات «اولی»، «دومی»، «سومی» به ترتیب به ایندکس‌های `0`، `1`، `2` مپ می‌شوند.
     - در لایهٔ مدل هوشمند (`conversational_agent.py` خط ۲۸۱): مقدار اسلات ارجاعی به صورت ۱-مبنا دریافت شده و ایندکس صفر-مبنا به صورت `index = ref - 1` محاسبه می‌شود.
     - سپس تابع `read_ordinal(reference, index, ...)` شناسهٔ رکورد موردنظر را با `reference['row_ids'][index]` استخراج کرده و کوئری مجزای پارامتری `WHERE [IncidentId] = ?` را برای همان رکورد اجرا می‌کند.
3. **آیا پاسخ تک‌ردیفی فهرست را جایگزین می‌کند؟**
   - **پاسخ تفصیلی با استناد به کد:**
     - اگر پاسخ تک‌ردیفی از جنس جزئیات رکورد باشد (`route='ROW_DETAIL'` و `answer_type='detail'`): خیر؛ طبق خطوط ۱۹۱۷-۱۹۱۹ `chat_service.py`، رفرنس فهرست قبلی دست‌نخورده باقی مانده و فقط `current_record` اضافه می‌شود.
     - **اما اگر پرسش جدیدی از جنس لیست (`answer_type='list'`) باشد که خروجی آن به طور طبیعی ۱ ردیف داشته باشد (مثلاً جستجوی یک رکورد خاص یا قدیمی‌ترین تیکت): بله!** طبق خطوط ۱۹۱۵-۱۹۱۶ `chat_service.py`، رکورد تک‌ردیفی جدید در `state['row_reference']` می‌نشیند و کل فهرست ۹ تایی قبلی را رونویسی (Overwrite) می‌کند!
4. **شاهد قطعی از لاگ‌های Trace مرورگر امروز (سشن `7255568c8b22` بین ۲۰:۱۵ تا ۲۰:۵۵ تهران):**
   - **نوبت ۳ (ساعت ۲۰:۱۶ تهران):** پرسش تیکت‌های باز اجرا شد و ۹ ردیف برگشت (`list_rows = 9`).
   - **نوبت ۴ (ساعت ۲۰:۳۲ تهران — ۱۶ دقیقه بعد):** کاربر ارجاع ترتیبی زد، اما چون زمان سپری‌شده از ۹۰۰ ثانیه (سقف TTL=15 دقیقه در خط ۱۳۵ `incident_natural.py`) بیشتر شده بود (`16m > 15m`)، خطای انقضای مرجع رخ داد (`row_read_unavailable`).
   - **نوبت ۵ (ساعت ۲۰:۳۵ تهران):** کاربر پرسشی مطرح کرد که SQL با مرتب‌سازی صعودی (`ORDER BY CreatedOn ASC`) تولید کرد و **۱ ردیف** بازگرداند (قدیمی‌ترین تیکت باز که دقیقاً تیکت شماره ۹ فهرست اولیه بود). این پاسخ چون ماهیت لیستی داشت، در خط ۱۹۱۵ جایگزین `row_reference` شد و طول فهرست فعال به **۱** تغییر یافت (`list_rows = 1`)!
   - **نوبت ۷ (ساعت ۲۰:۳۹ تهران):** کاربر دستور «اولی» داد. سیستم به فهرست فعال رجوع کرد که فقط ۱ عضو داشت؛ بنابراین عضو اول آن (همان تیکت نهم از لیست اولیه) را خواند!
   - سپس وقتی کاربر دستور «دومی» داد، چون طول فهرست فعال ۱ بود، ایندکس ۱ خارج از بازه شناخته شد (`index >= len(row_ids)`) و با خطای خارج از محدوده متوقف شد.
   - **نتیجه Diff:** فایل‌های `incident_natural.py` و `conversation_flow.py` در منطق هسته اوردینال بین `eb10741`، `d6cbb6c` و `HEAD` یکسان هستند؛ علت رفتار مشاهده‌شده، رونویسی کانتکست فهرست با کوئری تک‌ردیفی نوبت ۵ در جریان مکالمه بوده است.

---

#### باگ دوم: مالک/مشتری («تیکت‌های خانم خراسانی» به مسیر مشتری رفت)
1. **نام شخص کجا به مشتری یا مالک نگاشت می‌شود؟**
   - در `backend/app/sql_agent/local_role_read.py` تابع `incident_role(question)`:
     رگکس صریحاً به وجود کلمات کلیدی «مالک» یا «مسئول» در خود متن سؤال نیاز دارد (`(?P<role>مالک|مسئول|مشتری|شرکت)`). وقتی کاربر می‌گوید «تیکت‌های خانم خراسانی»، کلمهٔ «مالک» در متن نیست؛ در نتیجه تابع رگکس `None` برمی‌گرداند و کار به مدل زبانی واگذار می‌شود.
   - در پرامپت سیستم مدل زبانی (`conversational_agent.py` خط ۶۵):
     دستورالعمل پرامپت نوشته است: `"For person names with opportunities or leads (sales rep/internal owner), use role=owner. For company/customer names, use role=customer."`
     در این پرامپت قید نشده که اشخاص مرتبط با تیکت (Incident) می‌توانند `role=owner` باشند؛ لذا مدل زبانی با دیدن نام شخص در کنار تیکت، اسلات `role: customer` را برمی‌گرداند.
   - در `backend/app/sql_agent/owner_tools.py` خطوط ۶۴۴ تا ۶۵۰:
     تنها در صورتی که `p['role'] == 'owner'` باشد، تابع `answer_owner` برای تیکت فراخوانی می‌شود؛ در غیر این صورت (وقتی `role` مشتری یا نامشخص باشد)، اجرا به شاخهٔ `customer_read` هدایت می‌شود.
   - در `customer_read`: نام شخص در جدول مشتریان حقوقی (`dbo.Account`) جستجو می‌شود و چون شخص در این جدول نیست، پاسخی پیدا نمی‌شود.
2. **آیا فیلتر مالک برای Incident اصلاً وجود دارد؟**
   - **بله، فیلتر مالک برای تیکت‌ها به صورت کامل در دیتابیس و کد پیاده‌سازی شده است:**
     در `local_role_read.py` تابع `answer_owner`، فیلتر پارامتری بر روی ستون‌های مجاز `[dbo].[Incident].[OwnerId]` و `[OwnerIdName]` به صورت کاملاً امن نوشته شده است (`WHERE [OwnerId] = ? AND [StateCode] = 0`).
   - علت رخداد باگ این است که اگر کلمهٔ «مالک» به صراحت در سؤال ذکر نشود، ساختار فعلی آن را به اشتباه مشتری فرض کرده و در جدول Account جستجو می‌کند.
3. **شاهد قطعی از لاگ‌های Trace مرورگر امروز (نوبت‌های ۱۰ تا ۱۳ سشن `7255568c8b22` ساعت ۲۰:۴۹ تا ۲۰:۵۰ تهران):**
   - در لاگ‌های `semantic_slots` هر ۴ نوبت، مقدار اسلات ثبت‌شده `role: customer` است.
   - در لاگ‌های `native_sql_send` هر ۴ نوبت، کوئری ارسالی زیر ثبت شده است:
     ```sql
     SELECT TOP 0 [AccountId] AS redacted_identifier, [Name] AS name 
     FROM [dbo].[Account] 
     WHERE [Name] IN (?, ?) OR [Name] LIKE ?
     ```
   - **اثبات قطعی Trace:** سیستم نام «خانم خراسانی» را در جدول Account (مشتریان) جستجو کرده و چون رکوردی نیافته، وارد حلقهٔ ابهام/clarify شده است.

---

### ۴) بررسی امکان فنی اجرای موازی روی 18005 (صرفاً بررسی و تحلیل معماری)

1. **فهرست فایل‌های مشترک و نوشتنی (Shared & Writable Resources):**
   - **بودجه (Budget):** فایل‌های `acceptance-budget.json` و `acceptance-budget.lock` در پوشهٔ خروجی.
   - **لجر و متادیتا (Ledger & State):** پوشهٔ وضعیت ایزولهٔ مشخص‌شده در `isolated-state.json` (مسیر `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004`) شامل فایل تنظیمات `config.json`، فایل مانیفست بیلدها (`builds/*.json`)، کلیدهای کنترلی لانچر و سشن‌ها.
   - **لاگ و ترِیس (Trace):** فایل `owner-trace.jsonl` در زیرپوشهٔ `trace-18004`.
   - **فایل ثبت وضعیت پردازش پورت:** فایل `launch-18004.json` در حافظه محلی.
2. **چگونگی ثبت مجزای مصرف نسخهٔ قدیمی بدون خرابی 18004 و بدون دور زدن سقف:**
   - اگر قرار باشد سرویسی روی پورت 18005 اجرا شود، باید محیط ایزولهٔ اختصاصی داشته باشد:
     - متغیر محیطی `LUNATECH_OWNER_STATE_DIR` باید به یک پوشهٔ مستقل (مانند `sql-agent-sales-b-18005`) با فایل‌های ردیابی مجزا (`trace-18005\owner-trace.jsonl`) اشاره کند تا تداخل لاگ و نشست رخ ندهد.
     - برای بودجهٔ پذیرش تستی، یا باید فایل بودجهٔ مستقل (`acceptance-budget-18005.json`) با سقف مجزا تخصیص یابد، یا در صورت استفاده از فایل مشترک، با قفل انحصاری `msvcrt` و ثبت شناسهٔ صریح پورت در ورودی‌ها اقدام شود.
3. **انطباق کامل با تصمیم ۱۶ آبان مالک:**
   - بر اساس تصمیم ۱۶ آبان، استفادهٔ تعاملی مالک در مرورگر تنها در sink تشخیصی ثبت می‌شود و سقف‌های مأموریت تستی مانع استفاده کاربر نخواهد شد. این سازوکار از طریق تفکیک کوکی معتبر سشن مرورگر در میدل‌ور برقرار است و نیازی به دستکاری فایل‌های مشترک ندارد.
4. **تأیید انضباط امنیتی و فقط‌خواندنی:**
   - هر دو نسخهٔ قدیمی (`eb10741` و `d6cbb6c`) به طور کامل از اکانت پایگاه‌دادهٔ محدودشدهٔ `lunatech_local_reader` استفاده می‌کنند.
   - لایهٔ کاتالوگ و اعتبارسنجی فقط‌خواندنی (`SqlAgentReadOnlyClient`) در هر دو نسخه فعال است و امکان هیچ‌گونه تغییر، نوشتن، DDL یا دور زدن Whitelist وجود ندارد.
   - **اصل تفکیک مجوز:** ارسال به ارائه‌دهندهٔ ابری (LLM) تحت هیچ شرایطی به منزلهٔ مجوز دسترسی مستقیم SQL نیست؛ خروجی مدل همواره از گیت‌های اعتبارسنجی کاتالوگ معنایی عبور می‌کند.

---

## ۲. باقی‌مانده
- هیچ مورد بررسی‌نشده‌ای از کارت مأموریت باقی نمانده است. کلیه بندهای ۱ تا ۴ به صورت دقیق و مستند تحلیل شدند.

---

## ۳. مانع
- **هیچ مانعی برای تصمیم‌گیری وجود ندارد.** تمامی اطلاعات لازم از طریق تاریخچه گیت، کدهای منبع، لاگ‌های زندهٔ Trace امروز و ساختار فایل‌های سرور احراز و شفاف شده است.

---

## ۴. قدم بعدی
- **توقف طبق دستور و انتظار برای تصمیم و تأیید مالک محترم.**
- بسته به تصمیم مالک:
  - **گزینهٔ الف:** رفع حداقل و هدفمند دو باگ کشف‌شده روی کدهای فعلی (اصلاح شرط جایگزینی لیست در نوبت‌های تک‌ردیفی و اصلاح تفکیک نام مالک تیکت در لایه زبان/پرامپت).
  - **گزینهٔ ب:** آماده‌سازی یک محیط ایزولهٔ موازی و کاملاً مستقل روی پورت 18005 جهت مقایسهٔ عملکردی در صورت دستور صریح مالک.
