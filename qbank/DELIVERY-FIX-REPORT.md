# گزارش تحویل داشبورد و چت — ۲۱ نوامبر ۲۰۲۶

وضعیت ۰، ت، الف، ب و پ با trace و Reader تأیید شد. ج برگشت خورد و خاموش است. ۱۷ تطبیق با Reader در هر ری‌استارت.
در بخش ۰، launch_b.py:24 سقف آزمایشی ۳۶۰ اجرای SQL را به فرایند روزمره می‌داد. PID=11600 روی ۳۶۰ متوقف شد و درخواست پیش از ODBC رد می‌شد. همان شمارنده خطای هر هشت کارت را ساخت. [مسیر رد چت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-SQL-DIAG.json) · [کارت 0341ae9dc000](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-DIAG.json)
دامنه از owner_enrollment.py هنگام راه‌اندازی بررسی می‌شود. v20 دسترسی را عوض نکرد. launcher روزمره دیگر آرگومان سقف را منتقل نمی‌کند. [Git، فلگ‌ها و شواهد آغاز](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-RESUME-PREFLIGHT.json)
کامیت‌ها به‌ترتیب ۰، ت، الف، ب، پ `7513b00`، `d100945`، `c8a106e`، `ad2ac32`، `1ad26ea`. ج `bb38ddc`، برگشت `91725b0`. تگ `demo-delivery-20261121-core` روی `1ad26ea`.
در بخش ج فقط ۱ از ۹ تطبیق داشت. بعضی انتخاب‌ها عدد قابل‌مقایسه برنگرداندند. تأیید Edge برای ج انجام نشد. [نتیجهٔ قبلی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-CHIPS.json) · [patch محفوظ](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/SOURCE-CHIPS-WIP.patch)
نهایی `18004`، PID `10736`، build `f19c4f841a37a031`، v20، Git `91725b0`، trace `445ad39284d7`، تگ `demo-delivery-20261121-fix`.
فلگ‌ها DASHBOARD_TAB=true، RESULT_CHART=true، DASHBOARD_DETAIL=true، SOURCE_CHIPS=false. در کد تحویل SOURCE_CHIPS حذف شده و عملاً خاموش است.
۸۳ تست Python شامل ۶۲ تست رگرسیون و build فرانت موفق بودند. شکست قدیمی test_entity_display جدا. SHA256 تمام 26 فایل یکسان است. [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-HASHES-BEFORE.json) · [بعد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-HASHES-AFTER.json)
در worktree، توقف `& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -B 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\dashboard_launch.py' stop old true true true false`
در worktree، آغاز `& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -B 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\dashboard_launch.py' start old true true true false`
برای برگشت کد، توقف، سپس `git switch --detach demo-delivery-20261121-core` و همان دستور آغاز. مسیر جایگزین `demo-delivery-20261121` با `start old true true` است و همین launcher سقف را جدا می‌کند.
ری‌استارت‌ها 19528 / f19c4f841a37a031 و 10736 / f19c4f841a37a031. سقف آزمایشی در PIDهای آزمون غایب بود. خطاهای موقت 0 مورد. [اول، اعداد و زمان](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-RESUME1.json) · [دوم، اعداد و زمان](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-RESUME2.json)

| آزمون | جواب | Reader | trace |
|---|---|---|---|
| داشبورد امروز/ماه · مخاطبین؛ تیکت‌ها | 0/10؛ 0/73 | 0/10؛ 0/73 | 34c2cade16e1 / 5b29c27212c3 |
| داشبورد امروز/ماه · فرصت‌های فروش؛ فاکتورها | 0/0؛ 0/0 | 0/0؛ 0/0 | b7994de9a3ff / 8d891cb4f7b1 |
| داشبورد امروز/ماه · سرنخ‌ها؛ کاربران CRM | 0/4؛ 0/3 | 0/4؛ 0/3 | abcf69018d38 / 6ce3d78ad9d1 |
| داشبورد امروز/ماه · فعالیت‌های کاربران؛ ثبت زمان پرونده‌ها | 0/1251؛ 0/29 | 0/1251؛ 0/29 | 60af26c495ba / df88297a4fa4 |
| A2 | 828 / 303 / 49 / 46 / 14 | 828 / 303 / 49 / 46 / 14 | e5dc67c0cdb1 |
| R01 | 16 | 16 | 4800ddebe846 |
| A8 | 29 | 29 | b8d08c544482 |
| R04 | 517 / 165 / 146 / 135 / 116 | 517 / 165 / 146 / 135 / 116 | 850d80f89077 |
| R05 | 35 | 35 | 5e3d5e963b98 |
| سرنخ ماه | 4 | 4 | 4082416a3800 |
| رتبهٔ ماه، صورت دوم | 828 / 303 / 49 / 46 / 14 | 828 / 303 / 49 / 46 / 14 | 6935445df2cf |
| جمع دقیقه‌ها | 2786 | 2786 | ff6d0b36dd3e · bf6c5b475789 |
| رتبهٔ مدت ثبت | 1125 / 800 / 615 / 112 / 90 | 1125 / 800 / 615 / 112 / 90 | 0946eada80de · 05aeaf1e6e03 |
آخرین رکوردها ۸ از ۸ و کلیک‌های روز و ماه ۴ از ۴ برابر Reader بودند. [رکوردها](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-RECENT.json) · [Edge](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-BROWSER.json) · [Reader](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DELIVERY-FIX-PERIOD.json)

۱. در «گفتگو» بپرس «تیکت‌های باز چندتاست؟»، روی ارسال بزن و ۱۶ و نبود دکمهٔ منبع را ببین.
۲. بپرس «این ماه چه کسی بیشترین فعالیت را داشته؟»، جدول ۸۲۸ / ۳۰۳ / ۴۹ / ۴۶ / ۱۴ و برچسب کاربر سیستمی را ببین.
۳. بپرس «پنج مشتری برتر از نظر تیکت»، جدول ۵۱۷ / ۱۶۵ / ۱۴۶ / ۱۳۵ / ۱۱۶ را با نمودار زیرش تطبیق بده.
۴. بپرس «فرصت‌های باز چندتاست؟»، روی جدول برو و ۳۵ را ببین.
۵. بپرس «این ماه چند سرنخ ثبت شده؟»، روی ارسال بزن و ۴ را ببین.
۶. بپرس «این ماه چند ثبت زمان روی پرونده‌ها داشتیم؟»، جدول و شمارندهٔ «این ماه» همان کارت را با ۲۹ تطبیق بده.
۷. بپرس «این ماه جمعاً چقدر روی پرونده‌ها کار شده؟»، زیر SQL توضیح ۴۶ ساعت و ۲۶ دقیقه را برای ۲٬۷۸۶ دقیقه ببین.
۸. بپرس «این ماه کی بیشترین فعالیت را داشته؟»، سپس در «داشبورد» روی عدد «این ماه» کارت فعالیت‌ها کلیک کن. پنج نفر نخست همان ۸۲۸ / ۳۰۳ / ۴۹ / ۴۶ / ۱۴ باشند.
