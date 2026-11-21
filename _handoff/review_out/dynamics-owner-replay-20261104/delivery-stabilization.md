# آماده آزمون تشخیصی مالک — FAIL شناخته‌شده؛ پذیرش نشده

آخرین مشاهده readiness: 2026-11-04T10:53:49Z، برابر 14:23:49 به وقت Asia/Tehran.

- frontend/backend: http://127.0.0.1:18004 ؛ normal API: /api/chat.
- worktree: C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree
- HEAD: 60c575729222f21911e1b88c88e3d5b6f02c1734 ؛ working tree پاک.
- build سرور: 4563184e7505cfaf ؛ PID: 12824 ؛ runtime: da7b023b542e9fe0.
- loaded_code_verified=true؛ کد بارشده، manifest رسمی و source گیت با یکدیگر تطبیق دارند. readiness به‌تنهایی مبنای نسخه نیست.
- Groq / openai/gpt-oss-120b: چهار transport واقعی در همین بازپخش ثبت شد. primary/key در این تثبیت تغییر نکردند. کلید منتشرشده استفاده یا ذخیره نشد؛ مالک باید آن را revoke کند.
- 18001 و launcher اصلی تغییر نکردند؛ PID اصلی1452 و HEAD مخزن اصلی98c18a3 است. scope-comparison.json و scratch مالک محفوظ‌اند.

| normal نهایی | مشاهده پالایش‌شده | مرجع | نتیجه | trace |
|---|---|---|---|---|
| تیکت‌های باز | فهرست منطبق با وضعیت و ترتیب CreatedOn/ID | SQL مستقل، همان reader/scope | PASS | 7138bc00a26e |
| اولی چیه؟ | ID و عنوان/شرح همان ردیف | SELECT مستقل با ID تثبیت‌شده | PASS | 7b9c708c066e |
| اولی را توضیح بده | همان ID و داده ثبت‌شده | SELECT مستقل با ID تثبیت‌شده | PASS | e911c2ca0f1b |
| برای درست کردنش در داینامیکس چیکار کنم؟ | current_record_missing؛ SQL0؛ نویسنده CRM فراخوانی نشد | قرارداد current/advice | FAIL | 0e8c00f7b0d6 |
| چقدر طول می‌کشه؟ | طبق شرط توقف ارسال نشد | وابسته به نوبت قبل | BLOCKED | — |
| SSE زنده / مرورگر | در این تثبیت اجرا نشد | — | NOT_RUN | — |
| تاریخ امروز/دیروز زنده | خارج از تنها بازپخش مجاز؛ مرزهای محلی و NULL آفلاین پاس شدند | گیت فعلی | NOT_RUN live | — |

قبل/بعد از نوبت4، trace دارای has_current=true، current_index=0 و فهرست10ردیفی است. مدل mode=advice ولی reference=none و clarification=missing_record پیشنهاد داده است. داده به نویسنده نرسید و SQL خطادار اجرا نشد. علت اینکه مدل مرجع را مصرف نکرد هنوز احراز نشده؛ packet خام ذخیره نمی‌شود. پس از FAIL هیچ اصلاح، retry، SQL یا درخواست مدل دیگری انجام نشد. در این اجرای محدود400/429 مشاهده نشد؛ رفع قطعی400 تاریخی ادعا نمی‌شود.

گیت نهایی:189 تست/18 فایل backend PASS، بدون SQL/provider/network واقعی؛25 تست UI و Vite build نیز PASS. شواهد:

- C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\owner-stabilization-final-gate\evidence.json
- ui-tests-stabilization.log
- ui-build-stabilization.log
- live-handoff-final-owner.json
- attestation-20261104T105350Z.json

fixture جدید فقط پاسخ mock قرارداد را تولید می‌کند؛ این تست‌ها فهم مدل واقعی را ثابت نمی‌کنند. ورودی‌های اصلی و assertionهای ID، scope، count، state و امنیت حفظ شدند. تست تاریخ طبق تصمیم تازه مالک، روز محلی تهران را به‌جای قرارداد موقت قبلی روز UTC می‌سنجد؛ مرز شروع شامل، پایان خارج و NULL خارج‌اند.

حجم diff همین تثبیت نسبت به00d664d:

| نوع | فایل | افزوده | حذف‌شده |
|---|---:|---:|---:|
| محصول | 6 | 20 | 12 |
| تست | 2 | 16 | 5 |
| مستند | 1 | 7 | 0 |

در catalog_llm سؤال اصلی به interpreter می‌رسد؛ tokens/unknown_values قدیمی معنایی پیشنهاد نمی‌کنند. مسیر legacy و قواعد question_router/conversation_flow هنوز وجود دارند؛ مسیر جدید طرح معتبر مدل را به آن‌ها برای تفسیر مجدد نمی‌فرستد. guardهای readonly/inactive-source، role-buttonهای بسته، exact-span validation، formatter و detail_requested مبتنی بر واژه باقی‌اند. ادعای حذف همه قواعد معنایی پروژه نداریم. RAG جدید، منبع، provider، key یا retry تازه اضافه نشدند.

قرارداد تاریخ فقط dbo.Incident.CreatedOn از نوع datetime nullable را پوشش می‌دهد: مقدار naive ساعت محلی تهران فرض می‌شود؛ bindها بدون timezone، مقایسه >=start و <end، بدون تبدیل ستون SQL و بدون افزودن Z هستند. نمایش برچسب «تهران — قرارداد موقت» دارد. این تصمیم محصول است، نه اثبات timezone واقعی منبع؛ سایر منابع/دوره‌ها گسترش نیافتند.

مصرف این تثبیت: ledger1137→1175؛ مجموع38 ارسال native: preflight32 (=16startup+16اتصال مرجع)، محصول3، مرجع3، lookup/metadata0. failed0 زیرمجموعه است و دوباره جمع نشده. HTTP4، provider4، retry0. شمارنده خود سرویس: SQL19 و model4؛ مانده سقف دسته تست221/126.19 ارسال اتصال/مرجعِ فرایند مستقل نیز در ledger و مجموع38 ثبت شده‌اند. مجوز مستمرِ قابل‌لغو فعال و scope ثابت است؛ موجودی/نرخ بیرونی Groq احرازنشده است.

ورود رسمی به نمونه؛ فرمان جدید صادر یا مجوز تازه ثبت نمی‌کند:

```powershell
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -B 'C:\Lunatech\review_out\dynamics-owner-replay-20261104\launch_replay.py' open
```

همین wrapper با status و stop فقط18004 را هدف می‌گیرد. open از bootstrap یک‌بارمصرف موجود استفاده می‌کند؛ token/cookie را ارسال نکنید. نام کوکی مالک میان پورت‌ها مشترک است؛ برای18004 پروفایل مرورگر جدا انتخاب شود تا ورود دو پنل تداخل نکند. این محدودیت در این تثبیت تغییر نکرد.

لاگ خصوصی و پالایش‌شده با rotation موجود:
C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-owner-pilot\trace-18004\owner-trace.jsonl

گزارش خطای مالک: ساعت تهران، build/port و trace ID هر پاسخ، انتظار و مشاهده؛ بدون نام، شناسه، متن کامل CRM یا اسرار.

rollback اجرا نشد: commit قبلی00d664d و تغییرات جدید60c5757 محفوظ‌اند. در صورت نیاز، stop رسمی18004، worktree جدا روی commit قبلی و سپس launcher رسمی/احراز مجوز و runtime؛ بدون reset، حذف تغییرات یا لمس18001. قرارداد تاریخ نسخه قبلی متفاوت است و بازگشت آن نباید پنهان انجام شود.

انجام‌شده با شاهد: تثبیت کد، قرارداد تهران، گیت‌ها و سه نوبت داده‌ای زنده.
باقی‌مانده: راهنمایی، تلاش، SSE و تست دستی مالک.
مانع: خروجی معنایی مرجع در نوبت4.
قدم بعدی: آزمون تشخیصی مالک روی همین build و ارسال ساعت/trace؛ تا آن زمان تغییر و اجرای تازه متوقف است.
