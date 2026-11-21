# نقاط اصطکاک در نسخهٔ تحویل

شماره‌خط‌ها از `91725b0` هستند. وضعیت مصرف جاری ابزارهای دستی نامشخص است، چون فراخوان بیرون از مخزن قابل مشاهده نیست.

## قواعد خاص در موتور

- `backend/app/text2sql/understood_engine.py:151,171,563,808` تصمیم‌های ثابت دربارهٔ هویت، شمارش، پاسخ عمومی و وضعیت فرصت را در هماهنگی اجرای مدل قرار می‌دهد.
- `backend/app/text2sql/understood_engine.py:1016,1303,1347,1428` قواعد سنجهٔ دامنه، ActivityType و مبلغ را در موتور مشترک نگه می‌دارد.
- `backend/app/text2sql/engine.py:424,467,495,521` و `backend/app/text2sql/bound_engine.py:249,270,283,340` برنامهٔ قطعی، قواعد join و نام ستون‌های زمان را در مسیرهای برنامه‌ریزی تعبیه کرده‌اند.
- `backend/app/text2sql/live.py:188` و `backend/app/text2sql/understood_sql.py:230` جزئیات جدول‌ها و projection CRM را به wiring و کامپایل SQL می‌آورند.
- `backend/app/services/question_router.py:1055,1837` و `backend/app/services/incident_sql.py:2705` برای تشخیص نیت و استخراج هویت به عبارت‌های ثابت فارسی متکی‌اند.
- `backend/app/text2sql/active_answers.py:5,19` و `backend/app/text2sql/entity_display.py:206,214` پاسخ، راهنما و برچسب ثابت فارسی دارند.
- `backend/app/text2sql/dashboard.py:113,154,169,186,277` تعریف کارت، فیلدهای بازبینی‌شده و برچسب‌های Dynamics را ترکیب می‌کند.

## فلگ‌ها و مسیرهای آزمایشی

- `backend/app/core/config.py:240,241` فلگ‌های `SCHEMA_AI_FILL` و `POST_ACTIVATE_CHECK` را تعریف می‌کند. در کد برنامه مصرف‌کننده‌ای برای تغییر رفتار پیدا نشد. `backend/app/text2sql/runtime_flags.py:5–9` همهٔ فلگ‌های بولین را در وضعیت مؤثر می‌آورد.
- مسیر قواعد قطعی پشت `OFFLINE_RULES_ENABLED` انتخاب می‌شود. وضعیت استفادهٔ واقعی نامشخص است. `backend/app/core/config.py:233` و `backend/app/text2sql/live.py:183–187`.
- مسیر آزمایشی Gemini با fixture و انتخاب provider مالک هم‌پوشانی دارد. فلگ‌های نصب واقعی نامشخص‌اند. `backend/app/core/config.py:156–157` و `backend/app/text2sql/live.py:126–151`.
- پل چت legacy و Text2SQL علاوه بر فلگ موتور، فلگ یکپارچه‌سازی دارد. `backend/app/services/chat_service.py:3616,3626–3633` و `backend/app/text2sql/live.py:220–222`.
- `patch_router.py:1`، `patch_incident_sql.py:1` و `artifacts/snapshot_pre_c2/backend/app/services/chat_service.py:1` ابزار موقت یا کپی تاریخی‌اند. [شاخه‌های آزمایشی](BRANCHES.md) سابقهٔ تغییرات را نشان می‌دهند.

## تکرار و اندازه

| مسیر و خط | مشاهده |
| --- | --- |
| `backend/app/services/question_router.py:341,362` و `backend/app/services/timefilter.py:86,106` | بدنه‌های تبدیل میلادی ↔ جلالی در AST یکسان‌اند. |
| `backend/app/text2sql/engine.py:167,231,246` و `backend/app/text2sql/understood_engine.py:132,327` | انتخاب زمان پیش‌فرض و تشخیص فیلتر تاریخ در دو مسیر آمده است. |
| `backend/app/text2sql/service.py:337` و `backend/app/text2sql/understood_engine.py:846` | هر دو مسیر ساخت، اعتبارسنجی و خواندن SQL را هماهنگ می‌کنند. |
| `backend/app/services/chat_service.py:5702,11079` | `_maybe_answer_incident_sql` حدود ۱۵۹۹ خط و `stream_ask` حدود ۷۳۷ خط. |
| `backend/app/services/question_router.py:1837` | `_classify` حدود ۱۲۴۷ خط. |
| `backend/app/services/chat_service.py:4235,2325,3616` | `_personal_sql_answer_impl`، `ask` و `_personal_sql_answer` به‌ترتیب حدود ۶۱۹، ۴۵۹ و ۴۵۲ خط. |
| `backend/app/sql_agent/agent.py:762` و `backend/app/sql_agent/multi_provider_chain.py:198` | `_answer` حدود ۳۸۲ و `execute` حدود ۳۵۲ خط. |
| `backend/app/text2sql/understood_engine.py:107,846` | تفسیر نوبت و ساخت SQL به‌ترتیب حدود ۱۲۹ و ۱۴۰ خط و شامل تصمیم‌های دامنه. |

## وابستگی چرخشی

مسیرهای جدول نسبت به `backend/app/` هستند. این یال‌های رفت و برگشت شامل importهای محلی داخل تابع‌اند. بروز خطای import در اجرا نامشخص است.

| فایل اول و خط | فایل دوم و خط |
| --- | --- |
| `services/chat_service.py:3655` | `sql_agent/owner_diagnostics.py:179` |
| `services/chat_service.py:3690` | `sql_agent/conversational_agent.py:142` |
| `sql_agent/__init__.py:15` | `sql_agent/agent.py:59` |
| `sql_agent/agent.py:372` | `sql_agent/semantic_request.py:442` |
| `sql_agent/catalog.py:252` | `sql_agent/semantic_catalog.py:13` |
| `sql_agent/dynamics_metadata.py:17` | `sql_agent/semantic_catalog.py:317` |
| `sql_agent/executor.py:460` | `sql_agent/local_role_read.py:5` |
| `sql_agent/incident_natural.py:29` | `sql_agent/semantic_request.py:470` |
| `sql_agent/owner_diagnostics.py:178` | `sql_agent/owner_runtime.py:282` |
| `sql_agent/owner_enrollment.py:77` | `sql_agent/owner_runtime.py:234` |
| `sql_agent/owner_enrollment.py:102` | `sql_agent/owner_scope_reapproval.py:64` |
| `sql_agent/owner_provider.py:91` | `sql_agent/owner_runtime.py:333` |
| `sql_agent/owner_runtime.py:209` | `sql_agent/owner_scope_reapproval.py:65` |
| `sql_agent/sql_budget.py:293` | `sql_agent/trace.py:165` |
| `sql_agent/unified_chat.py:97` | `text2sql/engine.py:367` |

CSV همهٔ فایل‌های منبع نسخهٔ تحویل، شامل کپی‌های سورس در شواهد، را با تعداد خط blob پوشش می‌دهد. JSON، فایل پشتیبان و داده‌ها در نقشهٔ ساختار هدف پوشش دارند. مصرف‌کننده از import، launcher و نقطهٔ ورود ثبت‌شده به دست آمده است. «فعال» به wiring یا ورودی قابل مشاهده اشاره دارد و «پشت فلگ خاموش» به پیش‌فرض خاموش در تنظیمات نسخهٔ تحویل. وجود مصرف‌کنندهٔ پویا برای سطر نامشخص به بررسی نصب نیاز دارد.
