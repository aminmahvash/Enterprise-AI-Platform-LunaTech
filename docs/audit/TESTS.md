# آزمون‌ها و شیوهٔ اجرا

مرجع تست واحد `91725b0` است. گزارش‌ها و runnerهای qbank از `origin/snapshot/20261121-dynamics-text2sql-20261110` در `a8992db` قابل بازیابی‌اند. فقط pytest روی تست‌های واحد منتخب اجرا شد.

## ۱. واحد بدون دیتابیس و شبکه

- تست‌های پایتون در `backend/test_*.py` و چند فایل تست ریشه‌اند. نام فایل به‌تنهایی برای تشخیص آفلاین بودن کافی نیست. مسیرهای fixture و تست‌های ترکیبی در `backend/test_text2sql_18006.py`، `backend/test_text2sql_wire.py` و تست‌های `*_live.py` وابستگی‌های دیگری دارند. وضعیت فایل‌های منفرد در [نقشهٔ ماژول‌ها](MODULE-MAP.csv) آمده است.
- نمونه‌های آفلاین این اجرا شامل پاسخ عمومی و زمان، گارد SQL، نمایش عدد، retry مدل جعلی، فیلتر هویت و نسخه‌بندی اسکیما با فایل موقت و stub است. وابستگی‌ها Python و pytest، وابستگی‌های اعلام‌شده در `requirements.txt`، دادهٔ fixture در درخت کد و ASGI درون فرایند برای برخی قراردادها هستند.
- تست واحد رابط زیر `frontend/tests/` و `frontend/src/utils/resultChart.test.js` است. فرمان Node از ریشهٔ frontend و پس از تأمین وابستگی‌های آن `node --test tests/*.test.cjs src/utils/resultChart.test.js` است. این دسته در اجرای pytest وارد نشد.

اجرای pytest از پوشهٔ `backend` یک کپی موقت از بلاب‌های تحویل انجام شد. بارگذاری خودکار افزونه‌ها غیرفعال بود. اتصال socket، ایجاد سرور، آغاز زیرفرایند و اتصال‌های ODBC و SQLite در فرایند تست مسدود شدند.

```powershell
python -B -m pytest -q -p no:cacheprovider --continue-on-collection-errors test_active_schema_routing.py test_delivery_guard.py test_entity_filter.py test_owner_model_retry.py test_schema_activity_display.py test_schema_draft_fix.py test_schema_panel_projection.py test_schema_version_history.py test_time_display_defaults.py test_active_general_answers.py test_delivery_decimal.py test_entity_display.py test_entity_fast_path.py test_entity_names.py test_fluent_display.py test_negative_scope.py test_qbank_context_dates.py test_sql_safety_contract.py
```

| نتیجهٔ pytest | شمارش |
| --- | --- |
| موفق | ۱۰ |
| ناموفق در اجرای تست | ۰ |
| خطا در جمع‌آوری | ۱۵ فایل |
| نام تست‌های ناموفق | موردی در مرحلهٔ اجرای تست وجود ندارد. |

موفق‌ها از `test_time_display_defaults.py`، `test_active_general_answers.py` و `test_qbank_context_dates.py` هستند. خطای جمع‌آوری همهٔ موارد زیر نبود `sqlglot` در محیط آفلاین بود. نتیجهٔ موردهای این فایل‌ها نامشخص است.

- `test_active_schema_routing.py`، `test_delivery_guard.py`، `test_entity_filter.py`، `test_owner_model_retry.py`
- `test_schema_activity_display.py`، `test_schema_draft_fix.py`، `test_schema_panel_projection.py`، `test_schema_version_history.py`
- `test_delivery_decimal.py`، `test_entity_display.py`، `test_entity_fast_path.py`، `test_entity_names.py`
- `test_fluent_display.py`، `test_negative_scope.py`، `test_sql_safety_contract.py`

## ۲. رگرسیون R01 تا R15 و پذیرش A1 تا A8

| دسته | محل و شیوهٔ اجرا | وابستگی |
| --- | --- | --- |
| R01–R15 | `qbank/followup_close_regression.py:2–37`، `qbank/FOLLOWUP-OVERVIEW-R-FINAL.json` و `qbank/CLARIFY-V2-R-AFTER.json` در `a8992db`. ورود از `python qbank/followup_close_harness.py` در محیط آرشیو تنظیم‌شده انجام می‌شود. harness زیرمجموعهٔ A را هم پوشش می‌دهد. | مالک احراز‌شده، حالت زنده، نسخهٔ فعال اسکیما، provider مجاز و SQL Server برای SQL مرجع. helper واردشده در `qbank/followup_close_harness.py:11` نیز باید در محیط آرشیو موجود باشد. |
| A1–A8 | شناسه‌ها در `qbank/CRM_Test_Questions_v2-results.xlsx.inspect.ndjson` در `a8992db` ثبت شده‌اند. ورودی و خروجی شیت در `qbank/CRM_Test_Questions_v2.xlsx` و `qbank/CRM_Test_Questions_v2-results.xlsx` است. رانر عمومی `qbank/runner.py:195–198` گزینهٔ `--ids` دارد. اجرای آن در ریشهٔ آرشیو و بعد از تأمین داده و API از راه `python qbank/runner.py --ids <case-ids>` است. قالب و تطابق همهٔ شناسه‌های شیت با این گزینه نامشخص است. | API مالک زنده، SQL Server برای نتیجهٔ مرجع، دادهٔ ورودی تأییدشده و provider مناسب. |
| شواهد دیگر | `_handoff/review_out/dynamics-sales-b-20261104/suite34_matrix.json` و `run_suite34.py` در اسنپ‌شات پایه یک ماتریس و runner پذیرش قدیمی‌تر دارند. تطابق آن با همهٔ کیس‌های qbank نامشخص است، چون دو تاریخچهٔ اجرا و قالب شواهد جدا دارند. | محیط زندهٔ تعریف‌شده در همان runner و مقادیر مرجع خصوصی. |

فایل‌های `backend/test_incident_count_chat_acceptance.py`، `backend/test_incident_date_filter_acceptance.py` و `backend/test_sql_limited_acceptance.py` پوشش پذیرش دیگری دارند. آن‌ها جای manifest کامل R/A را پر نمی‌کنند.

## ۳. ابزار دستی

- `scripts/server_acceptance.py:112–119`: از ریشه با `python scripts/server_acceptance.py --help` ورودی CLI معلوم می‌شود. اجرای آزمون به endpoint چت و سرویس در حال اجرا وابسته است.
- `scripts/live_test_suite.py:3,46` و `scripts/live_stream_check.py`: اجرای مستقیم با Python برای HTTP و استریم روی سرویس زنده. `scripts/health_check.py` و `health_check.bat` وضعیت سرویس را می‌گیرند.
- `backend/scripts/{discover_sql_pilot_metadata,refresh_sql_agent_catalog,sql_fetch_recorder}.py` و `scripts/generate_schema.py`: ابزار متادیتا یا شواهد SQL. اجرای مستقیم CLI به نصب SQL Server، grant خواندنی و محیط تعیین‌شده وابسته است.
- `qbank/{dashboard_live,delivery_check,dashboard_browser,delivery_browser}.py`: ابزار پذیرش و مرورگر برای workspace تاریخی `a8992db`. وابستگی‌ها شامل state مالک، اسکیما، provider و حسب مورد مرورگر است.
- `run_all_tests.bat` و `backend/run_phase3_audit_wrapper.py`: ورودی‌های دسته‌ای تاریخی‌اند. برای نتیجهٔ آفلاین این کارت فقط فهرست صریح فایل‌های بالا استفاده شد.
