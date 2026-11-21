# schema-reliability-hitl-20261116

| بخش | وضعیت | کامیت و برگشت | کد پیگیری |
| --- | --- | --- | --- |
| الف · بازیابی خطا | انجام‌شده | `753f27d` | `3aecf9469e92`، `f88914743226` |
| ب · دامنهٔ شرکت | انجام‌شده | `2c589a3` | `634f83ae3268`، `cca570fa2b97` |
| پ · روشن‌سازی | revert‌شده | `1f3f08c→c53fa10` و `a06f065→5255e11` | `856cace337aa`، `81dad8a6c1ac` |
| ت · محکم‌کاری پنل | revert‌شده | `780ee6c→b200e98` | `3c54dbb42229` |

**قدم صفرِ ادامه، ۱۷ نوامبر 23:46 تهران** خروجی `git status` برابر `nothing to commit, working tree clean` بود. `REVERT_HEAD`، `MERGE_HEAD` و sequencer وجود نداشتند. PID `12652`، build `86606ef3f5153a70`، v14، پیگیری `e1c6e15fc8ea`.
**خروجی git log --oneline -8 در قدم صفر** `780ee6c Show standard CRM views and examples from the active schema` · `c53fa10 Revert "Offer validated conversational options with a bound free-text follow-up"` · `1f3f08c Offer validated conversational options with a bound free-text follow-up` · `2c589a3 Replace remembered company scope with verified current names` · `753f27d Retry transient owner model stages with bounded backoff and visible progress` · `71de407 Distinguish record listings from names and preserve opportunity status rules` · `95c2ffd Revert "Use grounded explicit company names ahead of remembered scope"` · `e6cf8ad Use grounded explicit company names ahead of remembered scope`.
**ترتیب اجرا** گزارش ۵۸ خطی پیش از قدم ۳ در 23:57 ذخیره شد. patch قبلی پ، ۳۲۳۰۸ بایت، و [patch تخت پ](RELIABILITY-HITL-P-FLAT.patch)، ۳۵۵۳۸ بایت، کنار گزارش محفوظ‌اند. [patch قبلی](RELIABILITY-HITL-P.patch)
**الف** حداکثر سه تلاشِ همان مرحله، همان مدل/کلید، مکث نمایی با jitter و رعایت Retry-After در بودجهٔ مکث ۲۰ ثانیه اجرا شد. تصحیح قالب JSON داخل همین سقف است. تست 503→503→200 و 503 دائمی، پیام شلوغی، کد پیگیری و دکمهٔ تکرار اجرا شدند. SQL اجراشده برای بازیابی مدل تکرار نمی‌شود.
**تفکیک ۱۳ «سایر»** ۴ اعلام درستِ منبع غیرفعال (`3be399fb995c`)، ۴ تشخیص معنایی اشتباهِ دسترس‌پذیری منبع (`540ac68476d0`)، ۴ رد دامنه پیش از SQL (`5cf27c7cfa06`) و ۱ رد گارد JOIN (`01090b886848`). timeout، JSON نامعتبر، استثنای اجرای SQL و باگ کد در این ۱۳ مورد، هرکدام صفر مورد تأییدشده داشتند. تطبیق audit بر پایهٔ زمان پایان بود.
**نرخ نهایی قبل/بعد الف** قبل ۲۶/۱۲۵ = ۲۰٫۸٪ با تعریف قبلی trace، شامل ۱ خطای 429، ۱۲ خطای 503 و ۱۳ مورد بالا. پس از الف ۰/۲۰ = ۰٪، چهار 503 بازیابی شد. اندازه و ترکیب دو نمونه متفاوت‌اند. در بازآزمایی ت، سه 503 پیاپی سقف تلاش را تمام کرد.
**ب** دامنهٔ قبلی پیش از پذیرش درخواست جدید پاک می‌شود و lookup نامِ تازه با کلید و نوع واقعی مشتری انجام می‌شود. اصلاح محدودِ related_sources برای شمارش/فهرست مشتری از رد پیش از lookup جلوگیری کرد. رتبه‌بندی بدون نام شرکت با همان شکل باقی ماند. دو توالی شرکت و دکمهٔ حذف فیلتر با Reader تطبیق داشت.
**پ · علت 400** trace تاریخی بدنهٔ خطا را نگه نداشته بود. بازتولید با اسکیمای آرشیوشده و ورودی مصنوعی، `probe-55bf9af7a40c`، HTTP 400 INVALID_ARGUMENT داد. متن کامل خطا «The specified schema produces a constraint that has too many states for serving. Typical causes of this error are schemas with lots of text (for example, very long property or enum names), schemas with long array length limits (especially when nested), or schemas using complex value matchers (for example, integers or numbers with minimum/maximum bounds or strings with complex formats like date-time)».
**پ · نتیجهٔ بررسی قالب** پیام بالا پیچیدگی فضای حالات را تأیید می‌کند. نام یک keyword مشخص در پیام نیامد. دو فیلد اختیاری clarify_question و clarify_options تخت افزوده شد و تعریف فیلدهای قبلی قرارداد برابر ماند. نمونهٔ واقعی قالب تولیدشده `probe-71cb3274b2d7` برابر 200 بود. intent گزینه‌ها سمت سرور ساخته شد.
**پ · علت برگشت** R روی قالب تخت ۱۵/۱۵ مطابق Reader بود، ولی مسیر متن آزاد در تلاش اول دوباره سؤال پرسید و در تلاش دوم، سؤال صریح تیکت بازِ کل دوره را به date_basis برد (`81dad8a6c1ac`). نوبت نهایی ۱۱/۱۲ آزمون هدف مطابق بود. پس از دومین شکست، فقط پ برگشت خورد. تگ hitl ثبت نشد.
**ت** دو ری‌استارت v14 را حفظ کردند. ۱۵ نمای استاندارد با Reader تطبیق داشتند، Lead و Invoice مجوز شیء و ۱۳ نام دیگر وضعیت نیاز به مجوز داشتند. راهنمای VIEW DEFINITION و دکمه‌های نمونه در Edge بررسی شدند. R01 سه 503 گرفت و دو پیگیری بدون نتیجه ماندند. طبق دستور، ت برگشت خورد و این افزوده‌ها عرضه نشده‌اند.

| آزمون | ساعت تهران | نتیجه و عدد Reader | کد پیگیری |
| --- | --- | --- | --- |
| الف · R و پنج پیام اضافه | ۱۶ نوامبر 23:42–23:45 | ۲۰/۲۰ جواب، ۱۵/۱۵ R مستقیم و مطابق، چهار 503 بازیابی | `f6e8bde1d45a…f88914743226` |
| ب · دو توالی و R | ۱۶ نوامبر 23:48–23:52 | مشتری تازه ۰ و ۳، حذف فیلتر ۱۵، رتبه ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶، R برابر Reader | `634f83ae3268` `cca570fa2b97` `62a5fe67caa8…aa62b6503065` |
| تأیید مستقل الف+ب | ۱۷ نوامبر 23:47–23:49 | ۱۵/۱۵ مستقیم، باز ۱۷، فرصت ۳۵، کاربران ۱۸، مخاطب ۸، ماه ۹ | `ecab122d6f14…f2f0f60319ef` |
| ت · دو ری‌استارت و Edge | ۱۷ نوامبر 23:51–23:52 | PIDهای ۱۹۴۱۲/۱۸۹۱۶، build 8de8b218f018450b، v14، نمونهٔ کاربر ۱۸ و مخاطب ۹ | `8b86ab2eed2d` `6fe6d0fd5e27` `0085c72ea34c` `beb53c0e9baf` |
| ت · R و برگشت | ۱۷ نوامبر 23:52–23:56 | ۱۲ پاسخ مطابق، شمارش پس از سه 503 ناموفق، دو پیگیری بدون زمینه | `3c54dbb42229` `9d5c5e95a799` `a4df051249dc` |
| پ تخت · R | ۱۸ نوامبر 00:10–00:12 | ۱۵/۱۵ مستقیم و مطابق Reader | `47002a7f0b50…3a9a830cd635` |
| پ تخت · هدف، دو نوبت | ۱۸ نوامبر 00:13–00:15 | نام یکتا ۵۱۷، گزینهٔ مشتری ۱۰۲، فرصت برنده ۵۶، فاکتور برابر Reader، امروز ۰، کل تیکت ۱۹۰۷، متن آزاد نوبت دوم ناموفق | `e50603a6333b` `4d90f07c85d9` `21dd461b0061` `f013d73c5789` `e254fa3e0079` `81dad8a6c1ac` |
| نهایی پس از برگشت پ | ۱۸ نوامبر 00:17–00:21 | ۱۵/۱۵ مستقیم و مطابق، باز ۱۷، فرصت ۳۵، کاربران ۱۸، بیشترین تیکت کارشناس ۵، مخاطب شرکت ۸، مخاطب ماه ۹، رتبه ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶ | `R01 b67df8b067fe`، `R02 5fe781852884`، `R03 da581a3e877e`، `R04 e997f4bbaebb`، `R05 7f22e95485b8`، `R06 ec7a7e4f7d78`، `R07 f18110daa171`، `R08 6ae1f87b9e8c`، `R09 d6ca37259942`، `R10 63d37d307c31`، `R11 d025761528ff`، `R12 483f502bc72a`، `R13 b86134f8ee55`، `R14 3c213d7b650a`، `R15 4ad6bfff184e` |

**وضعیت نهایی** 18004 روشن، PID `15652`، build `ce6c063eaebabaa5`، v14 و ۹ منبع فعال، HEAD `5255e11` و git status تمیز. revert/merge نیمه‌کاره وجود ندارد. شش فلگ طبق کارت تنظیم شدند و SCHEMA_BUILDER_ENABLED=true است. `provider_transport_completed=200` روی همین PID در `b67df8b067fe` ثبت شد. تگ `demo-safe-20261117-ab` روی `c53fa10` است و درخت آن با HEAD نهایی برابر است.
**تصمیم‌ها** مبنای زمان فروش در کاتالوگ تأیید نشده بود، گزینه‌های کل دوره با هشدار عرضه شدند. نام نیرو فراب در این نوبت یکتا بود، ابهام نام با «شرکت ملک» و گزینه‌های واقعی هم سنجیده شد. تغییر تعداد تیکت باز از ۱۵ به ۱۷ با Reader همان لحظه تأیید شد.
**SSMS و مرورگر** [مرجع خواندنی](SSMS-RELIABILITY-HITL.sql) استثنای هیچ رکورد ندارد. شرط حذف رکورد در فایل قبلی از محدودیت بازکردن رکورد در آزمون شبانه منتقل شده بود و به مرجع عمومی تعلق نداشت. نتیجهٔ مرورگر و SSMS امین همچنان لازم است.
**برگشت کامل مأموریت** دستور زیر در clone محلی آزموده شد و درخت به تگ demo-safe-20261116-schema-v14 برگشت. v14 حفظ می‌شود.
```powershell
Set-Location 'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree'
git revert --no-edit 2c589a3 753f27d
$env:GEMINI_KEY_FROM_ENV='true'; $env:TEXT2SQL_ENABLED='true'; $env:UNIFIED_CHAT_ENABLED='true'
$env:OFFLINE_RULES_ENABLED='false'; $env:FLUENT_ANSWER_ENABLED='true'; $env:SCHEMA_BUILDER_ENABLED='true'
$phasePython='C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'; $phaseLauncher='C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
& $phasePython -B $phaseLauncher stop
while (Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }
& $phasePython -B $phaseLauncher start
```
### چک‌لیست صبح امین با شمارهٔ بخش SQL مرجع

1. نشست مالک، ورودی مدیریت اسکیما و v14 را با Ctrl+F5 بررسی کنید. §۱–۲.
2. شمارش باز را بپرسید، هنگام ازدحام وضعیت تلاش دوباره و پس از اتمام سقف، پیام شلوغی و تکرار همان سؤال را ببینید. §۳–۴.
3. اطلاعات شرکت ملک، انتخاب ملک مقوا، سپس شمارش باز نیرو فراب و انتخاب گزینهٔ واقعی در صورت تعدد نام را اجرا کنید. §۵–۶.
4. «تیکت‌های باز این شرکت»، سپس «بدون این فیلتر» و پنج مشتری برتر را تطبیق دهید. §۶–۷.
5. توالی شرکت را با نام یکتای دیگری تکرار کنید و ارجاع فوری و حذف فیلتر را بررسی کنید. §۶–۸.
6. شمارش، لیست تیکت باز و شرح کل ردیف سوم و چهارم، فرصت باز و تلفن شرکت را تطبیق دهید. §۱۲ و §۱۵.
7. کاربران فعال، فهرست با سمت، ایمیل بیشترین تیکت، مخاطبان شرکت و مخاطب ماه شمسی را بسنجید. §۱۳ و §۱۵.
8. «لیست فرصت‌های باز» و «مشتری‌ها را لیست کن» را بررسی کنید و در مجموع هر ۱۵ سؤال R مستقیم باشد. §۱۵.
9. پس از عرضهٔ مجدد پ، نام چندمعنا، فروش ماه، «اخیراً» و ضمیر بی‌زمینه را هرکدام دو بار با انتخاب گزینه بررسی کنید. §۸–۱۱.
10. پس از عرضهٔ مجدد پ، «چیز دیگری…» را با شمارش باز کل دوره بررسی کنید. §۳ و §۱۱.
11. پس از عرضهٔ مجدد ت، دو ری‌استارت، ۱۵ نام استاندارد، راهنما و کلیک نمونهٔ SystemUser/Contact را بسنجید. §۱–۲ و §۱۳–۱۴.
