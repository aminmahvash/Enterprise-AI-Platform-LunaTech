# owner-scope-reapprove-20261118

ابزار در کامیت `0ebd6ff15667b871b20d5ba659a06a4d8bf238d9` اضافه شد. شروع از HEAD تمیز `367b1a5` بود؛ تگ شروع panel وجود نداشت. تگ نهایی `demo-safe-20261118-scope` روی همین کامیت ثبت شد.
بازتأیید با `run_owner_pilot.py --configure-owner --port 18004 reapprove-scope --add schema.table` و حذف با `--remove` انجام می‌شود. `--column schema.table.column` اختیاری است و پیش‌فرض، ستون‌های SELECT مجاز Reader است. هر دو زیرفرمان فقط در ترمینال و با تایپ دقیق «تأیید» ثبت می‌کنند. شناسهٔ یکتا از متادیتای SQL Server بررسی می‌شود. [مرجع Microsoft](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-describe-first-result-set-transact-sql?view=sql-server-ver17)
**تصمیم پیاده‌سازی** مجوز تکمیلی در `scope-approval.bin` با همان DPAPI، SID مالک و SHA256 مجوز پایه ثبت می‌شود. owner.bin پایه حفظ می‌شود. دامنه و سیاست قبلی، اثرانگشت جدید و شمارندهٔ موجود دوباره بررسی می‌شوند. configure_continuous همچنان تغییر دامنه را رد می‌کند.
**پشتیبان و audit** زیر پوشهٔ وضعیت مالک، `scope-backups/<UTC>-<request_id>/` شامل دامنه، مجوز پایه، مجوز تکمیلی قبلی، شمارنده و manifest رمز‌شده است. یک خط JSON در `scope-audit/*.jsonl` زمان، اختلاف منبع/ستون و کد پیگیری را ثبت می‌کند. خطای نوشتن، فایل‌های پیش از ثبت را برمی‌گرداند.
**مرز آزمون** تغییر دامنه فقط روی fixture موقت با DPAPI واقعی همین کاربر و متادیتای ساختگی Reader اجرا شد. در پوشهٔ واقعی، scope-approval.bin و scope-backups ساخته نشده‌اند. ۱۶ فایل schema نیز با حالت آغاز یکسان‌اند و v14 فعال است.

| آزمون | نتیجه | مرجع |
| --- | --- | --- |
| افزودن و ورودی واقعی CLI | ثبت در fixture، discover با approved=true، هر دو زیرفرمان از configure-owner | `test_addition_is_approved…`، `test_actual_command_entry…` |
| منع منبع/ستون و تأیید | Base، Annotation، منبع بی‌مجوز، ستون بی‌مجوز، SID نادرستِ fixture، نبود «تأیید»، اجرای غیرتعاملی و --yes رد شدند | `test_owner_scope_reapproval` |
| restore و پایداری مصرف | دامنه و مجوز قبلی بایت‌به‌بایت برگشتند، مصرف ۲ تلاش حفظ شد، مجوز Reader دوباره بررسی شد | `test_removal_and_restore…`، `test_restore_rejects_columns…` |
| دستکاری و خطای میانه | تغییر baseline، DPAPI، کاتالوگ خام و پشتیبان رد شد؛ خطای تزریقی نوشتن فایل‌ها و شمارنده را به قبل برگرداند | `test_modified_baseline…`، `test_failed_publication…` |
| آزمون‌های کد | ۱۹ تست جدید و ۲۸ تست قبلی سالم؛ ParseFile پاورشل و AST راهنمای Python معتبر | `test_owner_scope_reapproval.py`، continuous/isolation/stage2/launcher |
| R زنده · 12:46–12:47 تهران | ۱۵/۱۵ بدون شفاف‌سازی، برابر Reader؛ باز ۱۷، رتبه ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶، فرصت ۳۵، کاربر ۱۸، بیشترین تیکت ۴، مخاطب ۸ و ماه ۱۰؛ خطای نهایی صفر | کدهای سطر بعد |

`R01=e3abcfcf8851`، `R02=c8d8920f34de`، `R03=4c1d5a4c695e`، `R04=928eac637993`، `R05=84971ee1efb1`، `R06=f3e4df7ea52c`، `R07=084cd4a2c614`، `R08=9d476bfe8a84`، `R09=9e36c834fa9c`، `R10=0e928a6a4727`، `R11=9104c28596c1`، `R12=4173a17bbcd7`، `R13=361c11d7c28c`، `R14=7d3bfaf89189`، `R15=25f55341529b`
**SHA256 فایل‌های واقعی** مسیر پایه `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004` است.

| فایل | قبل | بعد |
| --- | --- | --- |
| scope-baseline.json | `a4494323b4ac4a7a85f7dd020c016bfd7de9c73b6f1ad7fa0a70c6669a6f415c` | `a4494323b4ac4a7a85f7dd020c016bfd7de9c73b6f1ad7fa0a70c6669a6f415c` |
| owner.bin | `e456bd1f66bd3d4489396540b0b694172e81040e4a943844dd23d2698f25986f` | `e456bd1f66bd3d4489396540b0b694172e81040e4a943844dd23d2698f25986f` |
| semantic-catalog/semantic-catalog.json | `7fb75b08ad52daa513fe252e4f503e62e12dc654a76c3f8638eb697e12d844a6` | `7fb75b08ad52daa513fe252e4f503e62e12dc654a76c3f8638eb697e12d844a6` |

**سرور نهایی** PID `16844`، build `a06325e607448b85`، v14، آماده و روشن. روی همین PID، `provider_transport_completed=200` در `e3abcfcf8851`، owner-trace.jsonl خط 5689 ثبت شد. فایل‌های کد شامل owner_enrollment.py، owner_runtime.py، owner_scope_reapproval.py، run_owner_pilot.py و تست آن هستند.
**اجرای امین** [راهنمای PowerShell](OWNER-SCOPE-REAPPROVE.ps1) محیط همان launcher موجود را در حافظه می‌گیرد و ورودی ترمینال را به فرمان رسمی می‌رساند. restart همان شش فلگ مصوب و پورت 18004 را استفاده می‌کند. در PowerShell تعاملی با همان حساب Windows اجرا کنید.
```powershell
$manual = 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1'
& $manual -Action reapprove-scope
& $manual -Action restart
```
**برگشت دامنه در صورت نیاز** با همان تأیید تایپی، آخرین پشتیبان را برگردانید و ری‌استارت کنید.
```powershell
$manual = 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1'
& $manual -Action restore-scope
& $manual -Action restart
```
**برگشت کد** `git -C C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree revert --no-edit 0ebd6ff`، سپس `& $manual -Action restart`. اگر امین دامنه را تغییر داده باشد، ابتدا restore-scope را با کد فعلی اجرا کند. برگشت کد در clone موقت با درخت 367b1a5 تطبیق داده شد.
