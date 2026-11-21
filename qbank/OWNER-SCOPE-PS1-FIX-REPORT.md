# owner-scope-ps1-fix-20261118

پل از فایل موقت UTF-8 اجرا و در finally حذف می‌شود؛ stdin همان ترمینال است. Console ورودی/خروجی UTF-8 شده و PYTHONIOENCODING پس از فرایند بازیابی می‌شود.
نرمال‌سازی ی/ي، ک/ك، أ/ا و فاصله‌های کناری در کامیت 42925e8 ثبت شد. ۲۰ تست owner_scope سالم‌اند؛ واژه‌های دیگر، --yes و اجرای غیرتعاملی رد می‌شوند.
PowerShell 5.1.20348.5499 به پرسش رسید و با «لغو» رد شد؛ ef9c877a6771c227ef097f87. اجرای مستقیم قبلی نیز با 3239e69d4ce414abe5b72603 رد شد.
PowerShell 7.6.9 به پرسش رسید و با «لغو» رد شد؛ da97bf66511e449f177d5f02. restore در 5.1 پیام «نسخهٔ پشتیبان دامنه موجود نیست» داد؛ 5c95a92f474483b865c9cd77.
متن کامل اختلاف نمایش‌داده‌شده
افزودن منبع dbo.ActivityPointer — افزودن ستون‌ها: ActivityId، ActivityTypeCode، ActualEnd، CreatedBy، CreatedByName، CreatedOn، OwnerId، OwnerIdName، RegardingObjectId، RegardingObjectIdName، RegardingObjectTypeCode، ScheduledEnd، ScheduledStart، StateCode، StatusCode، Subject
افزودن منبع dbo.new_CaseTimers — افزودن ستون‌ها: CreatedBy، CreatedByName، CreatedOn، OwnerId، OwnerIdName، new_CaseTimersId، new_Customer، new_CustomerIdType، new_CustomerName، new_RefToCase، new_RefToCaseName، new_RefToProject، new_RefToProjectName، new_RefToTask، new_RefToTaskName، new_RefToUser، new_RefToUserName، new_StartTimer، new_StopTimer، new_TimeMin، new_durationseconds، new_name، statecode، statuscode
افزودن منبع dbo.new_asterisklog — افزودن ستون‌ها: CreatedBy، CreatedByName، CreatedOn، OwnerId، OwnerIdName، new_CU_Account، new_CU_AccountName، new_CU_Contact، new_CU_ContactName، new_CU_Lead، new_CU_LeadName، new_CallDateTime، new_CallStatus، new_CallType، new_CalledId، new_CalledIdName، new_CallerId، new_CallerIdName، new_CallerQueue، new_CallerQueueName، new_Hangup، new_StatusInputKeyCustomerSla، new_TalkTime، new_TalkTimeMin، new_TransferQueue، new_TransferQueueName، new_WaitingTime، new_asterisklogId، new_direction، statecode، statuscode
پیام رد «تأیید تایپی دریافت نشد؛ دامنه ثبت نشد.» خروجی در OWNER-SCOPE-PS1-FIX-DIFF.txt است. پایهٔ مسیر SHA256 برابر C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004 است.

| فایل | قبل | بعد |
| --- | --- | --- |
| scope-baseline.json | a4494323b4ac4a7a85f7dd020c016bfd7de9c73b6f1ad7fa0a70c6669a6f415c | a4494323b4ac4a7a85f7dd020c016bfd7de9c73b6f1ad7fa0a70c6669a6f415c |
| owner.bin | e456bd1f66bd3d4489396540b0b694172e81040e4a943844dd23d2698f25986f | e456bd1f66bd3d4489396540b0b694172e81040e4a943844dd23d2698f25986f |
| semantic-catalog\semantic-catalog.json | 7fb75b08ad52daa513fe252e4f503e62e12dc654a76c3f8638eb697e12d844a6 | 7fb75b08ad52daa513fe252e4f503e62e12dc654a76c3f8638eb697e12d844a6 |
scope-approval.bin و scope-backups موجود نیستند؛ فایل موقت باقی‌مانده صفر است. سرور بدون ری‌استارت با PID 16844، build a06325e607448b85 و v14 روشن است.
دقیقاً دو خط زیر را امین در PowerShell تعاملی کپی کند.
```powershell
$manual = 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1'
& $manual -Action reapprove-scope
```
کلمهٔ ثبت برای امین «تأیید» است. برای انصراف «لغو» را وارد کند؛ آزمون ایجنت با «لغو» انجام شد.
برگشت کد با git revert --no-edit 42925e8؛ برگشت اسکریپت با Copy-Item -LiteralPath 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.pre-ps1-fix.ps1' -Destination $manual -Force است.
