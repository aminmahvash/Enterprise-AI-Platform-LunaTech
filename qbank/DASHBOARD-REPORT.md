# گزارش داشبورد ۲۰۲۶/۱۱/۲۰

۱. تطبیق زندهٔ داشبورد 6 از ۶ مرجع Reader بود.
۲. فرایند جدا با کلید نامعتبر و بدون فراخوانی مدل داشبورد را بارگذاری کرد و بسته شد.
۳. سه سؤال چت در اجرای نهایی 3 از ۳ تطبیق ثبت‌شده دارند. نمودار چت روشن است.
۴. اسکیمای فعال v19 و هش هر ۲۵ فایل ثابت ماند. new_CaseTimers همچنان غیرفعال است.
۵. پیشنهاد شنبه شاخهٔ داشبورد با وضعیت فلگ‌های ثبت‌شده است.

کلید آزمایشی GEMINI_API_KEY_OLD → GEMINI_API_KEY، چهار کاراکتر آخر xihw. انتخاب نهایی کلید مالک است. آزمون کلید قدیمی 3/۳ با Reader برابر بود.
مقدار کلید فقط در محیط فرایند ۱۸۰۰۴ تزریق شد. اسکریپت خارج از git است و فایل تنظیمات و وضعیت ۱۸۰۰۱ از این مأموریت تغییر نکرد. [ابزار ری‌استارت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/dashboard_launch.py)
شاخه feature/dashboard-20261120 از demo-freeze-20261119-v19b در 0aa3524. تگ نامزد demo-candidate-20261120-dashboard روی 175cd01.
کامیت‌ها به ترتیب گام ۰، الف، ب و پ f0c2de9، 922879f، e441288، 175cd01.
نهایی PID=3020، build=ec8bd8981b1e674c، v19، trace=5884fe3b0a27، فلگ‌ها {'DASHBOARD_TAB': True, 'RESULT_CHART': True, 'DEFAULT_TIME_CREATEDON': True, 'CLARIFY_BUTTONS': False}.

| مورد | عدد داشبورد یا چت | Reader | برابر؟ | trace | زمان کوئری |
|---|---|---|---|---|---|
| پایه، کلید فعلی · A1 | 0 | 0 | بله | e8957fd72733 | 9.62 s Reader |
| پایه، کلید فعلی · R05 | 35 | 35 | بله | 0ba668f9a9e3 | 0.62 s Reader |
| پایه، کلید فعلی · Lead | 4 | 4 | بله | e04e622007be | 0.77 s Reader |
| پایه، کلید مالک · A1 | 0 | 0 | بله | ccc169829bd2 | 9.69 s Reader |
| پایه، کلید مالک · R05 | 35 | 35 | بله | f534920754dd | 0.62 s Reader |
| پایه، کلید مالک · Lead | 4 | 4 | بله | 6f38184f7db8 | 0.64 s Reader |
| نهایی · A1 | 0 | 0 | بله | 56c038cb15b6 | 9.61 s Reader |
| نهایی · R05 | 35 | 35 | بله | 6e58b7e71e03 | 0.64 s Reader |
| نهایی · Lead | 4 | 4 | بله | 5b03791ebf8e | 0.64 s Reader |
| نهایی · R14 | 35 | 35 | بله | 543cfb00c405 | 0.73 s Reader |
| داشبورد · فعالیت‌های کاربران today | 0 | 0 | بله | 20e20ae09a0f | 665.3 ms داشبورد |
| داشبورد · فعالیت‌های کاربران month | 1251 | 1251 | بله | 20e20ae09a0f | 665.3 ms داشبورد |
| داشبورد · سرنخ‌ها month | 4 | 4 | بله | bede9eb8a743 | 767.4 ms داشبورد |
| داشبورد · تیکت‌ها today | 0 | 0 | بله | bc9a7336a47c | 775.2 ms داشبورد |
| داشبورد · تیکت‌ها month | 73 | 73 | بله | bc9a7336a47c | 775.2 ms داشبورد |
| داشبورد · A2 داشبورد | 828/303/49/46/14 | 828/303/49/46/14 | بله | 20e20ae09a0f | 924.0 ms داشبورد |
| نمودار چت · A2 | 828/303/49/46/14 (نمودار 828/303/49/46/14) | 828/303/49/46/14 | بله | 19fec80fa704 | 20.67 s Reader |
| نمودار چت · R04 | 517/165/146/135/116 (نمودار 517/165/146/135/116) | 517/165/146/135/116 | بله | 1ef96023c7c5 | 0.66 s Reader |

آزمون بدون کلید در فرایند ۱۸۰۰۶، v19 و 7 کارت انجام شد. شمار فراخوانی مدل و provider هر دو صفر بود. [عددها و traceهای فرایند جدا](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-NO-KEY.json)
شاهد تاریخی فرصت‌ها، trace 5a63a7efad13 و turns:1563، TOP 50 و ۳۵ ردیف است. مورد ۲۵ ردیفی یا TOP 25 در traceهای موجود پیدا نشد و علت مشاهدهٔ مرورگر قطعی نیست.
برای فهرست بریده‌شده، همان فیلتر و COUNT(کلید) دوباره اجرا می‌شود و «نمایش X مورد از Y» در عنوان و متن پاسخ می‌ماند. fixture بدون وابستگی به دادهٔ CRM، حالت ۲۵/۳۵ را پوشش داد.
۶۲ آزمون رگرسیون منتخب هم روی v19b و هم روی شاخهٔ جدید با هر دو فلگ خاموش موفق بود. ۸ تست تازهٔ Python و سه تست Node هم موفق بودند. تست قدیمی test_entity_display برای تبدیل تاریخ در v19b و شاخهٔ جدید جداگانه همان شکست را داشت.
فرانت با Vite و نمودار SVG داخلی build شد. [داشبورد Edge](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/dashboard-shots/dashboard-edge.png) · [نمودار چت Edge](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/dashboard-shots/chat-chart-edge.png)
پنج مقدار نمودار R04 در مرورگر با جدول برابر بود. trace=024bb6e63151. به‌روزرسانی پیاپی HTTP 200/429 با Retry-After=29 و trace=24862f52fea2 ثبت کرد.
مرزها با تابع موجود تهران محاسبه شد. هر کوئری سقف بومی ۱۰ ثانیه دارد. در صورت سقف، روند یا رتبه‌بندی به ۱۴ روز محدود می‌شود. آمار مرجع در همان as_of کش خوانده شد.
چک‌لیست صبح در مرورگر
۱. نشست مالک را باز کنید. در تب «داشبورد» هفت کارت و عبارت «بر اساس زمان ثبت در CRM» را ببینید.
۲. فعالیت امروز و ماه را با ۰ و ۱٬۲۵۱ مقایسه کنید. پنج مقدار رتبه‌بندی ۸۲۸، ۳۰۳، ۴۹، ۴۶ و ۱۴ بود.
۳. سرنخ ماه ۴ و تیکت امروز و ماه ۰ و ۷۳ بود. اعداد آزمون صبح را با مرجع تازهٔ تهران تطبیق دهید.
۴. «به‌روزرسانی» را بزنید و زمان تهران و فاصلهٔ ۳۰ ثانیه را ببینید.
۵. در چت A1، فرصت‌های باز و سرنخ ماه را دوباره بپرسید. مرجع این اجرا به‌ترتیب ۰، ۳۵ و ۴ بود. زیر جدول R04 پنج میله با عددهای جدول ببینید.
برای خاموش کردن هر دو فلگ و نگه داشتن کلید مالک، این دستورها را در worktree اجرا کنید.
```powershell
$py = 'C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe'
$launcher = 'C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/dashboard_launch.py'
& $py -B $launcher stop old false false
& $py -B $launcher start old false false
```
برای برگشت به مبنا، git switch --detach demo-freeze-20261119-v19b و سپس & "C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/OWNER-SCOPE-REAPPROVE.ps1" -Action restart را اجرا کنید. این ری‌استارت کلید قبلی را برمی‌گرداند.
برای برگشت به کلید قبلی و نگه‌داشتن شاخه، در دو فرمان بالا old را با current عوض کنید. برای نگه‌داشتن هر دو قابلیت، به‌جای false false از true true استفاده کنید.
محدودیت بررسی فقط تاریخچهٔ مورد ۲۵ ردیفی بود. در آزمون زنده هر هفت کارت کار کردند و بازهٔ نمودارها به ۱۴ روز کاهش نیافت.
اسناد آزمون [کلید مالک](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-OLD-KEY.json) · [چت نهایی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-FINAL-SELECTED.json) · [داشبورد اصلی](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-LIVE-FINAL.json) · [نمودار](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-CHARTS-FINAL.json).
SHA256 [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-HASHES-BEFORE.json) و [بعد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-HASHES-AFTER.json) برابرند. [جستجوی موارد ثابت در کد افزوده](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/DASHBOARD-GREP.json) صفر مورد داشت. شاخه‌های دیگر بدون تغییر ماندند. merge و push اجرا نشد.
