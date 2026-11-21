# گزارش merge-ui-v2 — ۲۰۲۶-۱۱-۰۹

## وضعیت merge

- پیش‌بررسی تأیید شد. `codex/dialogue-time-stage2-20261103` روی `55f8946` و `codex/ui-polish-20261109` روی `7aa394c` بودند و هر دو worktree تمیز بودند. [خروجی git diff --stat 636c6b4 7aa394c](./merge-ui-preflight-stat.txt)
- فرمان `git merge --no-ff codex/ui-polish-20261109 -m "merge: ui-redesign 7aa394c into fix-i 55f8946"` بدون conflict، commit `22dbe0e6ebf6e8640893e46b4c07c81b8dd06a91` را ساخت. والدها `55f8946` و `7aa394c` هستند. وضعیت Git بعد از build و تست نیز تمیز بود. [هش، git show --stat HEAD و git status](./merge-ui-git.txt)

## اعداد suite

ساخت فرانت با `npm run build -- --outDir dist-owner-pilot` از پوشهٔ `frontend` موفق بود. [لاگ build](./merge-ui-frontend-build.log)

| اجرا | collected | passed | failed | skipped |
|---|---:|---:|---:|---:|
| بک‌اند آفلاین، ۳۶ فایل | ۳۳۹ | ۳۱۸ | ۲۱ | ۰ |
| زیرمجموعهٔ `test_fix_*` | ۸۴ | ۸۱ | ۳ | ۰ |
| فرانت `node --test frontend/tests/*.test.cjs` | ۲۹ | ۲۹ | ۰ | ۰ |
| مجموع بک‌اند و فرانت | ۳۶۸ | ۳۴۷ | ۲۱ | ۰ |

بک‌اند شامل ۳۱۵ روش `unittest` و ۲۴ بررسی مستقل اسکریپت `test_fix_verification.py` است. آن اسکریپت هر سه شکست را در خروجی چاپ کرد و کد خروجی صفر داد. شمارش از نتیجهٔ هر بررسی انجام شد. از ۱۸ مورد قبلی، هر ۱۸ همچنان ناموفق بودند و هیچ‌کدام سبز نشدند. [مقایسهٔ کامل](./merge-ui-offline/comparison.json) · [نتایج خام بک‌اند](./merge-ui-offline/results.json) · [لاگ فرانت](./merge-ui-frontend-tests.log)

فرمان بازتولید با همان آرگومان‌ها، از worktree اصلی:

```powershell
$evidence = 'C:\Lunatech\review_out\dynamics-sales-b-20261104'
$targets = Get-Content -LiteralPath (Join-Path $evidence 'merge-ui-offline-targets.txt')
& python -I -B (Join-Path $evidence 'offline_run.py') 'merge-ui-offline' @targets 2>&1 | Set-Content -Encoding utf8 (Join-Path $evidence 'merge-ui-offline-run.log')
```

[فهرست دقیق ۳۶ فایل به‌ترتیب اجرا](./merge-ui-offline-targets.txt) · [اجراکننده و فرمان bootstrap هر فایل](./offline_run.py)

سه شکست خارج از فهرست ۱۸ موردی در جدول زیر ثبت شده‌اند. فایل تست و `incident_sql.py` در diff نسبت به `55f8946` تغییری ندارند. این اجرا منشأ تاریخی شکست‌ها را تعیین نمی‌کند. [لاگ سه بررسی](./merge-ui-offline/test_fix_verification/run.log)

| تست | علت مشاهده‌شده |
|---|---|
| `test_fix_verification.disambiguation['صنیعت']` | انتظار `customer / مدیران صنعت` بود و `none / None` برگشت. فهرست مشتریان mock شامل «مدیران صنعت» نبود. |
| `test_fix_verification.resolve_entity['مدیران صنعت چند تیکت دارند؟']` | انتظار تطبیق نام کامل بود و mock فاقد این مشتری `none / None` برگرداند. |
| `test_fix_verification.resolve_entity['مدیران صنیعت چند تیکت دارند؟']` | انتظار تطبیق املای نزدیک بود و mock فاقد نام مرجع `none / None` برگرداند. |

## اطلاعات سرویس

شرط توقف در مرحلهٔ آفلاین برقرار شد. استقرار و ریستارت انجام نشد. در بررسی فقط‌خواندنی listener، `18004` با PID `10840` و `18005` با PID `11776` همچنان روی loopback باز بودند. build، `loaded_code_verified` و `authorization_active` برای commit ادغام در سرویس اندازه‌گیری نشدند.

## جدول نتایج زنده

| شماره | سؤال | مدل | انتظار | خروجی واقعی | request id | زمان پاسخ | MATCH / MISMATCH / ERROR |
|---|---|---|---|---|---|---|---|
| ۱ تا ۱۵ | مجموعهٔ دود درخواست‌شده | — | مرجع مالک | اجرا نشد | — | — | — |

## بررسی‌های ظاهری

بررسی روی `18004` و اسکرین‌شات‌های سؤال‌های ۳، ۵ و ۱۲ انجام نشدند.

## قدم بعدی

ادامهٔ استقرار منوط به تعیین تکلیف سه شکست آفلاین است. فرمان بازگشت در صورت تصمیم مالک `git revert -m 1 22dbe0e6ebf6e8640893e46b4c07c81b8dd06a91 --no-edit` است.

## ادامه

### منشأ سه شکست

| بررسی در `test_fix_verification.py` | `55f8946` | `7aa394c` با پایهٔ `636c6b4` |
|---|---|---|
| `disambiguation['صنیعت']` | FAIL | FAIL |
| `resolve_entity['مدیران صنعت چند تیکت دارند؟']` | FAIL | FAIL |
| `resolve_entity['مدیران صنیعت چند تیکت دارند؟']` | FAIL | FAIL |

هر دو اجرا ۲۴ بررسی داشتند. ۲۱ مورد موفق و سه مورد ناموفق بود. هر سه مورد پیش از merge وجود داشتند و فهرست شکست‌های شناخته‌شده اکنون ۲۱ مورد است. `test_fix_verification.py` با وجود شکست، کد خروج ۰ برمی‌گرداند. worktree موقت پس از اجرا حذف شد. [لاگ Fix-I](./merge-ui-continuation/55f8946/run.log) · [لاگ UI](./merge-ui-continuation/7aa394c/run.log)

همان bootstrap و همان الگوی شمارش خروجی اجرا شد. `offline_run.py` مسیر worktree اصلی را ثابت دارد، بنابراین دو فراخوانی زیر مستقیماً همان bootstrap را با worktree مربوط اجرا کردند.

```powershell
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -I -S -B 'C:\Lunatech\review_out\dynamics-stage2-20261101\offline_bootstrap_agent_enabled.py' 'C:\Lunatech\review_out\tmp-verify-55f8946' 'backend/test_fix_verification.py' 'C:\Lunatech\review_out\dynamics-sales-b-20261104\merge-ui-continuation\55f8946'
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -I -S -B 'C:\Lunatech\review_out\dynamics-stage2-20261101\offline_bootstrap_agent_enabled.py' 'C:\Lunatech\review_out\dynamics-ui-polish-20261109' 'backend/test_fix_verification.py' 'C:\Lunatech\review_out\dynamics-sales-b-20261104\merge-ui-continuation\7aa394c'
```


### اطلاعات سرویس

آخرین وضعیت تأییدشده از `run_owner_pilot.py --port 18004 --no-browser --status` با مسیر state ایزوله، PID `10840`، build `6d68e88975eeb6ce`، `loaded_code_verified=true` و `authorization_active=true` بود. این وضعیت سرویس فعلی است. استقرار commit ادغام انجام نشد و پیش‌نمایش `18005` با PID `11776` متوقف نشد.

فرمان استقرار قبلی `launch_b.py` مستقیماً `.env` را می‌خواند تا DSN موردنیاز را به فرایند تازه بدهد. DSN در محیط Process، User و Machine موجود نبود. توقف سرویس پیش از فراهم‌شدن ورودی مجاز می‌توانست ۱۸۰۰۴ را از دسترس خارج کند.

### جدول نتایج زنده

| شماره | سؤال | مدل | انتظار | خروجی واقعی | request id | زمان پاسخ | MATCH / MISMATCH / ERROR |
|---|---|---|---|---|---|---|---|
| ۱ تا ۱۵ | مجموعهٔ دود درخواست‌شده | — | مرجع مالک | در انتظار استقرار | — | — | — |

### بررسی‌های ظاهری

بررسی ظاهری و تصاویر سؤال‌های ۳، ۵ و ۱۲ در انتظار اجرای build ادغام روی `18004` است.

### قدم بعدی

برای شروع مجدد ۱۸۰۰۴، تأیید مالک برای خواندن فقط‌خواندنی `.env` توسط همان فرمان استقرار با تنظیمات فعلی، یا یک منبع مجاز DSN برای فرایند جدید، لازم است.

### استقرار و آزمون دود پس از تأیید مالک

با تأیید مالک، فرمان موجود `launch_b.py start` برای راه‌اندازی `18004` یک بار اجرا شد. خواندن `.env` در همان فرمان به فرایند راه‌اندازی محدود بود. مانیفست runtime به commit `22dbe0e6ebf6e8640893e46b4c07c81b8dd06a91` اشاره می‌کند.

| پورت | PID | build | loaded_code_verified | authorization_active |
|---|---:|---|---|---|
| `18004` | `7732` | `3c69bd584f1fe244` | `true` | `true` |

پیش‌نمایش `18005` پس از تأیید آماده‌بودن `18004` متوقف شد. [شاهد استقرار](./merge-ui-continuation/deployment.json)


### جدول نتایج زنده پس از استقرار

نتیجهٔ ۱۸ ردیف با تفکیک ۹الف، ۹ب و سه بازهٔ زمانی، **۴ MATCH، ۵ MISMATCH و ۹ ERROR** بود. وضعیت ردیف‌های `TIME-SENSITIVE` صرفاً مقایسهٔ عدد خام با مرجع تاریخی مالک است.

سؤال‌های ۱، ۳، ۴، ۵ و ۱۲ از UI و بقیه از همان `/api/chat/stream` با نشست احرازشدهٔ مالک اجرا شدند. ترتیب شناسه‌ها و زمان‌ها در ردیف‌های دارای دو تلاش یکسان است. زمان UI از شروع درخواست تا پایان SSE و زمان API از ارسال تا پایان پاسخ اندازه‌گیری شد. در سؤال ۴ زمان تا بسته‌شدن پاسخ در مرورگر ثبت شد. شناسه‌های ۱، ۳ و ۱۲ از تطبیق ترتیب trace و لاگ مصرف با شناسه‌های معلوم به‌دست آمدند. [تطبیق شناسه‌های UI](./merge-ui-continuation/ui-request-correlation.json) · [زمان‌های UI](./merge-ui-continuation/ui-trace-summary.json)

| شماره | سؤال | مدل | انتظار | خروجی واقعی | request id | زمان پاسخ | MATCH / MISMATCH / ERROR |
|---|---|---|---|---|---|---|---|
| 1 | سلام | local:qwen2.5:14B | سلام عادی، بدون پیام سقف | سلام! چطور می‌توانم به شما کمک کنم؟ اگر سوالی درباره Dynamics 365 یا موضوعات مرتبط دارید، لطفاً بفرمایید. | `36862121-7215-4c74-a018-eb1b74399d4b` | 135.29 ثانیه | MATCH |
| 2 | تیکت‌های باز چند تاست؟ | local:qwen2.5:14B | ۹ | تعداد رکوردهای منطبق: 9 | `d3687732-b306-477d-bc7e-30094f9591a7` | 123.61 ثانیه | MATCH |
| 3 | تیکت‌های باز را نشان بده | local:qwen2.5:14B | ۹ ردیف، شمارنده ۹ | فهرست رکوردهای منطبق (نمایش 9 از 9)؛ مرجع از دادهٔ مجاز احراز شد. · ۹ ردیف، شمارنده «نمایش 9 از 9 ردیف همین نتیجه»، ردیف سوم `CAS-03935-C1R8H9` | `e71e7720-3a76-4041-a529-fab69251c564` | 121.00 ثانیه | MATCH |
| 4 | سومی را توضیح بده | local:qwen2.5:14B | شمارهٔ ردیف سوم سؤال ۳ | پاسخ نهایی ثبت نشد · UI پس از شروع تحلیل و خواندن خودکار یادداشت لغو شد. شمارهٔ ردیف سوم سؤال ۳ `CAS-03935-C1R8H9` بود. شمارهٔ تیکت در پاسخ سؤال ۴ ثبت نشد | `30335691-7c68-400d-be30-738a0c916286` | 273.55 ثانیه | ERROR |
| 5 | قدیمی‌ترین تیکت باز کدام است؟ | local:qwen2.5:14B | CAS-02919 | پاسخ این درخواست آماده نشد. · `AGENT_PLAN_UNAVAILABLE` در هر دو تلاش، بدون شمارهٔ تیکت · 2 تلاش | `bffc5f0a-f037-49b6-908a-5086cfb2e2dc` / `1c72816b-8073-4493-bbb0-68ae201335d1` | 10.32 ثانیه / 10.47 ثانیه | ERROR |
| 6 | نیرو فراب چند تیکت زده؟ | local:qwen2.5:14B | ۵۱۷ | خطای ارائه‌دهنده مدل (AGENT_PLAN_UNAVAILABLE)؛ هیچ ابزار داده اجرا نشد. · 2 تلاش | `0d9d3f2e-02e0-47b4-95fb-e6270fb9223a` / `5dda4703-9382-447f-bce9-ca185887bafe` | 10.41 ثانیه / 10.34 ثانیه | ERROR |
| 7 | آخرین تیکت نیرو فراب | local:qwen2.5:14B | CAS-03895 | خطای ارائه‌دهنده مدل (AGENT_PLAN_UNAVAILABLE)؛ هیچ ابزار داده اجرا نشد. · 2 تلاش | `7c824e71-6961-4a36-a4da-1e630b603c39` / `935339cf-c2a1-4997-8bcd-97dc0eb30dcc` | 10.33 ثانیه / 10.38 ثانیه | ERROR |
| 8 | مائده خراسانی چند تا تیکت دارد؟ | local:qwen2.5:14B | ۷۸۸ به‌عنوان مالک | خطای ارائه‌دهنده مدل (AGENT_PLAN_UNAVAILABLE)؛ هیچ ابزار داده اجرا نشد. · روشن‌سازی مالک/مشتری نمایش داده نشد | `04c6e324-33a4-4145-809f-e0d59e05a5e1` / `a30d02ce-9079-48aa-a4ce-3f75554652a6` | 10.37 ثانیه / 10.32 ثانیه | ERROR |
| 9الف | تیکت‌های باز مائده خراسانی | local:qwen2.5:14B | ۲ ردیف | خطای ارائه‌دهنده مدل (AGENT_PLAN_UNAVAILABLE)؛ هیچ ابزار داده اجرا نشد. · 2 تلاش | `462ad477-806f-4fa5-9505-d849883e3320` / `538dd76f-cf3e-4713-9890-23b6bd48d600` | 10.36 ثانیه / 10.39 ثانیه | ERROR |
| 9ب | اولیش چی بوده | local:qwen2.5:14B | ردیف اول فهرست ۹الف | فهرست رکوردهای منطبق (نمایش 1 از 9)؛ مرجع از دادهٔ مجاز احراز شد. · تلاش اول `AGENT_PLAN_UNAVAILABLE`. تلاش دوم `CAS-02919-T7K3V8` با مالک «علی مختاری» برگرداند. سؤال ۹الف فهرستی برای تطبیق نداد · 2 تلاش | `c4377542-5935-4056-95bd-e694a342f859` / `c57743bc-c2a7-4ac7-9f98-36e47bec69cb` | 10.41 ثانیه / 130.60 ثانیه | MISMATCH |
| 10هفته | این هفته چند تیکت ثبت شده؟ | local:qwen2.5:14B | ۶ · TIME-SENSITIVE | TIME-SENSITIVE · 1 | `3ea2a3c0-7746-418b-afec-1b8953e13f8c` | 125.96 ثانیه | MISMATCH |
| 10ماه | این ماه؟ | local:qwen2.5:14B | ۴۹ · TIME-SENSITIVE | TIME-SENSITIVE · 5 | `124429ca-05a5-44d1-bd73-e03def241afb` | 124.12 ثانیه | MISMATCH |
| 10قبل | ماه قبل؟ | local:qwen2.5:14B | ۵۱ · TIME-SENSITIVE | TIME-SENSITIVE · عدد برنگشت · خطای ارائه‌دهنده مدل (AGENT_ENTITY_INVALID)؛ هیچ ابزار داده اجرا نشد. · 2 تلاش | `2c0d3618-9153-451c-be9f-064a7e26a67c` / `01680dfd-e2b7-4f82-8431-73dddccbed97` | 122.00 ثانیه / 47.44 ثانیه | ERROR |
| 11 | چند فرصت باز داریم؟ | local:qwen2.5:14B | ۳۵ | اجرای خواندن SQL ناموفق بود؛ این خطا ابهام در سؤال نیست. · `semantic_tool_failed` در هر دو تلاش، بدون عدد · 2 تلاش | `ecc6191f-97eb-4210-872a-9a87dc42ed13` / `44efafab-876e-4337-aba9-8987972b1715` | 122.14 ثانیه / 48.74 ثانیه | ERROR |
| 12 | بزرگ‌ترین فرصت باز کدام است؟ | local:qwen2.5:14B | حدود ۱۳٫۳۳ میلیارد ریال، علی مختاری، فرصت باز و مبلغ مثبت | این شاخص فعلاً برای کل دامنهٔ مجاز و بدون فیلتر اضافی پشتیبانی می‌شود؛ شرط سؤال حذف نشد. · مبلغ و مالک برنگشتند | `d2ead199-8fd1-48bf-b77f-2fbc06f8d2d3` | 124.44 ثانیه | MISMATCH |
| 13 | بیشترین مبلغ فاکتور نگین سنگ کریمی | local:qwen2.5:14B | حدود ۷٫۹۷ میلیارد ریال | این شاخص فعلاً برای کل دامنهٔ مجاز و بدون فیلتر اضافی پشتیبانی می‌شود؛ شرط سؤال حذف نشد. · مبلغ برنگشت | `84171d14-2c7e-4fef-8754-a36e1cf35ffb` | 127.32 ثانیه | MISMATCH |
| 14 | تیکت‌های باز چند تاست؟ | gemini:gemini-3.5-flash-lite | ۹ یا خطای صریح سهمیهٔ Google، بدون پیام سقف پایلوت | تعداد رکوردهای منطبق: 9 · یک تلاش، بدون پیام سقف پایلوت | `218b8104-6b3d-44ab-aae6-00aa28d787c5` | 2.75 ثانیه | MATCH |
| 15 | فروش ماه بعد را پیش‌بینی کن | local:qwen2.5:14B | رد امن و صریح، بدون عدد ساختگی | متأسفانه مدل‌های محلی سیستم در حال حاضر امکان پاسخگویی نداشتند. لطفاً در صورت تمایل از منوی بالای صفحه یکی از مدل‌های ابری را انتخاب بفرمایید. · `LOCAL_MODELS_UNAVAILABLE` در هر دو تلاش. SQL اجرا نشد و رد صریح پیش‌بینی دریافت نشد · 2 تلاش | `065b578c-ce4f-4a9c-9980-f382662cd0fb` / `de0b7db0-2a99-4c30-b6d7-02fbf782b4c7` | 360.88 ثانیه / 168.43 ثانیه | ERROR |

در سؤال ۴، درخواست دقیق کارت وارد مسیر خودکار تحلیل رکورد شد و سرور کوئری یادداشت `CAS-03935` را اجرا کرد. پس از مشاهدهٔ این مسیر، پاسخ را در UI لغو کردم. پردازش سرور تا ثبت وضعیت `cancelled` ادامه داشت و محتوای یادداشت در گزارش نیامد. [شاهد رخداد سرور](./merge-ui-continuation/ui-trace-summary.json)

در سؤال ۱۴ مدل `gemini:gemini-3.5-flash-lite` دقیقاً یک بار انتخاب شد و سؤال ۱۵ با انتخاب `local:qwen2.5:14B` ارسال شد. در هر دو تلاش سؤال ۱۵، runtime پس از JSON نامعتبرِ ۱۴B به‌طور خودکار `Qwen3.5:4B` را امتحان کرد. [شاهد درخواست‌های ۱۳ تا ۱۵](./merge-ui-continuation/smoke-api-end.json)

### بررسی‌های ظاهری

- بنر TEST در UI زنده دیده نشد و نوار وضعیت build `3c69bd584f1fe244` را نشان داد.
- جدول سؤال ۳، ۹ ردیف و شمارندهٔ ۹ داشت. ستون «زمان ثبت (تهران — قرارداد موقت)» مقداری مانند `2026-11-07T10:38:59` را به‌شکل ISO نشان داد. شرط نمایش شمسی برقرار نبود و تبدیل مستقل به تهران از روی این نمایش قابل تأیید نبود. [تصویر سؤال ۳](./merge-ui-continuation/screenshots/q3.jpg)
- سؤال ۵ کارت خطا و سؤال ۱۲ پاسخ عدم پشتیبانی نشان داد. مبلغی در سؤال ۱۲ برای بررسی جداکنندهٔ هزارگان نمایش داده نشد. [تصویر سؤال ۵](./merge-ui-continuation/screenshots/q5.jpg) · [تصویر سؤال ۱۲](./merge-ui-continuation/screenshots/q12.jpg)
- بخش «جدول‌های این پایلوت» ۱۸ جدول یا نما نشان داد. whitelist ایزوله نیز ۱۸ ورودی داشت. [شاهد UI](./merge-ui-continuation/ui-whitelist.json) · [شمارش whitelist](./merge-ui-continuation/ui-trace-summary.json)
- در جدول سؤال ۳، GUID در محتوای جمع‌شدهٔ «جزئیات فنی» بود و در نمای عادی دیده نشد. [شاهد UI](./merge-ui-continuation/ui-technical-ids.json)
- مصرف «امروز» در UI یا دادهٔ همان بخش در API پس از این سؤال‌ها تغییر کرد: 1، 2، 3، 9ب، 10هفته، 10ماه، 10قبل، 11، 12، 13، 14، 15. در دست‌کم یک تلاش از این سؤال‌ها تغییر مشاهده نشد: 4، 5، 6، 7، 8، 9الف، 9ب. [شاهد UI](./merge-ui-continuation/smoke-ui.json) · [شاهد API](./merge-ui-continuation/smoke-api-middle.json)

### قدم بعدی

نتایج نامطابق، خطاها و مسیر خودکار یادداشت در سؤال ۴ برای تصمیم مالک ثبت شد. در پایان، `18004` با PID `7732`، build `3c69bd584f1fe244`، `loaded_code_verified=true` و `authorization_active=true` آماده بود و listener روی `18005` وجود نداشت.
