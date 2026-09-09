# REQUIREMENTS.md — نیازمندی‌ها و وضعیت

این فایل مرجعِ بخش «وضعیت فعلی» در `README.md` است: چه چیزهایی خواسته شده، چه چیزی تحویل شده و چه چیزی pending است.

## ۱) ماژول SQL-Agent — Text-to-SQL چند-نیتی با لوپ ترمیم (`app/sql_agent`)

### قرارداد پرامپت v2 (مصوب — 2026-09-02)

مدل با یک system prompt جامع (عیناً متن مصوب در `app/sql_agent/prompts.py`) در هر نوبت «فقط یک JSON» برمی‌گرداند:

```json
{"intent":"DATA|DOCS|CHAT","answer_type":"count|list|single_record|single_value|general","answer_fields":["ستون‌های نمایشی"],"sql":["حداکثر ۳ کوئری؛ برای CHAT/DOCS خالی"],"clarify":null}
```

- **مسیریابی (گام ۰):** CHAT (سلام/شوخی/«چه کارهایی…») و DOCS (آموزش/چگونگی) هرگز SQL تولید نمی‌کنند؛ فقط DATA اجرای کوئری دارد.
- **شِما (گام ۱):** فقط جدول incident با ۱۰ ستون مصوب (IncidentId, TicketNumber, Title, Description, CreatedOn, ModifiedOn, OwnerIdName, CustomerIdName, SubjectIdName, StateCode).
- **قواعد R1-R15:** مترادف‌ها، شمارش vs لیست، TOP 1 برای «آخرین»، صفت رکورد برتر، رتبه‌بندی، فیلترهای ترکیبی، زمان شمسی با لنگر TODAY_JALALI (هفته از شنبه، طول ماه‌ها ۳۱/۳۰/۲۹-۳۰)، چندخواسته‌ای تا ۳ کوئری، مقایسه دو شخص با SUM(CASE…)، LIKE N'%نام%'، فیلتر نکردن StateCode مگر صریح، داده خارج از شِما → clarify «این داده در CRM موجود نیست»، ایمنی (فقط SELECT/TOP/N''، subquery و ROW_NUMBER مجاز)، سؤال دنباله‌دار با HISTORY، و clarify فقط وقتی هیچ تفسیری ممکن نیست.
- **ورودی‌های runtime:** TODAY_GREGORIAN (UTC) و TODAY_JALALI (تبدیل با الگوریتم jdf — لنگر تأییدشده: 2026-09-02 = 1405/06/11) و HISTORY (نیت/سؤال نوبت قبل، per-session در حافظه).

### جریان اجرا (سمت agent)

1. LLM شماره ۱ → JSON فوق (با injection تاریخ/تاریخچه)
2. intent=CHAT/DOCS → بدون هیچ اجرایی؛ intent در meta برگردانده می‌شود تا لایهٔ chat مسیر عادی/DOCS را ادامه دهد
3. intent=DATA → هر کوئری آرایه (تا ۳) با validator پاس می‌شود (reject کل batch = بدون هیچ اجرا) و اجرا (read-only، timeout 15s، سقف ۲۰۰ ردیف)
4. پاسخ همهٔ result setها **با کد** ساخته می‌شود (formatter بر اساس answer_type؛ R9 اختلاف هم در کد) — هیچ LLM دیگری صدا زده نمی‌شود
5. خطای اجرا → correction slot آزاد؟ → یک LLM ترمیم (کل آرایه) → یک راند اجرای دیگر؛ وگرنه پیام شکست تمیز
6. نتیجهٔ خالی → «یافت نشد.» بدون LLM اضافه

### سقف‌ها

- correction slot per-request: فقط یکی — بین «retry تولید JSON» و «repair اجرا» مشترک؛ هرگز هر دو
- حداکثر ۲ فراخوانی LLM در هر سؤال (تولید + حداکثر یک اصلاح) — فراخوانی تحلیل جدا دیگر وجود ندارد
- حداکثر ۳ کوئری در هر تولید (`SQL_AGENT_MAX_QUERIES`) و حداکثر ۲ راند اجرا (اولیه + یک ترمیم)
- کوئری مخرب: بدون هیچ اجرایی، پیام شکست امن

### وضعیت

| قلم | وضعیت |
|-----|-------|
| `validator.py` با sqlglot (tsql)، تک-statement، blacklist، ممنوعیت `;`، اجبار TOP 200 | انجام شد |
| `executor.py` روی `SqlClient` مشترک read-only | انجام شد |
| `prompts.py` — پرامپت v2 چند-نیتی + TODAY/HISTORY + ۱۵ نمونه + پرامپت ترمیم آرایه‌ای | انجام شد |
| `agent.py` — کنترل جریان چند-نیتی + correction slot + تاریخچهٔ session | انجام شد |
| `formatter.py` — پاسخ فارسی بر اساس answer_type (count/single_value/single_record/list/general + اختلاف R9) | انجام شد |
| `log.py` — JSONL ساختاریافته در `data/logs/sql_agent.jsonl` | انجام شد |
| `scripts/generate_schema.py` + `schema.md` (مرجع تفصیلی؛ پرامپت شِمای فشردهٔ خودش را دارد) | انجام شد |
| تست‌های unit در `backend/test_sql_agent.py` — ۲۰ تست: سقف‌ها (a-d)، مسیریابی CHAT/DOCS/clarify/R12 (e-h)، batch چندکوئری‌ای (i)، نتیجه خالی (j)، لنگر جلالی، validator (۱۰)، formatter (۶) | انجام شد — ALL PASS |
| اتصال SQL-Agent به روتر/چت‌سرویس — routeهای قطعی/RAG حفظ شدند؛ fallback نهایی → SQL_AGENT؛ مصرف `meta.intent`/clarify | انجام شد |
| تست integration با DB واقعی (۵ سؤال تحلیلی) | **pending** — نیازمند محیط سرور |
| یادآوری DBA برای login فقط-خواندنی اختصاصی (`SQL_AGENT_READONLY_DSN`) | مستند شد — اجرا بر عهدهٔ DBA |

### الزامات زیرساختی A1-A3

| الزام | پیاده‌سازی |
|---|---|
| A1: fallback SQL-Agent بدون حذف routeهای قطعی/RAG | `question_router.py` → fallback نهایی `SQL_AGENT` و `chat_service.py` → `_maybe_answer_sql_agent` |
| A2: parser/validator بعد از مدل | `validator.py`: SELECT/WITH تک‌دستور، allowlist جدول `incident` و ۱۰ ستون، allowlist syntax از AST، رد `; -- /* */` و کلمات ممنوع مصوب |
| A3: ثبت question + SQL + علت برای validator rejection | `agent.py`: پیام WARNING `[SQL_AGENT] validator_rejected question=... sql=... reason=...` + attempt در JSONL |

### تاریخ‌های نسبی deterministic

- مبنای هفته: **ایرانی، شروع شنبه**.
- عبارت‌ها: امروز، دیروز، این هفته/هفته جاری، هفته گذشته/قبل، این ماه/ماه جاری، ماه گذشته/قبل، N روز اخیر.
- `QuestionRouter` بازهٔ نیمه‌باز `start_date/end_date` را در Python تولید و در `RouteDecision.params` قرار می‌دهد.
- `IncidentSqlService.get_incident_count_by_date_range` فقط SQL ثابت و پارامترهای ODBC (`?`) استفاده می‌کند؛ متن خام کاربر وارد SQL نمی‌شود.
- پوشش تست: unit برای همهٔ variationها، تست پارامتری client و `test_relative_date_e2e.py` برای route → SQL → پاسخ عدد صحیح.

## ۱.۵) رفع رگرسیون‌های روتر/RAG و پذیرش زنده (2026-09-03)

هدف: رفع باگ‌های مسیریابی/پیش‌فرض/RAG معنایی/کیفیت پاسخ بدون شکستن تحلیل‌های SQL که کار می‌کردند.

### وضعیت باگ‌ها

| # | باگ | ریشه | رفع | تست |
|---|-----|------|-----|-----|
| A | «آخرین تیکت» ۵ ردیف می‌داد | `extract_limit(default=5)` مشترک بود و هر عددی در جمله را می‌خواند | `extract_latest_limit()` (عدد فقط چسبیده به «آخرین»/موضوع، وگرنه TOP 1) + `INCIDENT_LATEST_FIELD_SQL` + `latest_incident_field()` + رندر تک‌رکورد | live 12-16، offline `test_router_fixes.py` |
| B | گفت‌وگوی عمومی chunk تیکت می‌کشید | `_DIRECT_CHAT_RE` یک `fullmatch` روی لیست بستهٔ کوچک بود | `_GREETING_RE`/`_CAPABILITY_RE`/`_JOKE_RE`/`_SMALLTALK_RE` + اعمال verdict `GENERAL` روی gate خودِ retrieval در `ask` و `stream_ask` | live 1-3، stream 1-3 |
| C | سؤال معنایی با عدد/لیست بی‌ربط پاسخ می‌گرفت | به `SQL_AGENT` می‌افتاد و آن یک `GROUP BY OwnerIdName` تولید می‌کرد | route جدید `INCIDENT_SEMANTIC_SQL` + `search_incidents()` (LIKE پارامتری) + شواهد RAG + خلاصهٔ روان فارسی | live 30-31 |
| D | تیکت جعلی پیام مبهم می‌داد | متن «پیدا نشد» شمارهٔ تیکت و روش را ذکر نمی‌کرد | پیام صریح‌تر در `format_ticket_answer` | live 11 |
| E | مترادف‌های «تعداد کل» شکست می‌خوردند | «کل/CRM/دیتابیس» به‌عنوان نشانهٔ سؤال تحلیلی تفسیر و به Text-to-SQL فرستاده می‌شد | scope کل اکنون `count_all` را تقویت می‌کند؛ فقط بازهٔ زمانی یا گروه‌بندی/رتبه‌بندی وتو می‌کند | live 4-5 |
| F | رمز داخل Description بازگو می‌شد | هیچ ماسکی روی فیلدهای متنی نبود | `mask_secrets()` + اعمال در همهٔ formatterهای incident | live 10 |
| G | چندخواسته‌ای‌ها باید حفظ می‌شدند | «۱۰ مشتری برتر» و «میانگین» به Text-to-SQL می‌رفتند و رد می‌شدند | `format_top_customers_sum_answer` (جمع در کد)، `INCIDENT_OWNER_COMPARE_SQL`، `INCIDENT_AVG_CUSTOMER_SQL`، `INCIDENT_CUSTOMER_SUMMARY_SQL`، `INCIDENT_TOP_OWNERS_YEAR_SQL`، `INCIDENT_DATE_LIST_SQL` | live 20-29 |
| — | کرش Text-to-SQL | `incident_text_sql.py` تابع `_qi` (متد کلاس) را ماژول‌سطح صدا می‌زد → `AttributeError` بعد از اجرای موفق | استفاده از `self._table()` | live 24-26 |

### routeهای قطعی اضافه‌شده

| route | ابزار | خروجی |
|---|---|---|
| `INCIDENT_LATEST_FIELD_SQL` | `latest_incident_field()` | TOP 1 + یک فیلد (شرکت/مالک/عنوان/تاریخ/شماره) |
| `INCIDENT_DATE_LIST_SQL` | `list_by_date_range()` | لیست تیکت‌های بازه (نه فقط تعداد) |
| `INCIDENT_AVG_CUSTOMER_SQL` | `average_incidents_per_customer()` | کل ÷ مشتری متمایز، محاسبه در کد |
| `INCIDENT_CUSTOMER_SUMMARY_SQL` | `customer_summary()` | تعداد + آخرین تیکت یک مشتری |
| `INCIDENT_TOP_OWNERS_YEAR_SQL` | `top_owners_in_year()` | رتبه‌بندی مالک محدود به یک سال |
| `INCIDENT_OWNER_COMPARE_SQL` | `count_by_owner()` ×۲ | مقایسه دو مالک + اختلاف در کد |
| `INCIDENT_SEMANTIC_SQL` | `search_incidents()` + RAG | خلاصهٔ فارسی از تیکت‌های واقعاً مرتبط |

همهٔ کوئری‌های جدید فقط-خواندنی، `TOP`-محدود و کاملاً پارامتری (`?`) هستند؛ هیچ متن کاربری داخل SQL درج نمی‌شود.

### نتیجهٔ تست پذیرش

| مجموعه | نتیجه |
|---|---|
| `scripts/live_test_suite.py` (۳۲ سؤال، API زنده، `provider_mode=cloud`) | **۳۲/۳۲ PASS** |
| `scripts/live_stream_check.py` (SSE) | **۷/۷ PASS** |
| `backend/test_router_fixes.py` (offline) | PASS |
| `test_routing_safety.py` / `test_incident_sql_tools.py` / `test_incident_text_sql.py` / `test_sql_agent.py` / `test_relative_date_e2e.py` / `test_stream_error_mapping.py` | PASS (بدون رگرسیون) |

انتظارات قدیمی سه تست موجود به‌خاطر بهبود عمدی رفتار به‌روزرسانی شد و دلیلش در کامنت کنار هر مورد ثبت شده است:
«میانگین هر مشتری» → `INCIDENT_AVG_CUSTOMER_SQL`، «مشکلات مربوط به…» → `INCIDENT_SEMANTIC_SQL`، و متن «تیکت جدیدتر» → «تیکت آخر».

## ۱.۶) پاک‌سازی کد و فایل‌های اضافی (2026-09-03)

روش: برای هر قلم، کل ریپو (`*.py`, `*.jsx`, `*.js`, `*.md`, `*.bat`, `*.ps1`, `*.json`) جست‌وجو شد و فقط اقلامی حذف شدند که **صفر ارجاع** داشتند. پوشهٔ `deployment/package/` از شمارش ارجاع‌ها کنار گذاشته شد چون خودش یک کپی تولیدشده است. پیش از حذف، backup کامل سورس گرفته شد (ریپو هیچ commit ندارد، پس بازگشت با git ممکن نبود).

| قلم | وضعیت | شاهد |
|---|---|---|
| `frontend/src/components/RagPanel.jsx` | حذف شد | صفر import؛ رشتهٔ `RagPanel` در باندل build وجود نداشت |
| `indexTable()` / `ragQuery()` در `api.js` | حذف شد | تنها مصرف‌کننده `RagPanel` بود |
| `backend/app/models/` | حذف شد | پکیج خالی ۲ بایتی، صفر ارجاع |
| `backend/inspect_incident.py` | حذف شد | تنها ارجاع، docstring خودش بود |
| `run_backend.bat` | حذف شد | تکرار `start_backend.bat`، صفر ارجاع |
| `START_ALL.bat` | حذف شد | زیرمجموعهٔ `build_frontend.bat`، صفر ارجاع |
| `backend/data/files.json` | حذف شد | `config._resolve_paths()` مسیر را همیشه روی `PROJECT_ROOT` rebase می‌کند؛ این مسیر غیرقابل‌دسترس بود |
| `data/tfkeras_install.log` | حذف شد | صفر ارجاع |
| `deployment/schemas/crm.md` | حذف شد | SHA256 برابر با `schema.md`؛ `generate_schema.py` فقط اصل را می‌نویسد پس کپی drift می‌کرد |
| `DEPLOYMENT_REPORT.md` | حذف شد | گزارش تاریخی با تاریخ ثابت و وضعیت کهنه |
| `deployment/package/` | حذف شد | کپی قدیمی سورس بدون رفع باگ‌های امروز — خطر deploy کد باگ‌دار |

**ویرایش‌های همراه (تا چیزی نشکند):** `deployment/smoke_test.py:66` دیگر `crm.md` را assert نمی‌کند · `deployment/create_package.ps1` دیگر `DEPLOYMENT_REPORT.md` را کپی نمی‌کند · `deployment/README.md` و `backend/app/sql_agent/prompts.py` به `schema.md` ارجاع می‌دهند.

**عمداً نگه داشته شد:** `providers/gemini.py` + `anthropic.py` (در `factory.py` ثبت و در `.env.example` مستند) · `rag/vectorstore.py` (fallback واقعی Chroma) · `analytics/pandas_engine.py` (مسیر فایل جدولی زنده) · `api/dashboard.py` + `services/dashboard.py` (router مانت، از `chat_service` صدا زده می‌شود) · `SentenceTransformerEmbedding` قدیمی · `start_frontend.bat` · `diagnose_server.bat` + `backend/diagnose.py` · هر ۸ endpoint زیر `/api/rag/`.

**اعتبارسنجی پس از حذف:** `compileall` PASS · ۷ تست offline PASS · `npm run build` PASS (هش باندل بدون تغییر ⇒ کد حذف‌شده واقعاً مرده بود) · `deployment/smoke_test.py` ۵/۵ PASS · بازتولید بستهٔ deploy PASS (و این بار **شامل** رفع باگ‌های امروز) · تست زندهٔ ۳۲ سؤال **۳۲/۳۲ PASS** · SSE **۷/۷ PASS**.

## ۲) نیازمندی‌های تاریخی (تحویل‌شده)

- ابزارهای قطعی Incident (تیکت دقیق/شمارش/آخرین/مالک/مشتری/تاریخ) — انجام شد
- رفع رگرسیون‌های روتر A-G + ماسک اطلاعات حساس + مسیر معنایی — انجام شد (بخش ۱.۵)
- Global SQL Analytics سراسری با schema discovery زنده — انجام شد
- مسیر HYBRID (SQL + روایت RAG) — انجام شد
- RAG فارسی با BGE-M3 + ChromaDB — انجام شد
- استقرار Windows/IIS + بستهٔ انتقال (`deployment/create_package.ps1`) — انجام شد

## ۳) فاز جدید (2026-09-06): slot-filling + ماه‌های شمسی

### قابلیت ۱: slot-filling (ellipsis)
- «امروز چند تیکت ثبت شده است؟» + «دیروز چی» → تعداد دیروز.
- «...» + «نیرو فراب چطور؟» → شمارش مشتری نیرو فراب (از طریق `resolve_entity` موجود).
- هوک در `ChatService.ask`/`stream_ask` بعد از شکست مسیرهای قطعی (`SQL_AGENT`/`CLARIFY`) و قبل از تحویل به SQL-Agent.

**محدودیت شناخته‌شده:** بازسازی تاریخ/entity به صورت «کانونیکال» است
(کاندید date→«X چند تیکت ثبت شده است؟»، کاندید entity→«X چند تیکت دارد؟»).
اگر سؤال قبلی LIST-محور بود («تیکت‌های امروز را لیست کن»)، فعل «لیست» در بازسازی
حفظ نمی‌شود و به شمارش تبدیل می‌شود. حفظ فعلِ دقیقِ قبلی به فاز ۳ موکول است.

**محول به فاز ۳:** اسلات «verbose» («کامل بنویس») — مسیرهای قطعی (تیکت/شمارش/…)
با formatter ثابت رندر می‌شوند و واکنشی به «کامل» ندارند، بنابراین بازسازی verbose
در این فاز پیاده‌سازی نشد (`fill_slots` برای fragment صرفاً-verbose «پیدا نشد»/None می‌دهد).

### قابلیت ۲: ماه‌های شمسی نامی
- نگاشت ۱۲ نام ماه فارسی (`timefilter.JALALI_MONTHS`) + `jalali_month_range()`:
  «از اول X تا امروز»، «در ماه X»، «X گذشته»، «از X تا Y»، «N ماه اخیر»،
  «از اول X سال گذشته». مرزها با قواعد ۳۱/۳۰/۲۹-۳۰ و نیمه‌شب.
- نرمال‌سازی «شهريور» (ي/ی) و «آبان»/«ابان» (آ/ا).
- کلمات زمانی + نام ماه‌ها از entity-candidate کنار گذاشته شدند (مسیر تاریخ قبل از entity).

## ۴) تعریف «تمام‌شده»

یک قلم فقط وقتی «انجام شد» است که تست مربوطه‌اش (اسکریپت مستقل با assert در `backend/test_*.py`) پاس شود؛ تست‌های زندهٔ SQL/LLM فقط روی سرور معتبرند و تا آن موقع `NOT VERIFIED ON SERVER` هستند.

## ۵) قاعدهٔ طلایی (ثبت‌شده)

**«غیبتِ شرط = پیش‌فرضِ امن، نه نبودِ شرط»** — هیچ فیلتر/بازه‌ای نباید به‌خاطر
optional بودنش حذف شود؛ وقتی شرطی غایب است باید یک پیش‌فرضِ امن در نظر گرفته شود،
نه اینکه شرط به‌کل حذف و کوئری بدون لایهٔ محافظ اجرا شود. این قاعده در
`resolve_entity` (گارد no-match)، `date_range_count` (بازهٔ نیمه‌باز) و مسیرهای
قطعی شمارش «اگر نام وجود داشت ولی ۰ ردیف → پیدا نشد، نه کوئری بی‌فیلتر» اعمال می‌شود.

## ۶) فاز ۳ (2026-09-07): ماسک username، اعتبارسنجی CAS، برچسب single_value، مسیر DEFINITION و جدول-آگنوستیک

### کار ۱ — ماسک username (در کنار password)
`mask_secrets` حالا فرم‌های username (`username | user name | user | نام کاربری | یوزر`) را هم ماسک می‌کند:
- فرم صریح `key:value` (`username: shayan`) همیشه ماسک می‌شود (لایهٔ سه‌گانه).
- فرم bare (`یوزر shayan`) فقط وقتی ماسک می‌شود که یک password/secret هم در همان متن باشد؛ «این یوزر دسترسی ندارد» ماسک نمی‌شود (ضد over-masking).

### کار ۲ — اعتبارسنجی ارجاع CAS در پاسخ LLM
`_validated_ticket_answer(text, valid_tickets)` در مسیرهای SEMANTIC/HYBRID اعمال می‌شود: هر `CAS-…` که در evidence نباشد حذف (و اگر ارقامش با یک تیکت واقعی یکسان بود به آن جایگزین) می‌شود.

### کار ۳ — برچسب single_value
`format_results(..., entity=None)` برای `single_value`/`count` خروجی «`نام: مقدار واحد`» می‌دهد. مسیرهای قطعی نام کامل (از `resolve_entity`) را دارند؛ مسیر sql_agent فقط candidate را دارد (محدودیت شناخته‌شده — نام کامل در آن مسیر اجباری نیست).

### کار ۴ — مسیر DEFINITION
`QuestionRoute.DEFINITION` برای «اینسیدنت چیه / اسم این جدول چیه / تیکت یعنی چه» پاسخ ثابت توضیحی (بدون LLM) می‌دهد؛ ضد-برخورد با «آخرین/تعداد/چند/لیست + تیکت» و CAS و موضوع غیر allowlist (fall-through به sql_agent).

### کار ۵ — آماده‌سازی جدول-آگنوستیک
نگاشت دامنه (dict): `_DOMAIN_TABLES` (تیکت/اینسیدنت/case→incident) و `_DOMAIN_COLUMNS` (مالک/مسئول→owner، مشتری/شرکت→customer). متدهای جنریک `count_by/latest_by/top_by/date_range_count/resolve_candidate/distinct_values(table, col)` اضافه شد؛ متدهای incident فعلی delegate نازک هستند و رفتار دقیقاً حفظ است. هیچ جدول جدید/فایل `contract_sql.py` ایجاد نشد.

### کار ۶ — قاعدهٔ تسلیم در مرز
کاندید نامعتبر (خالی/فقط-نگارشی/یک‌کاراکتری/فقط-عدد) → `None` → مسیر داده‌ای تسلیم و سؤال به sql_agent می‌رود؛ «پیدا نشد» فقط برای entity معتبرِ غایب در DB است.

## ۷) فاز ۴.۱ (2026-09-09): پنج باگِ پوشش Z & ممنوعیت افتادن بی‌صدای فیلتر

### قاعدهٔ طلایی جدید (ثبت دائمی)
**«فیلتر معنایی که مسیر نمی‌تواند اجرا کند، هرگز سؤالِ ساده‌شده پاسخ نمی‌دهد.»**
وقتی سؤال شرط معنایی/چندجدولی دارد که ابزار قطعیِ تک‌جدولی نمی‌تواند اجرایش کند (مثل «بی‌جواب» = NOT EXISTS ، یا «یادداشت گذاشته» = GROUP BY نویسندهٔ AnnotationBase)، جوابِ ساده‌شده (مثلاً ۵۰۶ تیکتِ خام یا یک تیکت رندم) ممنوع است. فقط دو مسیر مجاز است:
1. مسیر درستِ چندجدولی (`sql_agent`) با کوئری واقعی؛
2. پیام صریح «این تحلیل فعلاً پشتیبانی نمی‌شود».

`«نتیجه‌ای یافت نشد» / عدد خام` هرگز نباید به‌جای فیلترِ افتاده ظاهر شود.

### باگ ۱ (بحرانی، فیلتر بی‌صدا)
- «کدام مشتری‌ها بیشترین تیکت بی‌جواب را دارند؟» → نباید top-مشتری قطعی (۵۰۶ خام)؛ باید sql_agent (NOT EXISTS روی annotation/activity) یا پیام صریح.
- «چه کسی بیشترین یادداشت روی تیکت‌ها گذاشته؟» → نباید تیکت رندم؛ باید GROUP BY نویسندهٔ AnnotationBase.
- فیکس: `_SEMANTIC_FILTER_TERMS` / `_ANNOTATION_AUTHOR_TERMS` در روتر → `SQL_AGENT`؛ few-shot در `prompts.py`.

### باگ ۲ (پسوند پرسشی چسبیده)
کلمات پرسشی/حرفی (چطور، چی بود، چی، و، را، از) از انتهای کاندید strip می‌شوند — همان قاعدهٔ «چندتاست»، این بار در resolve شرکت‌ها هم. «مدیران صنعت چطور» → «مدیران صنعت»؛ «خانه سرمایه و» → «خانه سرمایه».

### باگ ۳ (intent لیست-شرکت‌ها)
«شرکت‌هایی که/کسانی که ... ثبت کرده‌اند» + بازه → لیست متمایز شرکت‌ها (`GROUP BY customer`)، نه count. مسیر `COMPANY_LIST_SQL`.

### باگ ۴ (ترکیبی latest + thread)
«آخرین تیکت X و جوابش چی بود؟» → latest تیکت آن entity + thread همان تیکت در یک پاسخ. مسیر `LATEST_THREAD`.

### باگ ۵ (سقف متن آزاد)
متن آزاد فعالیت/یادداشت در 360 و thread سقف ~۳۰۰ کاراکتر + «…» می‌گیرد.


