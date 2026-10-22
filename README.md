# پلتفرم هوش مصنوعی سازمانی

## شروع کار ایجنت

پیش از شروع هر تسک، [دفترچهٔ تحویل ایجنت](docs/AGENT_HANDOFF.md)
را بخوانید. دفترچه نقطهٔ شروع است، نه جایگزین کد یا مجوز مالک.

## ۱) هدف پروژه

پلتفرم Enterprise AI برای CRM/ERP مبتنی بر **FastAPI + React** است که به دیتابیس Dynamics 365 CE On-Premise (SQL Server، `LunaGroup_MSCRM`) به‌صورت **فقط-خواندنی** وصل می‌شود و سؤالات فارسی کاربران را به درست‌ترین «موتور» روت می‌کند: ابزارهای SQL قطعی برای سؤالات دقیق/شمارشی، Text-to-SQL ایمن برای تحلیل‌های آزاد، RAG اسناد برای سؤالات محتوایی، و ترکیب SQL+RAG برای سؤالاتی که هم آمار واقعی و هم شرح روایتی می‌خواهند. پاسخ‌های آماری هرگز از بازیابی برداری (top-K) حدس زده نمی‌شوند؛ همیشه SQL Server منبع عدد است و خروجی هر مسیر با سقف‌های سختگیرانهٔ LLM/اجرا کنترل می‌شود.

## ۲) نقشه ماژول‌ها

```text
backend/
├── run_production.py            # ورودی production (uvicorn تک-worker برای SSE)
├── test_*.py                    # تست‌های مستقل (assert، بدون pytest) — پایین را ببینید
└── app/
    ├── main.py                  # FastAPI entry؛ مانت routerها زیر /api
    ├── api/                     # endpointها: chat.py (SSE)، health.py، files.py، rag.py، llm.py، dashboard.py
    ├── core/
    │   ├── config.py            # همهٔ تنظیمات از .env (pydantic-settings) — شامل بخش sql_agent
    │   ├── container.py         # DI و ساخت lazy سرویس‌ها
    │   └── logging_setup.py     # لاگ متنی چرخان در data/logs/backend.log
    ├── sql/
    │   ├── client.py            # SqlClient فقط-خواندنی (pyodbc، ReadOnly intent، timeout/row-cap، کش schema)
    │   └── safety.py            # validate_select — گارد مشترک ضد DML قبل از هر اجرا
    ├── sql_agent/               # ★ ماژول Text-to-SQL با لوپ ترمیم (سؤالات آزاد)
    │   ├── agent.py             # JSON چند-نیتی، تاریخ/HISTORY، اجرای batch و correction slot
    │   ├── validator.py         # sqlglot fail-closed + allowlist شِمای incident + گارد کامنت‌ها
    │   ├── executor.py          # اجرای محدودشده روی کانکشن read-only مشترک
    │   ├── formatter.py         # ساخت پاسخ فارسی از ردیف‌ها (بدون LLM)
    │   ├── prompts.py           # پرامپت‌های تولید/ترمیم/تحلیل + few-shot
    │   ├── log.py               # لاگ JSONL هر سؤال در data/logs/sql_agent.jsonl
    │   └── schema.md            # اسکیمای CRM (تولیدشده توسط scripts/generate_schema.py)
    ├── services/
    │   ├── chat_service.py      # ارکستراسیون chat (ask/stream_ask) و اتصال روتر به موتورها
    │   ├── question_router.py   # تشخیص intent با regex فارسی (بدون LLM)
    │   ├── incident_sql.py      # ابزارهای قطعی Incident (0 فراخوانی LLM)
    │   ├── incident_text_sql.py # Text-to-SQL تک‌جدولی فقط-incident (fallback تحلیلی)
    │   ├── sql_analytics.py     # Global SQL Analytics سراسری (چند جدولی)
    │   ├── table_rag_service.py # RAG روی رکوردهای SQL (اشتراک Chroma)
    │   ├── hybrid_router.py     # انتخاب provider بر اساس حالت/دستهٔ کاری
    │   ├── model_router.py      # قواعد انتخاب مدل (auto/local/cloud)
    │   └── ...                  # file_service، kb_builder، dashboard، progress، timefilter، ...
    ├── providers/               # base، ollama (local)، openai، gemini، anthropic، factory، model_catalog، embeddings
    ├── rag/                     # pipeline و chroma_store و chunker و clean
    ├── parsers/                 # PDF/TXT/DOCX/CSV/Excel
    └── analytics/               # موتور pandas برای فایل‌های جدولی
frontend/                        # React + Vite؛ SSE در src/services/api.js
scripts/
├── generate_schema.py           # تولید backend/app/sql_agent/schema.md از INFORMATION_SCHEMA (فقط-خواندن)
├── health_check.py              # بررسی سلامت کامل اجزا
└── server_acceptance.py         # تست پذیرش سرور (--direct-sql / --api)
deployment/                      # ★ نصب گام‌به‌گام، smoke_test پنج‌مرحله‌ای، run_server.ps1/.sh، قالب کانفیگ
data/logs/                       # backend.log (متنی چرخان) و sql_agent.jsonl (ساختاریافته)
REQUIREMENTS.md                  # نیازمندی‌ها و وضعیت هر قلم (ارجاع بخش ۶)
```

## ۳) جریان یک درخواست

```text
سؤال کاربر → question_router.classify()   (بدون LLM)
   │
   ├─ گفت‌وگوی عمومی (GENERAL): سلام / معرفی قابلیت‌ها / شوخی / احوال‌پرسی
   │      → مستقیم general chat؛ هیچ retrieval و هیچ منبع SQL/RAG ضمیمه نمی‌شود
   │      فراخوانی LLM: ۱
   │
   ├─ شماره تیکت دقیق / شمارش / آخرین / مالک / مشتری / تاریخ
   │      → ابزارهای قطعی incident_sql → SQL parameterized → پاسخ فارسی با کد
   │      فراخوانی LLM: ۰
   │      • «آخرین تیکت» بدون عدد ⇒ TOP 1 و رندر به‌صورت یک رکورد
   │      • «آخرین N تیکت» ⇒ TOP N و رندر به‌صورت لیست شماره‌دار
   │      • «شرکتِ/مالکِ آخرین تیکت» ⇒ TOP 1 + همان یک فیلد
   │      • مقایسهٔ دو مالک، میانگین هر مشتری، شمارش+آخرین تیکت یک مشتری،
   │        لیست تیکت‌های یک بازهٔ تاریخ، و «۱۰ مشتری برتر + مجموع» هم قطعی‌اند
   │      • رمز/توکن موجود در Description قبل از نمایش ماسک می‌شود (`mask_secrets`)
   │
   ├─ سؤال محتوایی/معنایی درباره تیکت‌ها (INCIDENT_SEMANTIC_SQL)
   │      مثل «مشکلات مربوط به دسترسی کاربران چه بوده است؟»
   │      → جست‌وجوی کلیدواژه‌ای پارامتری در Title/Description (شواهد قطعی)
   │        + بازیابی معنایی RAG (پوشش هم‌معنی‌ها)
   │        → خلاصهٔ روان فارسی فقط از همین شواهد
   │      فراخوانی LLM: ۱ (در صورت قطعی‌بودن LLM، لیست قطعی برگردانده می‌شود)
   │      هرگز با یک عدد خالی یا لیست بی‌ربط «آخرین تیکت‌ها» پاسخ داده نمی‌شود
   │
   ├─ سؤال تحلیلی فقط-incident (INCIDENT_TEXT_SQL)
   │      → LLM تولید SQL → validator سخت‌گیر → اجرا → پاسخ با کد
   │      فراخوانی LLM: حداکثر ۲ (تولید + یک retry)
   │
   ├─ آمار سراسری (GLOBAL_SQL_ANALYTICS)
   │      → schema discovery زنده → LLM تولید SQL → validate → اجرا
   │        → LLM پاسخ فارسی از نتایج
   │      فراخوانی LLM: حداکثر ۳ (۱-۲ تولید + ۱ پاسخ)
   │
   ├─ HYBRID (آمار + روایت)
   │      → مثل global، سپس RAG برای شواهد و یک LLM برای ترکیب
   │      فراخوانی LLM: حداکثر ۴
   │
   ├─ سؤال نامشخص پس از routeهای قطعی/RAG → ★ مسیر sql_agent / SQL-Agent
   │      ۱) LLM شماره ۱: با پرامپت v2 چند-نیتی → فقط یک JSON:
   │         {"intent":"DATA|DOCS|CHAT","answer_type":"count|list|single_record|single_value|general",
   │          "answer_fields":[...],"sql":["حداکثر ۳ کوئری"],"clarify":null}
   │         Context تزریق‌شده: TODAY_GREGORIAN + TODAY_JALALI (تبدیل با لنگر 1405/06/11) + HISTORY نوبت قبل
   │      ۲) intent=CHAT/DOCS → بدون هیچ اجرایی؛ intent در meta برای مسیریابی لایهٔ chat
   │      ۳) intent=DATA → validator (sqlglot، تک-SELECT، ممنوعیت «;»، اجبار TOP 200) هر کوئری آرایه؛
   │         reject کل batch = بدون هیچ اجرایی، پیام شکست امن
   │      ۴) اجرا (read-only مشترک، timeout 15s، سقف ۲۰۰ ردیف) → پاسخ همهٔ result setها
   │         با formatter بر اساس answer_type (عدد/رکورد/لیست/جدول + اختلاف R9) — بدون LLM
   │      ۵) خطای اجرا → فقط در صورت آزاد بودن correction slot: ۱ LLM ترمیم (کل آرایه) + راند دوم اجرا
   │      ۶) نتیجه خالی → بدون LLM اضافه: «یافت نشد.» / R12 داده خارج از شِما → clarify «این داده در CRM موجود نیست»
   │      سقف نهایی: ۲ فراخوانی LLM (تولید + حداکثر یک اصلاح)، ۳ کوئری در هر تولید، ۲ راند اجرا
   │
   ├─ سند/قرارداد (DOCUMENT_RAG) → Chroma → LLM        فراخوانی LLM: ۱
   └─ عمومی (GENERAL) → LLM با تاریخچهٔ جلسه            فراخوانی LLM: ۱
```

نکته: «correction slot» در مسیر sql_agent یک بودجهٔ per-request است و با هر سؤال صفر می‌شود؛ بین «retry تولید JSON» و «ترمیم بعد از خطای اجرا» مشترک است و هرگز هر دو رخ نمی‌دهند. با پرامپت v2 دیگر فراخوانی تحلیلی جدا وجود ندارد؛ پاسخ همهٔ سؤالات DATA با کد ساخته می‌شود.

## ۴) مرجع کانفیگ

همهٔ کلیدها در `.env` ریشه (قالب: `.env.example`) خوانده می‌شوند (`backend/app/core/config.py`). مرجع کامل بدون credential: `deployment/config.example.yaml`.

### App / سرور

| کلید | پیش‌فرض | کار |
|---|---|---|
| `BACKEND_HOST` / `BACKEND_PORT` | `127.0.0.1` / `8000` | آدرس bind بک‌اند (فقط loopback؛ IIS/Nginx پروکسی می‌کند) |
| `DEBUG` | `false` | حالت دیباگ |
| `DEFAULT_MAX_TOKENS` / `COMPLEX_TASK_MAX_TOKENS` | 300 / 4096 | بودجهٔ توکن پاسخ عادی/کامل |

### SQL Server (مشترک)

| کلید | پیش‌فرض | کار |
|---|---|---|
| `SQL_HOST` / `SQL_PORT` | — / 1433 | آدرس سرور CRM |
| `SQL_DATABASE` | — | دیتابیس (مثل `LunaGroup_MSCRM`) |
| `SQL_AUTH_MODE` | `windows` | `windows` (Trusted) یا `sql` (username/password) |
| `SQL_USERNAME` / `SQL_PASSWORD` | — | اعتبار login فقط-خواندنی |
| `SQL_DRIVER` | خالی | نام ODBC driver؛ خالی = تشخیص خودکار 18/17 |
| `SQL_ENCRYPT` / `SQL_TRUST_SERVER_CERTIFICATE` | no / yes | رمزنگاری اتصال |
| `SQL_CONNECT_TIMEOUT` | 10 | ثانیه برای برقراری اتصال |
| `SQL_DEFAULT_DATABASE` / `SQL_DEFAULT_TABLE` | — / `incident` | پیش‌فرض‌های مسیرهای RAG/ابزارها |
| `SQL_QUERY_TIMEOUT` | 30 | timeout اجرای statement |
| `SQL_MAX_ROWS` | 200 | سقف ردیف خروجی به LLM |
| `SQL_GLOBAL_TABLES` | `incident,account,contact,subject,contract` | جداول کاندید مسیر سراسری |

### ماژول SQL-Agent (`SQL_AGENT_*`)

| کلید | پیش‌فرض | کار |
|---|---|---|
| `SQL_AGENT_ENABLED` | `true` | خاموش/روشن کردن کل ماژول |
| `SQL_AGENT_PROVIDER_MODE` | `auto` | حالت ارسالی به HybridRouter (`auto/local/cloud`) |
| `SQL_AGENT_SQL_MAX_TOKENS` | 400 | بودجهٔ توکن فراخوانی تولید (JSON چند-نیتی) |
| `SQL_AGENT_REPAIR_MAX_TOKENS` | 400 | بودجهٔ توکن فراخوانی ترمیم |
| `SQL_AGENT_TIMEOUT` | 15 | timeout اجرای هر کوئری (ثانیه) |
| `SQL_AGENT_MAX_ROWS` | 200 | سقف ردیف؛ validator هم TOP 200 را اجباری می‌کند |
| `SQL_AGENT_MAX_SQL_EXECUTIONS` | 2 | سقف راندهای اجرا: تولید + حداکثر یک راند اصلاح |
| `SQL_AGENT_MAX_QUERIES` | 3 | حداکثر کوئری در هر تولید (قرارداد پرامپت: «حداکثر ۳ کوئری») |
| `SQL_AGENT_MAX_SQL_LENGTH` | 4000 | حداکثر طول هر کوئری تولیدشده |
| `SQL_AGENT_READONLY_DSN` | خالی | DBA reminder only (login فقط-خواندنی اختصاصی) — مصرف کدی ندارد |
| `SQL_AGENT_LOG_PATH` | `./data/logs/sql_agent.jsonl` | مسیر لاگ ساختاریافتهٔ JSONL |

### Providerها / Embedding / RAG

| کلید | پیش‌فرض | کار |
|---|---|---|
| `DEFAULT_PROVIDER` | `local` | provider پیش‌فرض (`local/openai/gemini/anthropic`) |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `qwen2.5:14b` | سرور و مدل محلی (LLM تولید SQL روی CPU همین‌جا اجرا می‌شود) |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | — | در صورت انتخاب provider ابری |
| `EMBEDDING_PROVIDER` / `LOCAL_EMBEDDING_MODEL` | `local` / `BAAI/bge-m3` | embedding محلی آفلاین |
| `CHROMA_SQL_COLLECTION` / `RAG_SQL_TOP_K` | `sql_rag` / 5 | کالکشن و عمق بازیابی RAG |

## ۵) Changelog

### 2026-09-03 (ماسک سه‌لایه + آخرین تیکتِ مالک/مشتری)

- **(F2) ماسک سه‌لایهٔ رازها** — پیش از این `mask_secrets()` فقط روی متن نهایی (لایه ۳) اجرا می‌شد؛ در مسیر `INCIDENT_SEMANTIC_SQL` شواهد خام و `rows` بدون ماسک به LLM و فرانت‌اند می‌رفتند. حالا ماسک در سه لایه اعمال می‌شود: (۱) هر متن Title/Description که به LLM می‌رود (evidence در مسیرهای SEMANTIC/HYBRID/GLOBAL)، (۲) هر `rows`/`meta` خامی که در پاسخ API برمی‌گردد (`mask_row`/`mask_rows`)، و (۳) متن نهایی پاسخ (وضعیت قبل). خروجی بازیابی RAG هم در `_retrieve_sql` ماسک می‌شود.
- **(G2) فیلترِ افتاده** — «آخرین تیکت آقای سراج» به مسیر کلی `INCIDENT_LATEST_SQL` می‌رفت و نام «سراج» را نادیده می‌گرفت (فیلتر بی‌صدا حذف). route جدید `INCIDENT_LATEST_ENTITY_SQL` + `extract_latest_entity()` (فیلتر Owner/Customer با LIKE پارامتری) + `latest_incident_by_entity()` افزوده شد. گارد no-match: اگر نام پیدا نشود پاسخ صریح «پیدا نشد» برمی‌گردد و هرگز به کوئری بدون فیلتر نمی‌افتد.
- **استخراج entity پاک‌تر** — honorifics (`آقای/خانم/سرکار/مهندس/دکتر/استاد`) و functional words (`اول/دوم/برتر/آخرین/اخرین/از/نظر/رتبه/تعداد/مال/کیه/چی/چیست`) از نام entity کنار گذاشته شدند: «آقای سراج» → «سراج»، «شرکت پارس فریم» → «پارس فریم»، و «۲ مشتری اول از نظر…» دیگر مشتری جعلی «اول از نظر» نمی‌سازد. تطابق توکنی با `LIKE %نام%` (مثلاً «سراج» → «امید سراج») حفظ شد.
- **ضد برخورد روتر**: «مالکِ آخرین تیکت» (بدون نام) همچنان `INCIDENT_LATEST_FIELD_SQL` می‌ماند؛ «آخرین تیکت» (بدون نام) همچنان `INCIDENT_LATEST_SQL`؛ مسیر جدید فقط وقتی فعال می‌شود که entity **بعد از** «تیکت» بیاید.
- **تست‌های جدید** در `backend/test_router_fixes.py`: ماسک سه‌لایه، گارد no-match، استخراج entity/honorific، و ضد برخورد مسیریابی.

### 2026-09-03 (پاک‌سازی کد و فایل‌های اضافی)

حذف‌ها فقط بعد از تأیید «صفر ارجاع در کل ریپو» انجام شد (جست‌وجو در `*.py`، `*.jsx`، `*.js`، `*.md`، `*.bat`، `*.ps1`، `*.json`). پیش از حذف یک backup کامل از سورس گرفته شد.

| حذف‌شده | دلیل |
|---|---|
| `frontend/src/components/RagPanel.jsx` | هیچ‌جا import نشده بود؛ در باندل build هم وجود نداشت (Vite حذفش کرده بود) |
| `indexTable()` / `ragQuery()` در `frontend/src/services/api.js` | تنها مصرف‌کننده‌شان همان `RagPanel` بود. **endpointهای بک‌اند حذف نشدند** چون `kb_builder` و `backend/test_rag_sql.py` از آن‌ها استفاده می‌کنند |
| `backend/app/models/` | پکیج خالی (۲ بایت)، صفر ارجاع؛ شکل دادهٔ واقعی در `app/schemas/` است |
| `backend/inspect_incident.py` | ابزار دستی موقت؛ هیچ doc/bat/script به آن ارجاع نداشت |
| `run_backend.bat` | تکرار عملکردی `start_backend.bat` و بدون ارجاع |
| `START_ALL.bat` | پیاده‌سازی ضعیف‌تر `build_frontend.bat` + delegate به `start_backend.bat`؛ بدون ارجاع |
| `backend/data/files.json` | orphan: `config.py` مسیر `data_dir` را همیشه روی ریشهٔ پروژه rebase می‌کند، پس این مسیر هرگز خوانده نمی‌شود |
| `data/tfkeras_install.log` | ترنسکریپت نصب pip، صفر ارجاع |
| `deployment/schemas/crm.md` | کپی بایت‌به‌بایت `backend/app/sql_agent/schema.md` که با هر بار `generate_schema.py` بی‌صدا از اصل عقب می‌افتاد. `smoke_test.py` و `deployment/README.md` اصلاح شدند |
| `DEPLOYMENT_REPORT.md` | گزارش تاریخی با تاریخ ثابت 2026-08-29 و وضعیت‌های کهنهٔ `NOT VERIFIED`؛ محتوای عملیاتی‌اش در `DEPLOYMENT.md` تکرار شده بود. از `create_package.ps1` هم برداشته شد |
| `deployment/package/` | کپی کامل و **قدیمی** سورس؛ رفع باگ‌های امروز در آن نبود، پس deploy از آن یعنی برگرداندن کد باگ‌دار. با `powershell -File deployment\create_package.ps1` بازتولید می‌شود |

**عمداً نگه داشته شد** (بررسی شد، حذف نشد):
`providers/gemini.py` و `anthropic.py` (در `factory.py` ثبت و در `.env.example` مستندند — حذفشان یک قابلیت مستندشده را می‌شکند)، `rag/vectorstore.py` (`InMemoryVectorStore` = fallback واقعی وقتی Chroma خراب است)، `analytics/pandas_engine.py` (مسیر فایل‌های جدولی زنده است)، `api/dashboard.py` + `services/dashboard.py` (router مانت است و `chat_service` صدایش می‌زند؛ فقط UI به آن وصل نیست)، `SentenceTransformerEmbedding` قدیمی (`EMBEDDING_PROVIDER=sentence_transformers` مستند است)، `start_frontend.bat` (تنها راه اجرای Vite dev)، `diagnose_server.bat` + `backend/diagnose.py` (تنها ابزار عیب‌یابی سرور).

اعتبارسنجی پس از پاک‌سازی: `compileall` PASS · ۷ تست offline PASS · build فرانت PASS · تست زندهٔ ۳۲ سؤال **۳۲/۳۲ PASS** · SSE ۷/۷ PASS.

### 2026-09-03 (رفع رگرسیون‌های روتر + تست کامل زنده)

هر ۳۲ سؤال سناریوی پذیرش روی سیستم زنده اجرا شد: **۳۲/۳۲ PASS** (`scripts/live_test_suite.py`، `provider_mode=cloud`). مسیر SSE هم جداگانه تایید شد (`scripts/live_stream_check.py`: ۷/۷ PASS).

- **(A) سقف پیش‌فرض «آخرین تیکت»** — `extract_limit(default=5)` مشترک بود، پس «آخرین تیکت» ۵ ردیف برمی‌گرداند.
  `extract_latest_limit()` اضافه شد: عدد فقط وقتی خوانده می‌شود که به «آخرین» یا به موضوع («۳ تیکت») چسبیده باشد، وگرنه **TOP 1**.
  `INCIDENT_LATEST_FIELD_SQL` + `latest_incident_field()` اضافه شد تا «شرکتِ/مالکِ آخرین تیکت» یک ردیف و یک فیلد بدهد.
  یک ردیف تنها به‌صورت رکورد رندر می‌شود، نه لیست یک‌آیتمی.
- **(B) گفت‌وگوی عمومی دیگر SQL RAG نمی‌زند** — الگوی قبلی `fullmatch` روی یک لیست بستهٔ کوچک بود، پس «چه کارهایی می‌توانی انجام بدهی؟» و «یک شوخی کوتاه بگو» به مسیر RAG می‌افتادند و با chunkهای incident پاسخ می‌گرفتند. الگوهای `_GREETING_RE` / `_CAPABILITY_RE` / `_JOKE_RE` / `_SMALLTALK_RE` جای آن را گرفتند و `ChatService` (هم `ask` و هم `stream_ask`) با یک بار classify، verdict برابر `GENERAL` را به gate خود retrieval هم اعمال می‌کند.
- **(C) سؤال معنایی، مسیر معنایی** — «مشکلات مربوط به دسترسی کاربران چه بوده است؟» به SQL-Agent می‌رفت و با رتبه‌بندی بی‌ربط مالک‌ها پاسخ می‌گرفت. route جدید `INCIDENT_SEMANTIC_SQL` + `search_incidents()` (LIKE پارامتری روی Title/Description) + شواهد RAG + خلاصهٔ روان فارسی اضافه شد.
- **(D) تیکت جعلی** — پیام «پیدا نشد» صریح‌تر شد و شمارهٔ تیکت و روش جست‌وجو را ذکر می‌کند.
- **(E) مترادف‌های شمارش کل** — کلمات «کل/CRM/دیتابیس/موجود» به‌عنوان نشانهٔ سؤال *تحلیلی* تفسیر می‌شدند و به Text-to-SQL می‌رفتند (که شکست می‌خورد). اکنون scope کل، `count_all` را **تقویت** می‌کند و فقط بازهٔ زمانی واقعی یا گروه‌بندی/رتبه‌بندی می‌تواند آن را وتو کند.
- **(F) ماسک اطلاعات حساس** — `mask_secrets()` اضافه شد و در همهٔ formatterهای incident اعمال می‌شود؛ `password: Shayan462@` داخل Description دیگر بازگو نمی‌شود (`password: ***`). متن عادی فارسی دست‌نخورده می‌ماند.
- **(G) چندخواسته‌ای‌ها حفظ شد و تکمیل شد** — «۱۰ مشتری برتر + مجموع» (جمع در کد)، مقایسهٔ دو مالک (`INCIDENT_OWNER_COMPARE_SQL`، اختلاف در کد)، میانگین هر مشتری (`INCIDENT_AVG_CUSTOMER_SQL`)، شمارش+آخرین تیکت یک مشتری (`INCIDENT_CUSTOMER_SUMMARY_SQL`)، رتبه‌بندی مالک محدود به سال (`INCIDENT_TOP_OWNERS_YEAR_SQL`) و لیست تیکت‌های یک بازهٔ تاریخ (`INCIDENT_DATE_LIST_SQL`).
- **کرش رفع‌شده:** `incident_text_sql.py` تابع `_qi` را به‌صورت ماژول‌سطح صدا می‌زد (`AttributeError`), بنابراین هر اجرای موفق Text-to-SQL به پیام «unavailable» تبدیل می‌شد.
- **باگ‌های مسیریابی رفع‌شده:** «۱۰ مالک برتر…» به شمارش یک مالک با نام «۱۰ مالک برتر» می‌رفت؛ «در سال ۲۰۲۶ کدام مالک…» سال را نادیده می‌گرفت؛ «تیکت‌های امروز را لیست کن» فقط تعداد می‌داد؛ `normalize_customer_name` کلمهٔ «تعداد» را به نام مشتری می‌چسباند.
- **تست‌های جدید:** `backend/test_router_fixes.py` (offline، ~۷۰ assert روی routing/extract/mask/format)، `scripts/live_test_suite.py` (۳۲ سؤال زنده)، `scripts/live_stream_check.py` (SSE).
  انتظارات قدیمی سه تست موجود که به‌خاطر بهبود عمدی رفتار تغییر کرده بودند به‌روزرسانی شد (میانگین هر مشتری و سؤال معنایی اکنون route قطعی/معنایی دارند، و متن «تیکت جدیدتر» به «تیکت آخر» تغییر کرد).

### 2026-09-02 (نسخهٔ پرامپت v2)
- **قرارداد جدید SQL-Agent**: یک system prompt جامع چند-نیتی (DATA/DOCS/CHAT) با خروجی JSON واحد شامل `intent`، `answer_type`، `answer_fields`، `sql` (آرایه تا ۳ کوئری) و `clarify`. ۱۵ نمونهٔ few-shot داخل پرامپت.
- Context زمانی تزریق می‌شود: TODAY_GREGORIAN (UTC) + TODAY_JALALI (الگوریتم jdf؛ لنگر تست‌شده 2026-09-02 = 1405/06/11) + HISTORY نوبت قبل (per-session).
- قواعد R1-R15 در پرامپت: مترادف‌ها، TOP 1 برای «آخرین»، رتبه‌بندی، فیلتر ترکیبی در همهٔ کوئری‌های آرایه، زمان شمسی (هفته از شنبه، طول ماه‌ها ۳۱/۳۰/۲۹-۳۰)، چندخواسته‌ای، مقایسه دو شخص، LIKE N'%نام%'، داده خارج از شِما → clarify «این داده در CRM موجود نیست».
- `agent.py`: اجرای batch (تا ۳ کوئری)، مسیریابی CHAT/DOCS بدون اجرا (intent در meta)، فرمت پاسخ بر اساس `answer_type`، history per-session.
- `formatter.py`: رندر بر اساس answer_type — رکورد با برچسب فارسی فیلدها و محاسبهٔ اختلاف R9 در کد.
- حذف فراخوانی تحلیل جدا؛ سقف نهایی: حداکثر ۲ فراخوانی LLM. کلیدهای `SQL_AGENT_ANALYSIS_*` حذف و `SQL_AGENT_MAX_QUERIES=3` اضافه شد.
- تست‌ها به ۲۰ مورد گسترش یافت (سقف‌ها + مسیریابی + batch + لنگر جلالی + validator + formatter) — ALL PASS.
- **اتصال A1-A3:** `QuestionRouter` ابتدا routeهای قطعی/RAG موجود را بررسی می‌کند و فقط سؤال نامشخص را به `SQL_AGENT` می‌فرستد؛ `ChatService` خروجی intent/clarify را مصرف می‌کند. validator اکنون allowlist دقیق ستون‌ها/جدول `incident` و رد `;`/کامنت‌ها را هم اعمال و هر rejection را همراه سؤال/SQL/علت در WARNING ثبت می‌کند.
- **رفع تاریخ نسبی فارسی:** «این/هفته جاری»، «هفته قبل/گذشته»، «این/ماه جاری»، «ماه قبل/گذشته»، «امروز»، «دیروز» و «N روز اخیر» به `INCIDENT_DATE_COUNT_SQL` پارامتریک می‌روند. بازه در Python محاسبه می‌شود (هفته ایرانی از شنبه) و با `CreatedOn >= ? AND CreatedOn < ?` اجرا می‌شود. validator امضاهای امن `GETDATE/DATEADD/DATEDIFF/DATEPART/YEAR/MONTH/DAY/CAST AS DATE/CONVERT` را می‌پذیرد و injection/date-subquery به جدول دیگر را رد می‌کند.

### 2026-09-02 (صبح)
- **فیکس correction slot در `sql_agent`**: اسلات اصلاح per-request بین «retry تولید JSON» و «repair خطای اجرا» مشترک شد؛ اگر اسلات مصرف شده باشد و باز خطا باشد، بدون call سوم پیام شکست تمیز فارسی برمی‌گردد.
- ۴ تست call-count با LLM ماک‌شده به `backend/test_sql_agent.py` اضافه شد (به‌همراه تست‌های validator و formatter).
- **پوشهٔ `deployment/` تکمیل شد**: `README.md` نصب گام‌به‌گام، `smoke_test.py` (۵ مرحله PASS/FAIL)، `run_server.ps1`/`run_server.sh`، `config.example.yaml`، `requirements.txt` پین‌شده، `schemas/crm.md` — بدون هیچ credential واقعی. (`schemas/crm.md` بعداً در پاک‌سازی 2026-09-03 حذف شد چون کپی تکراری `schema.md` بود.)
- این README و `REQUIREMENTS.md` بازنویسی/ایجاد شد.

### 2026-09-01
- ماژول `app/sql_agent` اضافه شد (agent/validator/executor/formatter/prompts/log) + `scripts/generate_schema.py` و `schema.md` تولیدشده از دیتابیس واقعی.
- `sqlglot` به `requirements.txt` اضافه و نصب شد؛ `OllamaProvider` پشتیبانی `json_mode` (`format=json`) گرفت؛ کلیدهای `SQL_AGENT_*` به `config.py` و `.env.example` اضافه شدند.

### 2026-08-29
- مسیر HYBRID (SQL اول، شواهد RAG بعد) به `/api/chat` و stream اضافه شد؛ سؤال سراسری دیگر به top-K RAG سقوط نمی‌کند.
- ابزارهای قطعی مالک/مشتری/تاریخ Incident (بدون LLM) اضافه شد؛ رفع باگ validator که تابع read-only `REPLACE` را اشتباهی می‌بست؛ رفع crash مربوط به `AttributeError` در stream و ثبت intent واقعی روتر.

## ۶) وضعیت فعلی

**کار می‌کند (تست‌شده روی سیستم زنده، 2026-09-03):**
- اتصال read-only به `LunaGroup_MSCRM` و اجرای کوئری محدودشده (smoke test مرحلهٔ ۱-۴: PASS)
- **۳۲/۳۲ سؤال سناریوی پذیرش روی API زنده: PASS** (`scripts/live_test_suite.py`) — شمارش‌ها، تیکت دقیق، آخرین‌ها، مالک/مشتری، چندخواسته‌ای‌ها، معنایی و anti-hallucination
- **مسیر SSE: ۷/۷ PASS** (`scripts/live_stream_check.py`) — رفتار stream با non-stream یکسان است
- گفت‌وگوی عمومی بدون هیچ منبع SQL/RAG؛ سؤال معنایی با تیکت‌های واقعاً مرتبط
- ماسک شدن رمز/توکن موجود در Description قبل از نمایش
- ابزارهای قطعی Incident و Global SQL Analytics و مسیرهای RAG/HYBRID (offline: ALL PASS)
- ماژول SQL-Agent مستقل با پرامپت v2: تولید چند-نیتی → اعتبارسنجی → اجرای batch → ترمیم با سقف‌ها (۲۰ تست با ماک: ALL PASS)
- Smoke test پنج‌مرحله‌ای deployment (مرحلهٔ ۵ نیازمند backend در حال اجرا)

**Pending (شرح کامل در `REQUIREMENTS.md`):**
- ساخت login فقط-خواندنی اختصاصی توسط DBA (`SQL_AGENT_READONLY_DSN`)
- تایید نهایی Ollama/cloud/IIS روی سرور مقصد (`NOT VERIFIED ON SERVER`) — تست‌های بالا با `provider_mode=cloud` اجرا شدند چون Ollama محلی در دسترس نبود

## ۷) مشکلات شناخته‌شده

- **خطای اتصال API محلی (مشاهده‌شده 2026-08-29 در `data/logs/backend.log`):**
  `[SQL_ANALYTICS] SQL generation LLM call failed: [WinError 10061] No connection could be made because the target machine actively refused it`
  علت: سرویس Ollama (`http://localhost:11434`) در دسترس نبوده و فراخوانی‌های تولید SQL رد شده‌اند. تشخیص: در لاگ به دنبال `WinError 10061` بگردید؛ سرویس را بالا بیاورید و با `curl http://localhost:11434/api/tags` (یا باز کردن همان آدرس در مرورگر) تست کنید. این خطا فقط مسیرهای LLM-دار را می‌شکند؛ ابزارهای قطعی SQL سالم می‌مانند.
- **خطای گذرای SQL Server (همان روز):** `08001 Named Pipes ... [1326]` — قطع موقت شبکه/سرویس SQL؛ خودش برطرف شد (`Connection healthy` بعدی در لاگ). تشخیص: مرحلهٔ ۳ smoke test.
- **محدودیت ساختاری:** sessionهای chat در حافظه‌اند و با restart پاک می‌شوند؛ backend باید تک-worker بماند (SSE)؛ پورت 8000 هرگز مستقیم در اینترنت باز نشود.

### محدودیت‌های شناخته‌شدهٔ روتر/پاسخ (بعد از رفع باگ‌های 2026-09-03)

- **روتر regex-محور است، نه LLM-محور.** این انتخاب عمدی است (سرعت + قطعیت + امنیت)، اما یعنی جمله‌بندی‌های کاملاً غیرمنتظره ممکن است به `SQL_AGENT` بیفتند. آنجا هم پاسخ داده می‌شود، ولی قطعیت ابزارهای اختصاصی را ندارد.
- **`INCIDENT_SEMANTIC_SQL` روی جست‌وجوی کلیدواژه‌ای + RAG کار می‌کند، نه درک کامل زبانی.** اگر موضوع سؤال با هیچ کلیدواژه‌ای در Title/Description هم‌پوشانی نداشته باشد و RAG هم چیزی نیابد، صریحاً می‌گوید تیکتی پیدا نشد (به‌جای حدس زدن).
- **`mask_secrets` مبتنی بر الگو است.** فرم‌های `password: X`، `رمز عبور = X`، `api_key: X` و «پسورد کاربر X است» پوشش داده شده‌اند؛ یک رمز بدون هیچ برچسبی در متن آزاد قابل تشخیص نیست. برای تضمین کامل، پاک‌سازی باید سمت CRM انجام شود.
- **میانگین «هر مشتری»** = کل تیکت‌ها تقسیم بر تعداد مشتری متمایز غیرخالی. تیکت‌های بدون مشتری در مخرج نمی‌آیند؛ اگر تعریف کسب‌وکار متفاوت است باید `average_incidents_per_customer()` تغییر کند.
- **«این هفته» با هفتهٔ ایرانی (شنبه) محاسبه می‌شود** و بازه تا فردا ۰۰:۰۰ باز است (شامل امروز).
- **مقایسه فقط دو نفر** را پشتیبانی می‌کند (`بین A و B`). مقایسهٔ سه‌نفره یا بیشتر به SQL-Agent می‌رود.
- **تست‌های زنده با `provider_mode=cloud`** اجرا شدند؛ رفتار مسیر `local` (Ollama) روی این ماشین تایید نشده چون سرویس در دسترس نبود.

---

## نصب و اجرای محلی

پیش‌نیازها: Python 3.10+، Node.js 18+ (فقط برای build فرانت)، ODBC Driver 17/18، و Ollama یا یک provider ابری برای تولید.

```bat
copy .env.example .env        REM سپس مقادیر SQL_* را پر کنید
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r ..\requirements.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

فرانت‌اند توسعه:

```bat
cd frontend
npm install
npm run dev
```

- Frontend: `http://localhost:5173` — Health: `http://127.0.0.1:8000/api/health` — Swagger: `http://127.0.0.1:8000/docs`
- نصب روی سرور از صفر تا smoke test: **`deployment/README.md`**

## API

| Method | Path | توضیح |
|---|---|---|
| `GET` | `/api/health` | وضعیت backend، SQL و Ollama |
| `POST` | `/api/chat` | پاسخ کامل chat |
| `POST` | `/api/chat/stream` | پاسخ SSE |
| `POST` | `/api/chat/stream/{request_id}/cancel` | توقف stream |
| `GET` | `/api/chat/models` | model discovery |
| `POST` | `/api/files/upload` ، `GET/DELETE /api/files` | مدیریت فایل |
| `POST` | `/api/rag/build` ، `/api/rag/index-table` ، `/api/rag/query` | ساخت/پرس‌وجوی KB |
| `GET` | `/api/rag/status` ، `/api/rag/sql-test` | وضعیت RAG/SQL |

نمونهٔ سؤال database-wide:

```json
{ "session_id": "crm-report", "question": "چند رکورد در جدول incident وجود دارد؟", "provider_mode": "local" }
```

پاسخ موفق باید `kind: "sql_global"` و `meta.query_executed: true` داشته باشد.

## تست‌ها

### الف) تست‌های offline (بدون DB، بدون LLM — همه‌جا قابل اجرا)

```bat
backend\.venv\Scripts\python.exe -m compileall -q backend scripts
backend\.venv\Scripts\python.exe backend\test_router_fixes.py       REM روتر/استخراج/ماسک/فرمت (باگ‌های A-G)
backend\.venv\Scripts\python.exe backend\test_sql_agent.py          REM ماژول Text-to-SQL (ماک)
backend\.venv\Scripts\python.exe backend\test_routing_safety.py     REM روتر + safety
backend\.venv\Scripts\python.exe backend\test_incident_sql_tools.py REM ابزارهای قطعی (ماک)
backend\.venv\Scripts\python.exe backend\test_incident_text_sql.py  REM validator تحلیلی incident
backend\.venv\Scripts\python.exe backend\test_relative_date_e2e.py  REM تاریخ نسبی (ماک)
backend\.venv\Scripts\python.exe backend\test_stream_error_mapping.py
```

هر اسکریپت با `exit code 0` یعنی PASS. وضعیت فعلی: **همه PASS**.

### ب) تست زندهٔ end-to-end (نیازمند backend در حال اجرا)

ابتدا backend را بالا بیاورید (`start_backend.bat` یا `run_production.py`)، سپس:

```bat
REM ۳۲ سؤال سناریوی پذیرش روی API واقعی (cloud LLM، مستقل از Ollama محلی)
backend\.venv\Scripts\python.exe scripts\live_test_suite.py

REM فقط چند مورد خاص
backend\.venv\Scripts\python.exe scripts\live_test_suite.py --only 14,15,16

REM ذخیرهٔ نتایج کامل برای بازبینی
backend\.venv\Scripts\python.exe scripts\live_test_suite.py --json data\live_results.json

REM تایید اینکه مسیر SSE هم همان رفتار را دارد
backend\.venv\Scripts\python.exe scripts\live_stream_check.py
```

`live_test_suite.py` برای هر سؤال route، تعداد ردیف SQL، تعداد source و متن پاسخ را چاپ می‌کند و PASS/FAIL می‌دهد. شمارش‌ها از ستون `total_count` نتیجهٔ SQL خوانده می‌شوند (نه از متن پاسخ) تا عددهای داخل تاریخ به‌اشتباه PASS نسازند.

### ج) تست‌های زندهٔ SQL/LLM سطح پایین (فقط روی سرور)

`backend\test_sql_client.py` ، `backend\test_global_sql.py` ، `backend\test_rag_sql.py` ، `scripts\server_acceptance.py --direct-sql|--api` و `deployment\smoke_test.py`.

## استقرار

معماری production و جزئیات IIS/NSSM در `DEPLOYMENT.md` است؛ نصب از صفر در `deployment/README.md`؛ ساخت بستهٔ انتقال: `powershell -ExecutionPolicy Bypass -File deployment\create_package.ps1`.

## امنیت و محدودیت‌ها

- `.env` هرگز commit/transfer نمی‌شود؛ SQL login باید فقط-خواندنی باشد؛ برای ماژول Text-to-SQL ترجیحاً login اختصاصی `db_datareader` (یادداشت DBA در `deployment/README.md`).
- اعتبارنامه‌ها و connection string کامل در لاگ چاپ نمی‌شوند.
- هر مسیر اجرای SQL دو گارد دارد: validator نرم‌افزاری (fail-closed) + `ApplicationIntent=ReadOnly`؛ فقط یک statement `SELECT/WITH` هرگز اجرا می‌شود.

### شاهد سنجش واقعی SQL — ۲۰۲۶-۱۰-۲۱

با حساب اختصاصی `lunatech_local_reader` (sysadmin=0) و انتخاب صریح `qwen2.5:14B`، هشت سؤال هرکدام دو بار از endpoint عادی `/api/chat` آزموده و با SELECTهای مستقل همان حساب مقایسه شدند؛ کد، catalog، provider، تنظیمات و مجوزها تغییر نکردند. از هشت سناریو، دو پاسخ داده‌ای صحیح، یک پاسخ داده‌ای غلط و پنج توقف مشاهده شد؛ دو توقف کنترل منفی مطابق انتظار و سه توقفِ سؤال مثبت ناموفق بودند. شمارش بازها با مرجع برابر بود؛ شمارش کل، تشخیص «آخرین تیکت ایجادشده»، سؤال پنج مالک و تفکیک وضعیت هنوز ایراد دارند. HTTP 200 و پایان موفق runner به معنی قبولی معنایی این موارد نیست.

شرح، SQLهای مرجع، شناسه‌های درخواست، زمان‌ها و محدودیت شواهد در [دفترچهٔ همین ایجنت](docs/AGENT_HANDOFF.md) بخش همین تاریخ ثبت شده است. این اجرای واقعی SQL، تأیید عمومی مجوزهای Dynamics، SSE، مرورگر یا آمادگی کامل محصول نیست؛ Gemini در این سنجش فراخوانی نشد. توصیه‌های قدیمی این README، شاهد وضعیت اجرایی فعلی محسوب نشوند.
