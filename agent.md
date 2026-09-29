# قواعد دائمی پروژهٔ دستیار CRM لوناتک

## پروژه (همه‌چیز پیش از اتکا باید از روی مخزن احراز شود)
- دستیار فارسی روی Dynamics 365 CE On-Premises شرکت لوناتک. Backend: FastAPI. Frontend مسئولیت ما نیست؛
  فقط قرارداد API/SSE حفظ شود.
- LLM محلی روی سرور شرکت؛ داده حساس؛ هیچ سرویس ابری.
- دسترسی داده: SQL مستقیم فقط‌خواندنی. این مسیر امنیت Record/Field-level خود Dynamics را دور می‌زند
  و لایهٔ مجوز واقعی هنوز وجود ندارد. SELECT-only جایگزین مجوز نیست.
- جدول‌ها میلیون‌ها رکورد دارند؛ کوئری بدون محدودیت ممنوع؛ TOP به‌تنهایی مانع کوئری پرهزینه نیست.
- معماری کم-LLM: روتر دترمینیستیک (رجکس + fill_slots) و SQL پارامتری برای اکثر سؤال‌ها؛
  SQL Agent محدود برای long-tail با validator (allowlist کاتالوگ، JOIN فقط روی روابط، fail-closed).
  گزارش شده که نتیجهٔ SQL به LLM نمی‌رود و formatter بدون LLM است: ادعا است، احراز کن و حفظ کن.
- روش: Strangler/Bolt-on، نه بازنویسی. فایل‌های چندهزارخطی (chat_service، question_router،
  incident_sql) را refactor نکن.
- درس تاریخی: PASS خودگزارش‌شده بارها غلط بوده؛ هر ادعا شاهد قابل‌تکرار می‌خواهد.

## ممنوع
- اتصال به SQL/CRM واقعی، فراخوانی LLM واقعی (حتی محلی)، شبکه، نصب یا به‌روزرسانی dependency.
- خواندن یا چاپ .env، credential، connection string و token.
  اگر import کردن config خودکار .env را بارگذاری می‌کند، قبل از اجرای تست گزارش کن و راه
  اجرای بدون آن را پیدا کن (مثلاً متغیر محیطی مسیر env جایگزین)؛ مقدار هیچ تنظیمی را چاپ نکن.
- تغییر تنظیمات استقرار، schema یا دادهٔ CRM.
- ضعیف‌کردن validator، filter_coverage، permission check یا assertion برای سبز شدن.
- حذف تست، skip/xfail جدید، تغییر golden بدون مصوبهٔ مستند.
- تولید یا اجرای SQL آزاد از هر مسیر جدید؛ ارسال دادهٔ نتیجه به LLM.
- شرط رفتاری بر اساس نام شرکت در کد.

## Git
- مجاز: status، diff، log، branch، commit روی شاخهٔ کاری، و `git worktree add --detach`
  فقط در پوشهٔ موقت برای تست جهش (و `git worktree remove` برای پاک‌کردن همان).
- ممنوع: push، merge، rebase، amend، reset، stash، clean، force، checkout برای برگرداندن فایل‌ها،
  حذف فایل untracked.
- تغییرات commit‌نشدهٔ قبلی مالک را خودکار commit نکن؛ گزارش کن و در صورت وابستگی تأیید بگیر.
- stage صریح فایل/hunk؛ هرگز `git add .`؛ یک بستهٔ منسجم در هر commit با پیام «P3-X: ...».

## تست
- قبل از اجرای هر مجموعه: conftest، fixtureها، side effectهای import/startup و markerهای
  integration را بررسی کن. تستی که ممکن است به سرویس واقعی وصل شود اجرا نمی‌شود و
  با علت در NOT RUN ثبت می‌شود.
- stub فقط روی مرز I/O (provider، SqlClient، زمان)، نه روی منطق تحت آزمون.
- ordinal: ID و ترتیب را assert کن نه متن. مجوز و rejection: assert کن executor اصلاً
  فراخوانی نشده. فیلتر: پارامترها/پلن query را assert کن. همزمانی با event/barrier، نه sleep.
- تست جهش فقط در worktree موقت روی commit مشخص: نسخهٔ سالم سبز، جهش کوچک مرتبط با
  invariant قرمز به همان علت (شکست import/syntax قبول نیست). بعد از پایان، worktree حذف و
  `git status` workspace اصلی قبل و بعد یکسان باشد.

## شاهد
- هر PASS = دستور دقیق + working directory + exit code + شمارش passed/failed/skipped/xfailed
  + کامل یا زیرمجموعه بودن اجرا.
- هر «وجود دارد/ندارد» = فایل:خط. فایلی که فقط بخشی‌اش خوانده شده، مشخص شود.
- اجرای ناتمام یا timeout‌شده = NOT COMPLETED، نه PASS.
- برچسب‌ها: [مشاهده] [استنباط] [NOT RUN] [BLOCKED-decision] [BLOCKED-env] [BLOCKED-security].
- تحلیل کد، تأیید runtime نیست. ندیدن نشت در چند تست، اثبات نبود نشت نیست.
- خروجی دستور را هرگز بازسازی یا جعل نکن.
- عبارت‌های ممنوع: «بسته شد»، «آمادهٔ تولید»، «امنیت کامل»، «هیچ نشتی نیست»، «لغو SQL قطعی است».

## حافظهٔ کار
- وضعیت را مداوم در docs/PHASE3_STATUS.md ثبت کن: BASE_COMMIT، branch، HEAD آزموده، تغییرات
  commit‌نشده، بستهٔ جاری، انجام‌شده، بعدی، تصمیم‌های باز، و دستور دقیق ادامه برای جلسهٔ بعد.
- تصمیم‌های مالک در docs/DECISIONS.md ثبت شوند، نه فقط در چت.
- اگر context رو به پایان است: وضعیت را ثبت کن و توقف کن؛ مرحله‌ای را برای تمام‌کردن جلسه
  حذف یا موفق اعلام نکن.