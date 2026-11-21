# schema-panel-fix-20261118

پنل با بازخورد و نسخه‌های خوانا روشن است. ساخت سه منبع درخواستی تا تأیید دامنهٔ حفاظت‌شدهٔ مالک ناتمام است. آزمون ساخت واقعی روی SystemUser مصوب انجام شد و v14 حفظ شد.

| بخش | وضعیت | کامیت | مدرک |
| --- | --- | --- | --- |
| ۱ · احیای ت | انجام‌شده، بدون conflict | `09f9bc8` | revert b200e98، نمونه‌های ۹ منبع و ۱۵ نمای استاندارد؛ `86c63905df24` تا `dbd791b9ef5f` |
| ۲ · دکمه و بازخورد | بازخورد انجام‌شده، ثبت دامنه ناتمام | `a7beaf3` | `2095c1d64ddd`، `16d715987376` |
| ۳ · نسخه‌ها | انجام‌شده | `1fd4c61` | تعداد جدول و اختلاف جدول‌ها از JSONهای ذخیره‌شده |
| ۴ · ظاهر | انجام‌شده | `dbcc11e` | RTL، فونت محلی، کارت‌ها، مراحل، رنگ وضعیت و جدول ستون |
| ۵ · آزمون | R و SystemUser انجام‌شده، سه پیش‌نویس درخواستی ناتمام | `367b1a5` | دو مرورگر، دو ری‌استارت، ۱۵/۱۵ R |

**علت دقیق دکمه** در Edge روی ActivityPointer، GET `/api/schema/discover?q=ActivityPointer…` و GET `/api/schema/columns?schema=dbo&table=ActivityPointer` هر دو 200 بودند. ۱۶ ستون انتخاب شده بود، JS خطا نداشت و شمار POST به `/api/schema/build-draft` صفر بود. شرط `!source.approved` دکمه را غیرفعال می‌کرد. [SchemaBuilderPanel.jsx](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:267) **خط لاگ** `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\trace-18004\owner-trace.jsonl:4706` دارای `schema_operation / columns / done / 16d715987376` و خط 4707 دارای HTTP 200 است. ساخت پیش‌نویس در این بازتولید درخواست HTTP نداشت.
**محل دامنه** `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\scope-baseline.json`، با بررسی [owner_enrollment.py:95](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:95)، اثرانگشت در خط 123 و تطبیق با مجوز DPAPI مالک در خط 305. approved پنل از snapshot در [schema_manager.py:184](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:184) می‌آید.
**تأیید دستی مالک** تأیید مؤثر به owner.bin وابسته است. دکمهٔ تأیید/لغو دامنه به پنل اضافه نشد و هیچ منبعی تأیید نشد. مسیر `configure_continuous` در [خط 326](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_enrollment.py:326) تغییر دامنه را با `OWNER_SCOPE_REAPPROVAL_REQUIRED` رد می‌کند. در ابزار فعلی مسیر تکمیل این بازتأیید وجود ندارد. **مراحل دستی پیش از افزودن سه منبع** امین باید نام دقیق نماها و ستون‌های خوانای Reader را در بازبینی دامنه تأیید کند، ثبت مجوز حفاظت‌شدهٔ جدید را از مسیر رسمی بازتأیید مالک فراهم کند و سپس 18004 را راه‌اندازی کند. پس از آن discover باید approved=true بدهد و ساخت از خود پنل انجام شود. اجرای سادهٔ configure-owner دامنهٔ تازه را ثبت نمی‌کند.
**داده‌های قدیمی** تاریخ v0،v1،v2،v3،v4،v6 ذخیره نشده و همین موضوع در کارت آن‌ها نوشته می‌شود. ۱۶ فایل schema شامل نسخهٔ آرشیوی v5 و اشاره‌گر فعال، در مقایسهٔ SHA256 قبل/بعد آزمون یکسان ماندند. ۱۴ نسخهٔ قابل بازگشت در فهرست موجود است.
**روش مرورگر** Edge نصب‌شده و Chrome for Testing قابل‌حمل 158.0.8127.36 با Playwright، در حالت headless روی 18004 آزموده شدند. هیچ درخواست بیرونی از صفحه ثبت نشد. [منبع رسمی Chrome آزمایشی](https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json)

| آزمون | ساعت تهران، ۱۸ نوامبر | نتیجه | کد پیگیری |
| --- | --- | --- | --- |
| Edge · سه منبع درخواستی | 11:48 | columns=200، به‌ترتیب ۱۶/۳۱/۲۴ ستون، هر سه approved=false، دلیل کنار دکمه | `ca2d10a66c24`، `0520f125b893`، `a47aac95b118` |
| Chrome · سه منبع درخواستی | 11:46–11:47 | همان تعداد ستون و منع روشن ساخت، بدون خطای JS | `368e81e1140b`، `4f01308931bd`، `18b6388fd9e3` |
| پیش‌نویس SystemUser مصوب در هر دو | 11:47 و 11:48 | POST build-draft=200، ۹ ستون و ۹ عنوان قابل ویرایش، پایه v14، پنل بسته شد | Chrome `a27c75452194`، Edge `4d68a99a9d87` |
| ری‌استارت اول پس از آزمون | 11:50 | PID 12216، build d242589e9ad85373، v14 | `e1908cafa088` |
| ری‌استارت دوم | 11:52–11:53 | PID 7844، همان build، v14، همان ۱۴ نسخه، پیش‌نویس حافظه‌ای با راه‌اندازی جدید پاک شد | `02a629c195e4` |
| R01–R03 · شمارش، لیست، سومی | 11:53:38–11:53:49 | ۱۷، ۱۷ ردیف با همان ترتیب، شرح همان ردیف سوم مطابق Reader | `c6affb37868e`، `5dffb8f152ef`، `ac7770650fb0` |
| R04–R06 · رتبه، فرصت، تلفن | 11:54:00–11:54:15 | ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶، ۳۵، تطبیق تلفن بدون چاپ مقدار | `69e760b3ef09`، `de8f347bb643`، `1d30f31ba827` |
| R07–R11 · کاربر، سمت، ایمیل، مخاطب و ماه | 11:54:23–11:54:58 | ۱۸ کاربر و ۱۸ ردیف، ایمیل مطابق صاحب ۴ تیکت باز، ۸ مخاطب، ۱۰ مخاطب ماه جاری، همه مطابق Reader | `559ae1e4d8ef`، `07672d3e4a2b`، `b181f2663d92`، `a89262e95bbd`، `553f07f7d378` |
| R12–R15 · لیست، چهارمی، فرصت، مشتری | 11:55:03–11:55:24 | ۱۷ ردیف، شرح همان ردیف چهارم، ۳۵ فرصت، ۵۰ مشتری مطابق مجموعهٔ مرجع، بدون شفاف‌سازی | `3a5f23d1bda7`، `8b3cd5a542d1`، `69d6f945b0e2`، `1e886f1bd839` |
| کنترل‌های کد و خطا | 11:50 | build فرانت، ۳ تست Python، آزمون مرورگری ساختگی برای انتظار/موفقیت/403/500/قطع شبکه و کد پیگیری اجرا شد | `test_schema_version_history`، `test_schema_panel_projection`، `schema-panel-ui.test.cjs` |
**عکس‌ها** پوشهٔ [screenshots/schema-panel-fix-20261118](screenshots/schema-panel-fix-20261118/) شامل `edge-versions.png` و `chrome-versions.png`، شش فایل `{edge,chrome}-{ActivityPointer,new_asterisklog,new_CaseTimers}-scope-required.png` و دو فایل `{edge,chrome}-SystemUser-draft.png` است. پیش‌نویس سه منبعِ خارج دامنه ساخته نشد.
**نهایی** HEAD `367b1a5`، git تمیز، 18004 روشن با PID `7844`، build `d242589e9ad85373`، v14. `provider_transport_completed=200` روی همین PID در `c6affb37868e`، owner-trace.jsonl خط 5139 ثبت شد. تگ panel به‌دلیل ناتمام ماندن آزمون سه پیش‌نویس ثبت نشد.
**برگشت کامل** در worktree، `git revert --no-edit 367b1a5 dbcc11e 1fd4c61 a7beaf3 09f9bc8` و سپس دستورهای زیر اجرا شود. برگشت در clone محلی با درخت 5255e11 تطبیق داده شد.
```powershell
$env:GEMINI_KEY_FROM_ENV='true'; $env:TEXT2SQL_ENABLED='true'; $env:UNIFIED_CHAT_ENABLED='true'
$env:OFFLINE_RULES_ENABLED='false'; $env:FLUENT_ANSWER_ENABLED='true'; $env:SCHEMA_BUILDER_ENABLED='true'
$panelPython='C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'; $panelLauncher='C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
& $panelPython -B $panelLauncher stop
while (Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }
& $panelPython -B $panelLauncher start
```

### چک‌لیست شش‌قدمی امین

1. با نشست مالک پنل را باز و v14، نشان فعال و تاریخچه را بررسی کنید.
2. ActivityPointer، new_asterisklog و new_CaseTimers را جستجو و ستون‌ها و پیام تأیید دامنه را بررسی کنید.
3. ابتدا بازتأیید رسمی دامنهٔ دقیق منبع و ستون‌ها را تکمیل کنید. تا approved=true، ساخت این سه منبع متوقف است.
4. منبع مصوب را باز کنید، ستون‌ها و عنوان‌ها را انتخاب کنید و «ساخت پیش‌نویس» را بزنید. پیام سبز و کد پیگیری باید بیاید.
5. ساختار، برچسب‌ها و عنوان‌های پیش‌نویس را بررسی و اصلاح کنید.
6. خودتان «تأیید و فعال‌سازی» را بزنید و شمارهٔ جدید، نشان فعال، اختلاف جدول‌ها و سؤال‌های نمونه را بررسی کنید.
