# گزارش entity-guard-18004-20261111
18004 روشن است. PID `7516`، build `8e93e95db8006110`، `TEXT2SQL_ENABLED=true` و `UNIFIED_CHAT_ENABLED=true`. سه مدل EXTRA پس از ریستارت در capabilities حاضر بودند.
کامیت‌ها به ترتیب اجرا `f972df3` یابندهٔ مشترک، `bddfdd5` اثبات فیلتر در WHERE و پارامتر Reader، `780307b` قالب پارامتری سریع، `9685f4b` نمایش مشترک. تست آفلاین ۴۰ مورد Python و ۲ مورد UI موفق بود.
شیخی `a21fc17e-2692-4733-8819-278b1cdf88dd` با DeepSeek، ۲۰۰ تیکت بدون WHERE؛ `154eee7a-bcc8-41ec-be4c-dd383e8f4c20` با Gemini، فقط جست‌وجوی Account و `company_missing`.
ملک، شناسهٔ محتمل `8d2d4c5c-e739-48ff-b6e3-b904cb8fd51f` با ۲۰۰ ردیف بدون WHERE و ستون‌های شناسه و مالک. انطباق براساس زمان و ستون‌هاست؛ متن سؤال در آن trace ثبت نشده است.
ساتین `7cf7683f-ff64-4154-b1db-62d290da970a` و `27f2aabe-11bc-41f4-b88e-0fdae2fae222`، هر دو ۴۵٫۸۷۷ ثانیه در مرحلهٔ مدل و بدون SQL. trace علت خطای بالادست را ثبت نکرد. قالب سریع نخست ۳٫۲ تا ۳٫۳ ثانیه بود. ادغام جست‌وجوها نتیجهٔ زیر را داد.
مدل انتخابی در جدول G=`gemini-3.5-flash-lite`، D=`deepseek-ai/DeepSeek-V4-Flash-0731`. فراخوانی واقعی مدل فقط در ردیف «تعداد تیکت‌های باز» ثبت شد. ردیف‌های «چت» از `/api/chat` و بقیه از `/api/text2sql` هستند.

| سؤال | مدل انتخابی | ثانیه | خلاصهٔ پاسخ API | SQL | request id |
|---|---|---:|---|---|---|
| تیکت‌های شیخی | G | 0.982 | 3 گزینه؛ بدون کوئری تیکت | جست‌وجو | `ac05f519-a5c5-4878-a160-401680c74379` |
| تیکت‌های خراسانی | G | 0.872 | 3 گزینه؛ بدون کوئری تیکت | جست‌وجو | `8f564feb-cd45-47a2-9bbc-d5df73d8da73` |
| تیکت‌های ملک | G | 0.874 | 5 گزینه؛ بدون کوئری تیکت | جست‌وجو | `2936db1e-2d3d-48d1-af18-620fe942bbca` |
| انتخاب گزینهٔ اول | G | 1.403 | تیکت‌های مشتری ملک مقوا (نمایش 50 از 101) | فهرست + شمارش فیلترشده | `b5836143-424c-4c63-91d0-367a7b5c5f8a` |
| تیکت‌های ساتین | G | 1.989 | تیکت‌های مشتری ساتین (نمایش 2 از 2) | جست‌وجو، فهرست + شمارش فیلترشده | `b9e55a69-b97b-4c7e-a53d-ad8501e15bfb` |
| آردینه چی؟ | G | 0.832 | 2 گزینه؛ بدون کوئری تیکت | جست‌وجو | `e364c68f-f51a-4cf1-9d57-799fd70fa164` |
| تعداد تیکت‌های باز | G | 4.378 | پرس‌وجو 1 ردیف برگرداند. مقادیر محاسبه‌شده در جدول آمده‌اند. | شمارش باز | `b61305b5-f7fb-4348-bd36-03fe18498eea` |
| تیکت‌های شیخی | D | 0.826 | 3 گزینه؛ بدون کوئری تیکت | جست‌وجو | `7b2e7ddf-e73d-4465-a2a6-7285b914e1ab` |
| تیکت‌های ملک | D | 0.857 | 5 گزینه؛ بدون کوئری تیکت | جست‌وجو | `4e5fba2c-b606-4d8a-b96f-551dea8fbb02` |
| تیکت‌های ساتین | D | 2.063 | تیکت‌های مشتری ساتین (نمایش 2 از 2) | جست‌وجو، فهرست + شمارش فیلترشده | `68d98951-08c3-4f8c-8251-968a1c40ae9d` |
| آردینه چی؟ | D | 0.826 | 2 گزینه؛ بدون کوئری تیکت | جست‌وجو | `19cb47e6-0c01-4692-babf-015d29df1081` |
| تیکت‌های ملک (چت) | G | 0.871 | 5 گزینه؛ بدون کوئری تیکت | جست‌وجو | `746c605e0ea5` |
| گزینه ۱ (چت) | G | 1.441 | تیکت‌های مشتری ملک مقوا (نمایش 50 از 101) | فهرست + شمارش فیلترشده | `61cd3916f318` |
| تیکت‌های ساتین (چت) | G | 2.087 | تیکت‌های مشتری ساتین (نمایش 2 از 2) | جست‌وجو، فهرست + شمارش فیلترشده | `3e2dd8eb1244` |

SQL جست‌وجو (`@NamePattern` برای هر سه شاخه bind شد) — `SELECT N'account' AS [Source], [CandidateId], [CandidateName] FROM (SELECT DISTINCT TOP 51 [AccountId] AS [CandidateId], [Name] AS [CandidateName] FROM [dbo].[Account] WHERE [AccountId] IS NOT NULL AND [Name] LIKE @NamePattern ORDER BY [CandidateName], [CandidateId]) AS [matches] UNION ALL SELECT N'contact' AS [Source], [CandidateId], [CandidateName] FROM (SELECT DISTINCT TOP 51 [ContactId] AS [CandidateId], [FullName] AS [CandidateName] FROM [dbo].[Contact] WHERE [ContactId] IS NOT NULL AND [FullName] LIKE @NamePattern ORDER BY [CandidateName], [CandidateId]) AS [matches] UNION ALL SELECT N'incident' AS [Source], [CandidateId], [CandidateName] FROM (SELECT DISTINCT TOP 51 [OwnerId] AS [CandidateId], [OwnerIdName] AS [CandidateName] FROM [dbo].[Incident] WHERE [OwnerId] IS NOT NULL AND [OwnerIdName] LIKE @NamePattern ORDER BY [CandidateName], [CandidateId]) AS [matches]`
SQL فهرست — `SELECT COUNT_BIG(*) AS [TotalCount] FROM [dbo].[Incident] WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @CustomerType` (شمارش فیلترشده) و `SELECT TOP 50 [IncidentId], [TicketNumber], [CreatedOn], [OwnerIdName], [StateCode] FROM [dbo].[Incident] WHERE [CustomerId] = @CompanyId AND [CustomerIdType] = @CustomerType ORDER BY [CreatedOn] DESC, [IncidentId] DESC` (ردیف‌ها).
SQL شمارش باز — `SELECT COUNT_BIG(*) AS count FROM [dbo].Incident WHERE [StateCode] = @OpenState`؛ پاسخ API جدول یک‌ردیفی برگرداند.
در نتایج آزمایش‌شدهٔ نام‌دار فقط فهرست فیلترشده یا گزینه برگشت. گارد بیرون از مسیرهای نام‌دار قابل‌شناسایی، درخواست‌هایی را که شناسهٔ موردنیازشان اثبات نمی‌شود با رد امن پاسخ می‌دهد. کلیک با payload رابط از API آزموده شد. بررسی SSMS با مالک است.
فرصت‌های باز `d951e18c-214a-4ef5-8b75-11d211adc3c2` همچنان `reference_scope_unavailable` و بدون SQL. در build `b9b64ce5d35ef638`، trace `2403eb4fa506` شمارش `OpportunityId` بدون شرط وضعیت داشت و `20b22105466b` برای سؤال متفاوت «فرصت‌های برنده» `StatusCode` داشت. برای عین سؤال «فرصت‌های باز» در آن build SQL قابل‌انتساب پیدا نشد.
مالک پس از تأیید رسمی `Opportunity.StateCode` در baseline و کاتالوگ فعال و احراز دسترسی Reader، می‌تواند فرمان‌های زیر را در PowerShell اجرا کند. review فایل فراداده می‌سازد و enroll تأیید تعاملی دارد. ثبت فعال فعلی می‌تواند enroll را متوقف کند. `backend/run_owner_pilot.py:87–130` و `backend/app/sql_agent/owner_enrollment.py:94–123,225`.
```powershell
$env:LUNATECH_OWNER_STATE_DIR=(Get-Content -LiteralPath 'C:\Lunatech\review_out\dynamics-sales-b-20261104\isolated-state.json' -Raw | ConvertFrom-Json).path
$py='C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
$run='C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\run_owner_pilot.py'
$review='C:\Lunatech\review_out\dynamics-sales-b-20261104\owner-scope-review.json'
& $py -B $run --port 18004 --review-enrollment $review
& $py -B $run --port 18004 --no-browser --enroll-review $review
```
برگشت — `git revert 9685f4b 780307b bddfdd5 f972df3` و ریستارت 18004 با محیط فعلی.
