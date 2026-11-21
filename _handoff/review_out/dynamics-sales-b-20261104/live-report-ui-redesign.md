## انجام‌شده با شاهد
- worktree مستقل از `636c6b4` با تأیید مالک ساخته شد. تغییرات روی `codex/ui-polish-20261109` در `C:\Lunatech\review_out\dynamics-ui-polish-20261109` آمادهٔ بررسی‌اند.
- چیدمان RTL، نوار کناری، ورودی ثابت، نمونه‌ها، وضعیت اتصال و مدل، CSV با BOM و شمارش هر جدول از ردیف‌های خودش پیاده شد. `npm run build -- --outDir dist-owner-pilot` موفق و `node --test --test-reporter=dot frontend/tests/*.test.cjs` شامل ۲۹ آزمون موفق بود.
- `GET /api/ui_info` احرازشده، فهرست snapshot مجاز و جمع مصرف قابل‌انتساب را می‌خواند. تست روت ۳/۳ موفق بود و ۴۰۱ بدون نشست، رد درخواست نوشتن، نبود اتصال SQL و برابری محتوای لاگ پیش و پس از خواندن را پوشش داد.
- فرمان بک‌اند از worktree: `python -I -B ..\dynamics-sales-b-20261104\ui-redesign-offline.py`. مجموعه شامل ۲۴ فایل رگرسیون، چهار فایل Fix-H و تست روت بود. جمع نهایی با اجرای جداگانهٔ مجدد تست روت، collected=293، passed=275، failed=18، skipped=0. [فرمان‌های دقیق و شمار هر فایل](./ui-redesign-offline/results.json) و [اجرای مجدد روت](./ui-redesign-offline/retry.json).
- `test_fix_h_golden.py` با همان bootstrap آفلاین collected=12، passed=12، failed=0، skipped=0. هر ۹ فایل رگرسیون ناموفق در آرشیو commit پایه همان تعداد failure/error را داشتند. [مقایسهٔ پایه](./ui-redesign-baseline/retry.json).
- تست زمان، تبدیل `06:01Z → 09:31` و دو مرز نیمه‌شب و ماه شمسی را پوشش داد. UTC بودن مقدار بدون offset در یادداشت واقعی احراز نشد و تبدیل به برچسب زمانی معتبر یا offset صریح محدود است.
- فایل‌های بک‌اند: `backend/app/api/ui_info.py`، `backend/app/sql_agent/owner_session.py` (یک خط ثبت)، `backend/test_ui_info.py`.
- فایل‌های فرانت: `frontend/src/{App.jsx,main.jsx}`، `frontend/src/components/{AppSidebar,ChatPage,ChatPanel,Icon,LocalOwnerGate,OwnerModelPanel}.jsx`، `frontend/src/hooks/useChat.js`، `frontend/src/services/api.js`، `frontend/src/styles/demo.css`، `frontend/src/utils/demoDisplay.js`، `frontend/tests/demo-display.test.cjs`، `frontend/public/config/sample_questions.json` و `frontend/public/static/{Vazirmatn.woff2,Vazirmatn-OFL.txt}`. [منبع فونت و مجوز](https://github.com/rastikerdar/vazirmatn/tree/v33.003).
## باقی‌مانده
- commit، پیش‌نمایش `18005`، هفت اسکرین‌شات، بررسی Network و تأیید بصری کنتراست و واکنش‌گرایی باقی ماندند. تغییرات در worktree هستند و `git diff --check` دو خط خالی انتهای فایل گزارش داد.
- «امروز» فقط رخدادها و توکن‌های قابل انتساب را نشان می‌دهد. برای دادهٔ فاقد پوشش، رابط مقدار ناموجود نشان می‌دهد. پایگاه دانش در نشست مالک غیرفعال است.
## مانع
- دو تلاش ضبط fixture در بررسی پاسخ موفق تک‌رکورد شکست خوردند. آخرین پاسخ `generation_failed / model_json_invalid` بود. [لاگ تلاش دوم](./ui-redesign-offline/capture.log).
## قدم بعدی
- ضبط تک‌رکورد را از یک fixture موفق ازسر بگیرید، مرورگر و Network را روی ۱۸۰۰۵ بررسی کنید و بعد commit را ثبت کنید. ادغام پس از تأیید مالک با commit نهایی Fix-I انجام می‌شود.
- قرارداد پیشنهادی RAG برای آینده: `POST /api/rag/build` برای ساخت کامل و `POST /api/rag/update` برای جدید/امبدنشده، هر دو با `202 {job_id, state}`. `GET /api/rag/status` با `200 {enabled, job_id, state, embedded, remaining, progress_percent, last_run_at}`. هر سه مسیر احرازشده و فعال‌سازی دکمه‌ها مشروط به وجود endpoint و flag روشن باشد.

## ادامهٔ ui-redesign — ۲۰۲۶-۱۱-۰۹
### انجام‌شده با شاهد
- چهار پاسخ کاملاً ساختگی با برچسب TEST و بدون دادهٔ CRM ساخته شد. تست `ChatResponse.model_validate(strict=True)` شکل هر چهار پاسخ را تأیید کرد. ساخت فرانت و ۲۹ تست Node موفق بود. تست‌های هدفمند بک‌اند ۱۶/۱۶، شامل fixture، روت و Fix-H Golden، موفق شدند. [فرمان‌های آزمون](./ui-redesign-offline/retry.json).
- پیش‌نمایش [TEST](http://127.0.0.1:18005/) از همین worktree، PID `11776`، build `7eb182ff0505157d`. فرمان پس از build: `node frontend/scripts/demo-preview.mjs`. [شاهد اجرا](./ui-redesign-preview.log).
- هفت تصویر: [فهرست](./ui-redesign-shots/01-list.jpg)، [تک‌رکورد](./ui-redesign-shots/02-record.jpg)، [روشن‌سازی](./ui-redesign-shots/03-clarification.jpg)، [خطا](./ui-redesign-shots/04-error.jpg)، [نوار کناری](./ui-redesign-shots/05-sidebar.jpg)، [نمودار](./ui-redesign-shots/06-flow.jpg)، [مصرف](./ui-redesign-shots/07-usage.jpg).
- ثابت `CRM_NAIVE_DATETIME_OFFSET = 'Z'` مبنای پیش‌فرض UTC برای ستون‌های تاریخ CRM است. شاهد اعلام‌شدهٔ یادداشت `06:01 → 09:31` در fixture بازنمایی و در مرورگر مشاهده شد. تست مرز نیمه‌شب و ماه هم موفق بود.
- از ۱۸ روش ناموفق، هر ۱۸ روی `636c6b4` و ۱۱ روی `d97169d` شکست خوردند. نام کامل، علت مشاهده‌شده و فرمان دقیق هر اجرا در [جدول مقایسه](./ui-redesign-failures.md) ثبت شد.
- commit `7aa394c460e7ccb8a977b05df4d25f5bf2ff21ca` روی `codex/ui-polish-20261109`. خروجی status فقط نام شاخه را نشان داد. [خروجی git status و git show --stat](./ui-redesign-git.txt).
### باقی‌مانده
- تأیید نهایی با SSMS مالک.
### مانع
- تب Network در Edge با خطای دسترسی ورودی ویندوز قابل مشاهده نبود. هر ۱۱ نشانی ثبت‌شده در فهرست منابع مرورگر loopback بود و CSP پیش‌نمایش اتصال را به همین مبدأ محدود می‌کند. [شاهد مرورگر](./ui-redesign-shots/browser-assets.json).
- `model_json_invalid` قبلی برای «چه جوابی بهش بدم؟» با مدل ساختگی `fixture-model` در SSE آفلاین TestClient و پورت مجازی `18001` رخ داد. هیچ سرویسی روی آن پورت برای این اجرا bind نشد. request ID در لاگ باقی‌مانده ثبت نشده است. [لاگ قبلی](./ui-redesign-offline/capture.log).
### قدم بعدی
- مالک تب Network و زمان نمونه را با SSMS بررسی کند. ادغام با commit نهایی Fix-I پس از تأیید مالک انجام می‌شود.
