# معماری نسخهٔ تحویل

مرجع همهٔ شماره‌خط‌ها `91725b0`، سرِ `origin/feature/delivery-fix-20261120` و تگ `demo-delivery-20261121-fix` است. شاخهٔ ممیزی از `origin/snapshot/20261121-all` ساخته شده تا اسنپ‌شات پایه حفظ شود. مقادیر تنظیمات نصب زنده نامشخص‌اند، چون بررسی از روی درخت Git انجام شد.

## مسیر سؤال

| مرحله | فایل و تابع | رفتار |
| --- | --- | --- |
| ورود در UI | `frontend/src/App.jsx:4` → `components/ChatPage.jsx:17` → `components/ChatPanel.jsx` → `hooks/useChat.js:37,150` | صفحهٔ اصلی پیام، نشست و مدل را نگه می‌دارد. hook درخواست عادی، استریم یا استریم محلی مالک را می‌فرستد. پنل مستقل fixture در `components/Text2SqlPanel.jsx:35,50` از `services/api.js:11` استفاده می‌کند. مسیر فایل‌های کوتاه‌شده در این جدول زیر `frontend/src/` است. |
| API | `backend/app/api/chat.py:361,531` و `backend/app/text2sql/routes.py:26,34,36` | تفکیک `/api/chat` و `/api/chat/stream` از `POST /api/text2sql`. در مسیر مستقل ورودی بین سؤال و انتخاب یکی را می‌پذیرد. در حالت مالک هویت نشست و در حالت fixture مرز درخواست محلی بررسی می‌شود. |
| نصب مسیر و روتینگ | `backend/app/text2sql/live.py:165`، `backend/app/services/chat_service.py:3546,3626`، `backend/app/text2sql/service.py:385,424` | launcher مالک مسیر را روی اپ نشست نصب می‌کند. وقتی چت یکپارچه فعال است، ChatService از سرویس Text2SQL استفاده می‌کند. `install_live` موتور `UnderstoodEngine` یا `BoundEngine` را به‌تناسب فلگ انتخاب و اتصال، کاتالوگ و مدل را تزریق می‌کند. `turn` حوزهٔ نصب را برای همان نوبت ثبت می‌کند. |
| تفسیر و برنامه | `backend/app/text2sql/understood_engine.py:107,417,542`، `understanding.py:270`، `backend/app/text2sql/service.py:257,496`، `backend/app/text2sql/engine.py:366` | مسیر model-first سؤال را با تاریخچه، کاتالوگ و مدل به طرح ساخت‌یافته می‌رساند، ابهام و ادامه‌ٔ گفتگو را مدیریت می‌کند و طرح را dispatch می‌کند. مسیر دیگر برنامه و SQL قالب‌دار را نیز پشتیبانی می‌کند. |
| ساخت SQL | `backend/app/text2sql/understood_engine.py:846`، `backend/app/text2sql/understood_sql.py:194,230,282,407`، `backend/app/text2sql/service.py:337` | ساخت درخواست مدل از اسکیما و فیلترهای تأییدشده، خواندن `SqlProposal`، و کامپایل کنش‌های قطعی و پارامترها. تولید مدل از `live.py:83,156` به provider منتخب می‌رسد. |
| اعتبارسنجی و اسکوپ | `backend/app/text2sql/validation.py:67,109,131,208`، `understood_engine.py:988`، `understood_sql.py:158,282`، `entity_guard.py:45,52` | `compile_query` AST گویش T-SQL، منابع، ستون‌ها و پارامترها را بررسی می‌کند. اثبات فیلتر ضروری و اتصال به هویت تأییدشده جداست. `catalog.py:172` منابع نصب را با اسکوپ و مجوز مالک مقید می‌کند. مسیر legacy در `backend/app/sql_agent/validator.py` و `backend/app/sql/safety.py` گاردهای خودش را دارد. مسیر فایل‌های کوتاه‌شده زیر `backend/app/text2sql/` است. |
| اجرا | `backend/app/text2sql/understood_engine.py:697` → `live.py:54` → `reader.py:110,140` → `backend/app/sql/client.py` | خواندن با بررسی اتصال/سطح فقط‌خواندنی و منابع مجاز از مرز اتصال SQL Server عبور می‌کند. Reader بودجه، timeout، آرگومان‌ها و عمر درخواست را اعمال می‌کند. `ledger.py:20,43,50` مصرف بودجه را ثبت می‌کند. |
| گارد عددی | `backend/app/text2sql/understood_engine.py:959,1016`، `analytics_contract.py:67,103`، `fluent_display.py:44,73,155,250,288,330` | بعضی سنجه‌های دامنه با SQL یا شواهد نتیجه تطبیق می‌شوند. در مسیر توضیح روان، `capture` شواهد و اعداد مجاز را استخراج می‌کند و `request` مقدارهای متن مدل را با `numeric_guard` کنترل می‌کند. |
| جواب فارسی | `backend/app/text2sql/understood_engine.py:1044` → `bound_engine.py:370` → `entity_display.py:74,206` و `service.py:577` | پاسخ پایه همراه جدول، برچسب، منبع و شواهد تولید می‌شود. توضیح روان بعداً با شناسهٔ نتیجه و مجوز همان نشست قابل دریافت است. مسیر legacy از formatterهای `backend/app/sql_agent/formatter.py` و `backend/app/services/answer_style.py` هم استفاده می‌کند. |
| نمودار نتیجه | `backend/app/text2sql/understood_engine.py:1057` → `frontend/src/components/ChatPanel.jsx` → `utils/resultChart.js:17` و `components/MetricCharts.jsx:6,30` | قابلیت و شکل جدول تعیین می‌کند که نمودار نتیجه ساخته شود. مؤلفه‌های نمایش دادهٔ عددی را از payload می‌خوانند. |
| داشبورد مستقل | `frontend/src/components/DashboardPanel.jsx:93,108` → `frontend/src/services/api.js:20` → `backend/app/text2sql/dashboard_routes.py:11,19,23` → `dashboard.py:250,261,277,383,403` | داشبورد endpoint مالک، مجوز، cache و چرخهٔ refresh جدا دارد. از اسکیما و Reader موتور استفاده می‌کند. کارت‌ها با خواندن‌های محدود ساخته می‌شوند و به هر نوبت چت وابسته نیستند. |

## بیلدر اسکیما

- `frontend/src/components/SchemaBuilderPanel.jsx:17,60,76,103,119,133,155,163` وضعیت، کشف، ساخت، فعال‌سازی، rollback، preview و غیرفعال‌سازی را با `frontend/src/services/api.js:243` به API می‌فرستد.
- `backend/app/text2sql/schema_routes.py:15,18,23,54,59,64,70,74,78,82,86,90` مسیرهای `/api/schema` را با کنترل principal و scope نصب می‌کند.
- `backend/app/text2sql/schema_metadata.py:92,120,170,199,227,242,257,297,327` کاتالوگ SQL Server، کلیدها، موجود بودن ستون‌ها، برچسب‌های Dynamics، رابطه‌ها و مقادیر گزینه‌ها را می‌خواند. `metadata.py:52` استخراج inventory را فراهم می‌کند.
- `backend/app/text2sql/schema_manager.py:148,160,168,177,181,282` سند نسخهٔ پایه، نسخه‌های `data/schema_v*.json` و اشاره‌گر `data/schema_active.json` را اداره می‌کند. پیش‌نویس‌ها در حافظهٔ فرایند نگه داشته می‌شوند. نسخهٔ فعال از اشاره‌گر خوانده می‌شود.
- `schema_manager.py:315,343,347,368,379,397,427` متادیتای قابل خواندن و projection پایه را دوباره بررسی می‌کند. انتشار نسخه و اشاره‌گر به‌شکل اتمیک در سطح هر فایل است. فعال‌سازی گروهی، غیرفعال‌سازی و rollback با قفل مدیر انجام می‌شوند.
- `schema_manager.py:229` → `schema_projection.py:67` projection نسخه را برای همان نصب می‌سازد. `service.py:404,424` scope همان نوبت را تثبیت می‌کند. گارد اجرا همچنان به مجوز مالک و projection مجاز وابسته است. نسخهٔ فعال واقعی در نصب شرکت نامشخص است.

## لانچر، پورت و تنظیمات

| نقطهٔ ورود | نحوهٔ اتصال |
| --- | --- |
| `launcher.bat` → `start_local.bat` → `scripts/start_local.ps1:9,45,78,87` | Dev frontend روی 5173 و backend روی 8000. `frontend/vite.config.js:9,16,23` پراکسی API را می‌سازد. Ollama URL محلی پیش‌فرض به پورت 11434 اشاره می‌کند. |
| `launcher-18006.bat:4,12,23` → `backend/run_text2sql_18006.py:18,26,39,64,67` | fixture محلی Text2SQL روی 18006. provision دفتر بودجه و inventory مصنوعی برای همین فرآیند است. |
| `backend/run_owner_pilot.py` → `backend/app/sql_agent/owner_session.py:72,120,251` → `backend/app/text2sql/live.py:165` | نصب Text2SQL زنده در مسیر نشست مالک روی 18004. از نظر استاتیک این مسیر به SQL Server، کاتالوگ و policy مدل وابسته است. |
| `backend/app/main.py:35,63,113` | اپ میزبان عمومی، ثبت routerها و lifecycle. |

نام‌های تنظیمات مسیر تحویل در `backend/app/core/config.py:29–325`، `scripts/start_local.ps1:45–65`، `frontend/vite.config.js:9`، `launcher-18006.bat:4–8` و `backend/app/text2sql/runtime_flags.py:5–9` تعریف یا خوانده می‌شوند.

- مسیر و قابلیت‌ها `TEXT2SQL_ENABLED`، `UNIFIED_CHAT_ENABLED`، `OFFLINE_RULES_ENABLED`، `SCHEMA_BUILDER_ENABLED`، `GENERAL_ANSWER_ACTIVE_ONLY`، `CLARIFY_BUTTONS`، `DASHBOARD_TAB`، `DASHBOARD_DETAIL`، `RESULT_CHART`، `SCHEMA_AI_FILL`، `POST_ACTIVATE_CHECK`، `DEFAULT_TIME_CREATEDON`، `FLUENT_ANSWER_ENABLED`، `SQL_AGENT_ENABLED`، `PILOT_MODE`، `PILOT_DEV_STUB_AUTH`، `PILOT_DYNAMIC_LOCAL_MODELS`.
- اجرا و frontend `BACKEND_HOST`، `BACKEND_PORT`، `LOG_DIR`، `TEXT2SQL_PYTHON`، `LUNATECH_LOCAL_TEST`، `LUNATECH_LOCAL_CAPABILITY`، `LUNATECH_OWNER_STATE_DIR`، `ENVIRONMENT`، `VITE_API_BASE`.
- اتصال و بودجه `SQL_HOST`، `SQL_PORT`، `SQL_DATABASE`، `SQL_USERNAME`، `SQL_PASSWORD`، `SQL_AUTH_MODE`، `SQL_DRIVER`، `SQL_ENCRYPT`، `SQL_TRUST_SERVER_CERTIFICATE`، `SQL_AGENT_READONLY_DSN`، `SQL_CONNECT_TIMEOUT`، `SQL_QUERY_TIMEOUT`، `SQL_AGENT_MAX_ROWS`، `SQL_AGENT_MAX_SQL_EXECUTIONS`، `SQL_AGENT_MAX_QUERIES`، `SQL_AGENT_MAX_SQL_LENGTH`.
- مدل `DEFAULT_PROVIDER`، `SENSITIVE_DATA_PROVIDER`، `COMPLEX_TASK_PROVIDER`، `SQL_AGENT_PROVIDER_MODE`، `SQL_AGENT_CLOUD_SCHEMA_APPROVED`، `OLLAMA_BASE_URL`، `OLLAMA_MODEL`، `OLLAMA_TIMEOUT`، `OPENAI_API_KEY`، `OPENAI_BASE_URL`، `OPENAI_MODEL`، `GEMINI_API_KEY`، `GEMINI_BASE_URL`، `GEMINI_MODEL`، `GEMINI_KEY_FROM_ENV`، `GEMINI_EXPERIMENTAL_ENABLED`، `GEMINI_SYNTHETIC_FIXTURE`، `ANTHROPIC_API_KEY`، `ANTHROPIC_BASE_URL`، `ANTHROPIC_MODEL`. نام‌های فیلدهای `Settings` در این فهرست با حروف بزرگ آمده‌اند.

## وابستگی ماژول‌ها

```text
React ChatPage / Text2SqlPanel
  └─ hooks/useChat / services/api
       ├─ api/chat → services/chat_service → legacy sql_agent
       │                            └─ Text2SQL در مالک یکپارچه
       └─ text2sql/routes ───────────────┘
             └─ Service → UnderstoodEngine / BoundEngine
                  ├─ understanding / context → provider policy → providers
                  ├─ catalog / schema_projection ← schema_manager ← schema_routes
                  │                                └─ schema_metadata → Reader
                  ├─ understood_sql → validation / entity_guard
                  ├─ live.OwnerReader → reader → sql/client → SQL Server
                  └─ entity_display / fluent_display → پاسخ و جدول → UI

DashboardPanel → dashboard_routes → dashboard → همان schema scope / Reader
```
