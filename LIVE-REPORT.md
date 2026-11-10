# گزارش مأموریت text2sql-live-20261110

## وضعیت

بررسی مانع از ۱۱:۳۸ به وقت تهران در ۲۰۲۶/۱۱/۱۰ آغاز شد و در کمتر از ۲۰ دقیقه به مرحلهٔ ثبت مالک رسید. نقطهٔ شروع `16d2444f70a16947791b851ced945aff93ea2faf` روی `codex/text2sql-20261110` بود.

**اجرای زنده پیش از ثبت مالک متوقف است.** بررسی HTTP فقط روی ۱۸۰۰۶ نشان داد `mock_mode=true`، `text2sql_enabled=true` و `real_database_connected=false`. سرویس مصنوعی موجود حفظ شد. هیچ preflight SQL، درخواست Gemini، پرسش زنده یا تلاشی برای ثبت مجوز ارسال نشد. شمارندهٔ مستقل ۱۸۰۰۶ همچنان **۰ SQL و ۰ Provider** است.

## گاردهای شناسایی‌شده

| ترتیب و وضعیت | چک و شاهد |
|---|---|
| ۱. مشاهده‌شده در اجرای جاری | لانچر ۱۸۰۰۶ فقط اجرای مصنوعی را صدا می‌زند. سازنده، `FixtureModel` و `FixtureReader` را می‌سازد و `install_live` در مسیر startup آن فراخوانی نمی‌شود. تغییر پرچم به‌تنهایی اتصال را عوض نمی‌کند. [launcher-18006.bat:23](launcher-18006.bat#L23) · [run_text2sql_18006.py:14–36](backend/run_text2sql_18006.py#L14) · [run_text2sql_18006.py:59–67](backend/run_text2sql_18006.py#L59) |
| ۲. بازتولیدشده بدون شبکه | `config_path()`، state فعلی `.runtime-18006/state` را چون داخل worktree است با `CONFIG_MUST_BE_OUTSIDE_GIT` رد کرد. مسیر مستقل پیشنهادی بیرون Git پذیرفته شد، اما `load_config()` در آن با `LOCAL_OWNER_SETUP_REQUIRED` متوقف شد. گارد پس از وجود فایل، DPAPI و SID همان مالک را هم کنترل می‌کند. [owner_runtime.py:142–147](backend/app/sql_agent/owner_runtime.py#L142) · [owner_runtime.py:199–205](backend/app/sql_agent/owner_runtime.py#L199) |
| ۳. مانع رسمی ثبت اولیه | هر دو مسیر review و continuous ابتدا ثبت قبلی را بارگذاری می‌کنند. review بعد از آن به پوشه با ACL خصوصی، baseline محدوده و کاتالوگ معنایی بازبینی‌شده نیاز دارد. `--enroll-review` فقط از ترمینال تعاملی و با تأیید مستقیم مالک اجرا می‌شود. `--configure-owner` هم ثبت اولیه برای پوشهٔ خالی ایجاد نمی‌کند. [run_owner_pilot.py:87–92](backend/run_owner_pilot.py#L87) · [run_owner_pilot.py:110–131](backend/run_owner_pilot.py#L110) · [owner_enrollment.py:95–100](backend/app/sql_agent/owner_enrollment.py#L95) · [owner_enrollment.py:123–141](backend/app/sql_agent/owner_enrollment.py#L123) · [owner_enrollment.py:158–177](backend/app/sql_agent/owner_enrollment.py#L158) · [owner_enrollment.py:316–327](backend/app/sql_agent/owner_enrollment.py#L316) |
| ۴. دامنهٔ ۱۸۰۰۴ قابل انتقال نیست | گارد `existing_profile()` برای `isolated_profile` صریحاً `isolated_port==18004` می‌خواهد. `build_runtime()` هم پورت ثبت‌شده را با پورت درخواست تطبیق می‌دهد و اختلاف را با `ISOLATED_OWNER_PORT_MISMATCH` رد می‌کند. گارد بودجهٔ پذیرش نیز پورت، ریشهٔ worktree و فایل دفتر را با ثبت مجاز تطبیق می‌دهد. وضعیت یا دفتر ۱۸۰۰۴ برای این بررسی باز نشد. [owner_runtime.py:161–175](backend/app/sql_agent/owner_runtime.py#L161) · [owner_runtime.py:258–272](backend/app/sql_agent/owner_runtime.py#L258) · [acceptance_budget.py:5–17](backend/app/sql_agent/acceptance_budget.py#L5) |
| ۵. کاتالوگ و grant زنده | بارگذاری آفلاین `lunatech-review.json` صفر منبع فعال داشت. `install_live()` کاتالوگ خالی را رد می‌کند. سرویس درخواست، `PersonalSqlGrant` معتبر با دیتابیس، نسخه و تمام ستون‌های همان projection را می‌خواهد. داده‌های مصنوعی به‌عنوان مجوز فعال نمی‌شوند. پس از احراز این‌ها، Reader همچنان هویت SQL و حقوق مؤثر را بررسی می‌کند. [lunatech-review.json:5](backend/app/text2sql/installations/lunatech-review.json#L5) · [live.py:19–29](backend/app/text2sql/live.py#L19) · [service.py:80–93](backend/app/text2sql/service.py#L80) · [sql/client.py:485–539](backend/app/sql/client.py#L485) · [sql/client.py:541–569](backend/app/sql/client.py#L541) |
| ۶. Gemini و مسیر رابط | آداپتور زندهٔ موجود فقط `LocalModel` را می‌سازد. مسیر عمومی Gemini از کلید محیط به فلگ و قرارداد egress نیاز دارد. مسیر پروفایل مالک، پروفایل consented و سنجاق‌شده و قرارداد payload مستقل دارد. کلید محیط به‌تنهایی جای آن مجوز را نمی‌گیرد. در بررسی بدون چاپ مقادیر، شناسهٔ مدل محیط با allowlist Gemini ابزار ثبت این commit تطبیق نداشت. middleware نشست مالک نیز در شکل فعلی `POST /api/text2sql` را در فهرست ندارد و پاسخ قابلیت UI را اعلان نمی‌کند. [live.py:28](backend/app/text2sql/live.py#L28) · [gemini.py:21–33](backend/app/providers/gemini.py#L21) · [gemini.py:54–94](backend/app/providers/gemini.py#L54) · [gemini_egress.py:132–144](backend/app/providers/gemini_egress.py#L132) · [owner_enrollment.py:163–176](backend/app/sql_agent/owner_enrollment.py#L163) · [owner_provider.py:158–194](backend/app/sql_agent/owner_provider.py#L158) · [owner_session.py:101–105](backend/app/sql_agent/owner_session.py#L101) · [owner_session.py:137](backend/app/sql_agent/owner_session.py#L137) · [owner_session.py:234–250](backend/app/sql_agent/owner_session.py#L234) |

## اعتبارنامه و ثبت رسمی

`launch_b.py` در خطوط ۴ و ۶–۱۱ مسیر ثابت فایل اصلی و الگوی `dotenv_values(CANON/'.env')` را مشخص می‌کند. ابتدا محیط فرایند را کپی و فقط مقادیر غیرتهی فایل را روی آن اعمال می‌کند. همین روش برای بررسی محلی و بدون شبکه استفاده شد. وجود `SQL_AGENT_READONLY_DSN`، `GEMINI_API_KEY` و `GEMINI_MODEL` در خود فایل اصلی و محیط ادغام‌شده تأیید شد. هیچ مقدار یا fingerprint اعتبارنامه چاپ یا ذخیره نشد. وجود مقدار، اعتبار Reader یا Gemini را اثبات نمی‌کند. در این مرحله شاهدی برای نیاز به کلید تازه وجود ندارد.

`launch_b.py` در خطوط ۱۵–۲۲ state، بودجه و پورت ۱۸۰۰۴ را انتخاب می‌کند. آن اسکریپت اجرا نشد. `existing_profile()` نشان می‌دهد کلید مورد استفادهٔ واقعیِ یک اجرای مالک می‌تواند از پروفایل سنجاق‌شده بیاید. از بررسی فایل محیط نمی‌توان نتیجه گرفت کلید آن همان پروفایل محافظت‌شدهٔ ۱۸۰۰۴ است. [launch_b.py:4–22](<C:/Lunatech/review_out/dynamics-sales-b-20261104/launch_b.py:4>) · [owner_runtime.py:161–195](backend/app/sql_agent/owner_runtime.py#L161)

فرمان رسمی تعاملی `run_owner_pilot.py --enroll-review` است. **فرمان زیر برای وضع فعلی قابل اجرا نیست** و اگر ثبت اولیه یا review همان state موجود نباشد، قبل از ورود به ابزار متوقف می‌شود. برای اجرای آن ابتدا مسیر رسمی تأمین ثبت اولیهٔ مستقلِ ۱۸۰۰۶، review تولیدشده برای همان state، پروفایل Gemini منطبق و دامنه/بودجهٔ مستقل لازم است. این فرمان به‌خودی‌خود مسیر SQL آزاد را وصل نمی‌کند. تأیید را فقط مالک باید در همان ترمینال وارد کند.

```powershell
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe' -B -c "from pathlib import Path; from dotenv import dotenv_values; import os,subprocess,sys; canon=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech'); work=Path(r'C:\Lunatech\review_out\dynamics-text2sql-20261110'); state=work.with_name(work.name+'-owner-18006'); review=state/'enrollment-review.json'; assert (state/'owner.bin').is_file() and review.is_file(), 'LOCAL_OWNER_SETUP_REQUIRED: 18006'; env=dict(os.environ); env.update({k:v for k,v in dotenv_values(canon/'.env').items() if v is not None}); env.pop('PYTHONPATH',None); assert 'LUNATECH_ACCEPTANCE_BUDGET' not in env, 'INHERITED_ACCEPTANCE_BUDGET'; env['LUNATECH_OWNER_STATE_DIR']=str(state); raise SystemExit(subprocess.call([sys.executable,'-B',str(work/'backend/run_owner_pilot.py'),'--port','18006','--enroll-review',str(review),'--no-browser'],cwd=work,env=env))"
```

فرمان review رسمی همان `--review-enrollment` در خط ۱۱۰ است و آن هم پیش از تولید review به ثبت قبلی نیاز دارد. ابزار تأییدشده‌ای که از پوشهٔ خالی برای ۱۸۰۰۶ ثبت اولیه بسازد در کد این commit و مسیر همراه `launch_b.py` پیدا نشد. مرحلهٔ ثبت در انتظار مسیر رسمی از مالک است. هیچ `.env` یا `owner.bin` کپی یا ویرایش نشد. [run_owner_pilot.py:110–131](backend/run_owner_pilot.py#L110) · [owner_enrollment.py:191–216](backend/app/sql_agent/owner_enrollment.py#L191)

## اجرای زنده و مقایسه

متن شش سؤال از `2492bdb:frontend/public/config/sample_questions.json` خوانده شد. اعداد و تعریف‌های ستون مرجع از تأیید SSMS مالک در همین مأموریت‌اند. معیار ۳۵ برای فرصت‌ها `Opportunity.StateCode=0` است و با تعریف fixture یا فیلتر تاریخی StatusCode جایگزین نمی‌شود. برای دو سؤال مبلغی، معیار مقایسه ریال است.

| سؤال | مرجع مالک | مقایسهٔ اجرای ۱۸۰۰۶ |
|---|---|---|
| تیکت‌های باز چند تاست؟ | ۹ با `Incident.StateCode=0` | اجرا نشد. قابل مقایسه نیست. |
| تیکت‌های باز را نشان بده | ۹ ردیف | اجرا نشد. قابل مقایسه نیست. |
| نیرو فراب چند تیکت زده؟ | ۵۱۷ | اجرا نشد. قابل مقایسه نیست. |
| چند فرصت باز داریم؟ | ۳۵ با `Opportunity.StateCode=0` | اجرا نشد. قابل مقایسه نیست. |
| بزرگ‌ترین فرصت باز کدومه؟ | حدود ۱۳٫۳۳ میلیارد ریال | اجرا نشد. قابل مقایسه نیست. |
| بیشترین مبلغ فاکتور | حدود ۷٫۹۷ میلیارد ریال | اجرا نشد. قابل مقایسه نیست. |
| شماره‌های شرکت نیروفراب را بده | — | اجرا نشد. |
| شماره‌های این شرکت | پیگیری همان نشست و همان شرکت | اجرا نشد. |
| مخاطب‌های نیرو فراب پاسارگاد کیاند | — | اجرا نشد. |
| فاکتورهای نیرو فراب پاسارگاد | — | اجرا نشد. |
| مشتری‌هایی که بیشترین تیکت را دارند | — | اجرا نشد. |

هیچ request id، SQL ارسالی، پارامتر SSMS، نتیجه یا زمان زنده وجود ندارد. هیچ سؤال به‌جای Gemini با fixture اجرا نشد.

## تحویل و اعتبار نشست

۱۸۰۰۶ به شکل مصنوعی در حال اجرا بود و مهلت هویت fixture در پاسخ HTTP حدود **۱۲:۲۲ تهران** بود. `open-18006.bat` فعلاً فقط URL را باز می‌کند و راه‌اندازی سرور یا تمدید نشست زنده را انجام نمی‌دهد. گارد ثبت تعاملی سقف چهار ساعت دارد. حالت continuous مسیر رسمی جداگانه با ثبت قبلی و امکان ابطال دارد. بازکردن مرورگر، مهلت grant Reader را تمدید نمی‌کند. راه‌اندازی زنده و آزمون شب به ثبت مستقل ۱۸۰۰۶ و اتصال آداپتور به همان نشست نیاز دارد. [open-18006.bat:2](open-18006.bat#L2) · [owner_enrollment.py:218–225](backend/app/sql_agent/owner_enrollment.py#L218) · [owner_runtime.py:232–242](backend/app/sql_agent/owner_runtime.py#L232) · [owner_runtime.py:348–350](backend/app/sql_agent/owner_runtime.py#L348) · [owner_local_control.py:71–76](backend/app/sql_agent/owner_local_control.py#L71)

تنها تغییر این دور همین گزارش است. هیچ دادهٔ CRM یا Annotation خوانده نشد و هیچ مجوز SQL یا فرایند ۱۸۰۰۱/۱۸۰۰۴ تغییر نکرد.
