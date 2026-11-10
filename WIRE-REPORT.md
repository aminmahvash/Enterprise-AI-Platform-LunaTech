# گزارش text2sql-wire-20261110

## وضعیت

کد اتصال در شاخهٔ `codex/text2sql-20261110` از `79e28b2` آماده و آفلاین بررسی شد. هیچ اجرای زنده، درخواست Gemini، اتصال ODBC یا ثبت مالک انجام نشد. از ۱۸۰۰۴ فقط فهرست ستون‌ها و روابط در `scope-baseline.json` و `schema_catalog.json` خوانده شد. worktree، فرایند، state و دفتر آن تغییر نکردند. `.env`، `owner.bin`، پورت ۱۸۰۰۱ و `launcher.bat` در این مأموریت استفاده نشدند.

**فعال‌کردن فلگ به‌تنهایی پذیرش زنده را تضمین نمی‌کند.** استفاده از مسیر جدید به همان ثبت مستمر معتبر ۱۸۰۰۴، سیاست موجود `catalog_llm_record_v1` و پروفایل از قبل تأییدشدهٔ انتخابی وابسته است. اگر دفتر مشترک پذیرش دمو هنوز در runtime فعال باشد، مسیر تازه با `budget_conflict` پیش از ارسال متوقف می‌شود. هیچ فلگ یا دستور فرعی برای عبور از آن اضافه نشده است.

## اتصال و بودجه

- `launch_b.py` همان `run_owner_pilot.py` و `build_runtime()` را اجرا می‌کند. فقط در پورت ۱۸۰۰۴ با `TEXT2SQL_ENABLED=true`، پس از چک‌های موجود هویت و Reader، `install_live()` فراخوانی می‌شود. `POST /api/text2sql` از همان cookie، Origin، Host، احراز هویت و ابطال مالک عبور می‌کند. پاسخ احرازشدهٔ `GET /api/local-pilot` قابلیت `capabilities.text2sql=true` را اعلام می‌کند. فلگ خاموش مسیر و capability را اضافه نمی‌کند. [owner_runtime.py:353](backend/app/sql_agent/owner_runtime.py#L353) · [owner_session.py:104](backend/app/sql_agent/owner_session.py#L104) · [live.py:82](backend/app/text2sql/live.py#L82)
- `provider_mode` و `model` از همان انتخابگر مدل مالک به endpoint می‌رسند. `OwnerProviderFactory.select_profile()` و `create_from_profile()` همان فهرست مصوب و قرارداد egress را اعمال می‌کنند. مدل ناشناس، مقصد تأییدنشده و نبود سیاست فعلی با خطای روشن متوقف می‌شوند. تعویض پنهانی پروفایل وجود ندارد. UI مدل اجراشده را از پاسخ نشان می‌دهد. خروجی SQL و ردیف‌ها به Provider ارسال نمی‌شوند.
- دفتر `text2sql-wire-20261110` فقط با فلگ روشن، در پوشهٔ خصوصیِ هم‌سطح state موجود ایجاد می‌شود. مسیر مورد انتظار `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004-text2sql-wire-20261110\budget.sqlite3` است. سقف‌ها **۲۰٬۰۰۰ تلاش SQL** و **۱۰٬۰۰۰ تلاش Provider** هستند. رزرو مستقل در hook ارسال native و درخواست مدل انجام می‌شود. بودجه در restart و خاموش/روشن کردن فلگ باقی می‌ماند. حذف فایل صادرشده باعث توقف می‌شود و دفتر تازه‌ای جای آن ساخته نمی‌شود. مصرف واقعی امروز صفر بود.
- دفتر پذیرش دمو (`acceptance-budget.json`) از مسیر تازه مصرف نمی‌شود. **دفتر native اجباریِ ثبت مالک** جدا از دفتر دموست. Reader موجود برای ثبت هر SQL همچنان این دفتر native را به‌کار می‌برد و سقف جدید جای آن گارد را نمی‌گیرد. اگر شرط عملیاتی فردا این باشد که شمارندهٔ اجباری native ثبت مالک هم تغییر نکند، اجرای SQL با همان ثبت ممکن نیست. این بخش عمداً دور زده نشده است. [acceptance_budget.py:19](backend/app/sql_agent/acceptance_budget.py#L19) · [sql_budget.py:277](backend/app/sql_agent/sql_budget.py#L277) · [trace.py:124](backend/app/sql_agent/trace.py#L124) · [ledger.py:62](backend/app/text2sql/ledger.py#L62)

## محدودهٔ قابل اجرا

کاتالوگ جدید شش منبع را اعلام می‌کند و در startup فقط اشتراک ستون‌ها و روابط با snapshot و grant همان ثبت را می‌گیرد. نتیجهٔ خواندن فهرست فنی در این تاریخ چنین بود.

| منبع | موارد در projection اجرایی | مانع باقی‌مانده |
|---|---|---|
| `dbo.Account` | شناسه، نام، `StateCode`، `Telephone1` و `Address1_City` | `Description`، `IndustryCode`، `WebSiteURL` و `CustomerTypeCode` به‌عنوان فیلدهای درخواستی تعریف شدند، اما در whitelist ثبت فعلی حضور ندارند و وارد projection اجرا نمی‌شوند. تلفن‌های تکمیلی و فکس هم خارج از whitelist هستند. |
| `dbo.Contact` | شناسه، نام، `Telephone1` و `StateCode` | رابطهٔ اجرایی Account به Contact و discriminator والد در whitelist فعلی موجود نیست. |
| `dbo.Incident` | شناسه، شمارهٔ تیکت، `StateCode`، تاریخ خام و قرارداد typed مشتری حقوقی | شرح و عنوان آزاد حذف شده‌اند. تبدیل تاریخ انجام نمی‌شود. |
| `dbo.OpportunityBase` | شناسه، نام، `StatusCode`، `EstimatedValue` و تاریخ خام | `StateCode` در scope ثبت مالک نیست، حتی اگر Reader از نظر SQL اجازهٔ مستقیم آن را داشته باشد. معادل‌گرفتن `StatusCode` با معیار مرجع درست نیست. مبنای واحد مبلغ هم تأیید نشده است. |
| `dbo.InvoiceBase` | شناسه و شماره، `TotalAmount`، `TransactionCurrencyId`، وضعیت، تاریخ و رابطهٔ typed با مشتری | کد/شناسهٔ ریال در این projection تأیید نشده است. بیشینهٔ چند ارز، معیار ریالی مالک را نمی‌سنجد. |
| `dbo.LeadBase` | شناسه، نام، شرکت، وضعیت، تاریخ و رابطهٔ ثبت‌شده با فرصت | نام متنی شرکت جای شناسه و رابطهٔ اجرایی را نمی‌گیرد. |

`Account.Description` حتی اگر در grant معتبر موجود باشد فقط به‌صورت ستون مستقیم Account نمایش داده می‌شود. فیلتر، مرتب‌سازی، تجمیع، CTE و JOIN روی آن رد می‌شوند و مقدار خروجی پیش از پاسخ با ماسک موجود پروژه پوشانده می‌شود. ماسک الگوهای شناخته‌شده را می‌پوشاند. رشتهٔ دلخواهِ بی‌برچسب تضمین‌شده نیست. `Annotation`، `AnnotationBase` و دادهٔ مصنوعی در مسیر اجرایی مالک جایی ندارند. [lunatech-review.json](backend/app/text2sql/installations/lunatech-review.json) · [catalog.py:131](backend/app/text2sql/catalog.py#L131) · [validation.py:176](backend/app/text2sql/validation.py#L176)

## آزمون آفلاین

سوئیت بازبینی‌شدهٔ repo به‌همراه موارد آفلاین جدیدتر و فرمان‌های تست `run_all_tests.bat` روی دو آرشیو همسان از تگ `demo-freeze-20261111b` و نسخهٔ نهایی اجرا شد. اجرای مستقیم اسکریپت‌های زنده یا کشف نامحدود تست‌ها در دامنه نبود. خروجی **تمام ۱۰۳ فرمان مشترک** از نظر exit code، تعداد تست، شکست، خطا و وضعیت گارد برابر بود. **شکست تازه‌ای نسبت به تگ ثبت نشد.** یک timeout در `test_phase3_stream.py` در هر دو نسخه دیده شد. اعداد زیر خروجی سوئیت‌اند و به معنی سبز بودن خط مبنا نیستند.

| نتیجهٔ Python | تگ | شاخه |
|---|---:|---:|
| فرمان‌ها | ۱۰۳ | ۱۰۵ |
| فرمان‌های با exit غیرصفر | ۴۸ | ۴۸ |
| تست‌های unittest اجراشده | ۶۷۳ | ۷۰۲ |
| شکست‌های unittest با احتساب زیرتست | ۸۹ | ۸۹ |
| خطاهای unittest | ۱۱ | ۱۱ |

دو فرمان اضافهٔ شاخه، ۲۹ تست داشتند که همگی سبز بودند. نسخهٔ اول آرشیو شاخه پیوند وابستگی موجود Vite را نداشت. خطای setup آن در گزارش اجرای اول حفظ شد. عدد بالا از اجرای کامل دوباره پس از همسان‌سازی وابستگی به دست آمد. ۱۳۵ ماژول Python تگ و ۱۴۶ ماژول شاخه بدون تولید bytecode کامپایل شدند. [مقایسهٔ ماشین‌خوان](.runtime-18006/wire/evidence/suite-comparison.json) · [لاگ تگ](.runtime-18006/wire/evidence/tag-full-summary.log) · [لاگ شاخه](.runtime-18006/wire/evidence/final-corrected-summary.log)

تست هدفمند validator قدیمی **۱۲**، نمونهٔ قبلی **۲۳** و wiring جدید **۶** تست سبز داشت. تست wiring از نشست و bootstrap واقعی برنامه با Reader و Provider ساختگی استفاده کرد و انتخاب Gemini، خروجی جدول، رد مدل نامعتبر، مبدأ/نشست نامعتبر، ابطال مجوز، مجوز ستون، ماسک Description و بودجهٔ مستقل را بررسی کرد. build تولیدی Vite موفق بود. فرانت‌اند تگ **۲۹** و شاخه **۳۱** تست با صفر شکست داشتند.

با فلگ خاموش، probe مستقل روی نسخهٔ آرشیوشدهٔ تگ و نسخهٔ نهایی **۲۲ مسیر و ۱۲ پاسخ HTTP** را مقایسه کرد. خروجی نرمال‌شده و هش فایل‌ها یکسان بود. گفتگوی عادی با دادهٔ مصنوعی `200` و مسیر غیرفعال SQL آزاد پس از احراز مالک `403` داد. مقدارهای تصادفی شناسه و زمان پاسخ از مقایسه خارج شدند. سوئیت از dispatch شبکه و ODBC و خواندن فایل محیط جلوگیری کرد. [خروجی تگ](.runtime-18006/wire/evidence/off-tag.json) · [خروجی شاخه](.runtime-18006/wire/evidence/off-final.json)

## دستور فردا، بعد از دمو

این دستورات امروز اجرا نشدند. پس از بررسی وضعیت Git و پایان رسمی سهمیهٔ پذیرش دمو، در PowerShell کاربر مالک اجرا شوند. اگر worktree مقصد روی تگ `demo-freeze-20261111b` یا همان پایهٔ آزموده‌شده نیست، وضعیت را پیش از اعمال بررسی کنید. شناسه‌های اعمال‌شده را برای برگشت ثبت کنید.

```powershell
$wt = 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree'
git -C $wt status --short --branch
foreach ($commit in @('16d2444','7d3feb3','a1ae2c6','6203984','9267896')) {
  git -C $wt diff-tree --no-commit-id --name-only -r $commit
}
$before = git -C $wt rev-parse HEAD
git -C $wt cherry-pick 16d2444 7d3feb3 a1ae2c6 6203984 9267896
if ($LASTEXITCODE -ne 0) { throw 'Cherry-pick needs owner review' }
$wireApplied = @(git -C $wt rev-list "$before..HEAD")
$wireApplied
```

اگر `16d2444` یا هر تغییر آن قبلاً در مقصد اعمال شده، همان commit را دوباره اعمال نکنید. commitهای گزارش `79e28b2` و این گزارش برای اجرا لازم نیستند.

| commit | فایل‌های اعمال‌شده |
|---|---|
| `16d2444` | `.gitignore`، `REPORT.md`، `launcher-18006.bat`، `open-18006.bat`، `backend/run_text2sql_18006.py`، `backend/test_text2sql_18006.py`، `backend/app/core/config.py`، `backend/app/sql/client.py`، `backend/app/sql_agent/mock_pilot.py`، `backend/app/sql_agent/validator.py`، `backend/app/text2sql/{__init__,catalog,fixture,ledger,live,metadata,provider,reader,routes,service,validation}.py`، `backend/app/text2sql/installations/{fixture,lunatech-review}.json`، `frontend/src/components/{ChatPage,Text2SqlPanel}.jsx`، `frontend/src/services/api.js`، `frontend/src/styles/demo.css`، `frontend/src/utils/text2sqlMode.js` و `frontend/tests/text2sql-mode.test.cjs` |
| `7d3feb3` | `backend/app/text2sql/{catalog,service,validation}.py` و `backend/app/text2sql/installations/lunatech-review.json` |
| `a1ae2c6` | `backend/app/sql_agent/{acceptance_budget,owner_runtime,owner_session,trace}.py` و `backend/app/text2sql/{catalog,ledger,live,routes,service}.py` |
| `6203984` | `frontend/src/components/{ChatPage,Text2SqlPanel}.jsx`، `frontend/src/services/api.js` و `frontend/src/utils/text2sqlMode.js` |
| `9267896` | `backend/test_text2sql_wire.py` و `frontend/tests/text2sql-mode.test.cjs` |

**فلگ و ریستارت** در همان پنجرهٔ PowerShell و فقط بعد از دمو. `launch_b.py` فایل محیط اصلی را روی محیط فرایند می‌نشاند. اگر فایل اصلی خودش `TEXT2SQL_ENABLED` را تعریف کند، مقدار آن اولویت دارد. در آن وضعیت قبل از ریستارت، روش رسمی تزریق فلگ باید روشن شود. تغییر فایل محیط لازم نیست.

```powershell
$py = 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
$launchB = 'C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
$env:TEXT2SQL_ENABLED = 'true'
& $py -B $launchB stop
if ($LASTEXITCODE -ne 0) { throw 'Owner stop failed' }
$until = (Get-Date).AddSeconds(30)
while ((Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) -and (Get-Date) -lt $until) {
  Start-Sleep -Milliseconds 300
}
if (Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) { throw '18004 is still listening' }
& $py -B $launchB open
```

ورود را از همان bootstrap رسمی انجام دهید. در پنل مدل، Gemini موجود را انتخاب و سپس «حالت SQL آزاد» را روشن کنید. شناسهٔ درخواست، SQL بازشونده، مدل اجراشده و زمان کنار نتیجه نمایش داده می‌شوند. دفتر `turns.jsonl` در پوشهٔ مأموریت SQL و نام/نوع پارامترها را دارد. مقدار خام پارامترها در آن لاگ نمی‌شود. برای بازتولید پارامترهای خصوصی را از همان مرجع SSMS تحت اختیار مالک بگیرید. اگر مسیر به علت `budget_conflict`، نبود مجوز cloud policy یا نبود scope متوقف شد، همان وضعیت را گزارش کنید و از مسیر چت جایگزین برای ادعای پذیرش استفاده نکنید.

### چک‌لیست مقایسه با SSMS

هر سؤال را یک بار بپرسید. عدد را در جدول زیر با ستون و قید SQL مشخص‌شده مقایسه کنید. aliasهای خروجی را مدل انتخاب می‌کند. ملاک ستون، عبارت SQL مربوط است.

| سؤال | محل نتیجه یا معیار SSMS | وضعیت پیش از اجرای زنده |
|---|---|---|
| تیکت‌های باز چند تاست؟ | ستون `COUNT` یا `COUNT_BIG` با `Incident.StateCode=0`، مرجع ۹ | تست نشده |
| تیکت‌های باز را نشان بده | تعداد ردیف‌های جدول و ستون `TicketNumber` تحت همان قید، مرجع ۹ ردیف | تست نشده |
| نیرو فراب چند تیکت زده؟ | ستون شمارش Incident برای `CustomerId` همان Account و discriminator شرکت، مرجع ۵۱۷ | نیاز به تطبیق هویت؛ تست نشده |
| چند فرصت باز داریم؟ | ستون شمارش تحت `Opportunity.StateCode=0`، مرجع ۳۵ | فیلد در scope ثبت نیست |
| بزرگ‌ترین فرصت باز کدومه؟ | ستون مبلغ تخمینی فرصت باز بر مبنای ریال و شناسهٔ فرصت، حدود ۱۳٫۳۳ میلیارد | فیلد وضعیت و مبنای مبلغ تأیید نشده |
| بیشترین مبلغ فاکتور | ستون بیشینهٔ `TotalAmount` در ارز ریال و در صورت نمایش `InvoiceNumber`، حدود ۷٫۹۷ میلیارد | شناسه/معیار ریال در projection تأیید نشده |
| شماره‌های شرکت نیروفراب را بده | ستون‌های تلفن و فکس Account و تلفن‌های Contact مرتبط | قرارداد کامل شماره‌ها فعال نیست |
| شماره‌های این شرکت | همان ستون‌ها برای همان هویت Account در همان نشست | قرارداد کامل شماره‌ها فعال نیست. اگر سؤال قبل هویت ثبت نکرد، ارجاع هم تأیید نشده است. |
| مخاطب‌های نیرو فراب پاسارگاد کیاند | `FullName` یا شناسهٔ Contact روی رابطهٔ اجرایی به Account صحیح | رابطهٔ اجرایی لازم وجود ندارد |
| فاکتورهای نیرو فراب پاسارگاد | `InvoiceNumber`، `TotalAmount` و `TransactionCurrencyId` در صورت نمایش، با قید `CustomerId` و نوع شرکت | رابطه در projection هست؛ تست نشده |
| مشتری‌هایی که بیشترین تیکت را دارند | `Account.Name` و شمارش تیکت به تفکیک `AccountId`، با قید نوع مشتری و بررسی تساوی رتبه | رابطه در projection هست؛ تست نشده |

برای موارد عددی فقط «برابر»، «نابرابر» یا «قابل‌مقایسه نیست» ثبت شود. شباهت عدد به‌تنهایی برای SQL با تعریف متفاوت کافی نیست. اجرای زندهٔ هیچ مورد در این گزارش ادعا نشده است.

## برگشت

`$env:TEXT2SQL_ENABLED = 'false'` را در همان PowerShell تنظیم کنید و همان توالی `launch_b.py stop`، انتظار برای آزادشدن پورت و `launch_b.py open` را اجرا کنید. دفتر مأموریت حذف نمی‌شود. اگر بازگرداندن کد لازم بود، پس از بررسی worktree، شناسه‌های cherry-pick ثبت‌شده در `$wireApplied` را از جدید به قدیم با `git -C $wt revert --no-edit @wireApplied` برگردانید و با فلگ خاموش ریستارت کنید. اگر پنجره بسته شده، فقط شناسه‌های همان commitهای اعمال‌شده را از Git بازیابی کنید. هیچ reset لازم نیست.
