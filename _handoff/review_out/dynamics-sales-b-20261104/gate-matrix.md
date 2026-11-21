# ماتریس تثبیت دستی — BLOCKED

Commit d55749b؛ اجرای زنده build415f3bd147bfcb5b؛ runtime نهایی bdbdbb85e38a34b9 پس از تنگ‌کردن policy فعالیت، فقط readiness دارد.
آفلاین242/242 backend، UI26/26 و build PASS؛ این‌ها عملکرد مدل زنده نیستند. normal:1PASS/2اجرا از25، 1FAIL و23NOT_RUN؛ SSE0/25 و مرورگرNOT_RUN؛ retry0/0.

| شماره | سؤال | آفلاین محدود | normal | HTTP SSE | مرورگر | trace |
|---|---|---|---|---|---|---|
| 1 | سلام ابتدای نشست | PASS | PASS | NOT_RUN | NOT_RUN | 890d900b792e |
| 2 | تیکت‌های باز | PASS | FAIL | NOT_RUN | NOT_RUN | 48d6a365d2fd |
| 3 | سلام وسط نشست و حفظ مرجع | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 4 | اولی چیه | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 5 | توضیح بده | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 6 | راهکار همان تیکت با آخرین یادداشت | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 7 | ادامه پس از خطای شبیه‌سازی‌شده | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 8 | تغییر صریح به آخرین سرنخ | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 9 | آیا به فرصت تبدیل شده | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 10 | اسناد مرتبط با رابطه معتبر | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 11 | تعداد تیکت تحت مالکیت شخص | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 12 | تعداد تیکت پاسخ‌داده‌شده؛ شاخص مستقل | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 13 | اطلاعات مشتری ساتین | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 14 | تکمیل pending با مشتری | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 15 | فهرست پیش‌فاکتورها | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 16 | جزئیات و اقلام پیش‌فاکتور | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 17 | سفارش مرتبط با پیش‌فاکتور | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 18 | فهرست سفارش‌ها | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 19 | جزئیات و اقلام سفارش | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 20 | فاکتور مرتبط با سفارش | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 21 | فهرست فاکتورها | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 22 | جزئیات و اقلام فاکتور | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 23 | تعداد فاکتورها در بازه تاریخ | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 24 | مبلغ به تفکیک ارز بدون fanout | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |
| 25 | تفکیک خطای SQL، ابهام و منع دسترسی | PASS | NOT_RUN | NOT_RUN | NOT_RUN | - |

سلام trace890d900b792e PASS/SQL0؛ Q2 trace48d6a365d2fd HTTP429 پیش از SQL، بدون retry.
A1/A2 آفلاین مستقل PASS، زنده NOT_RUN/BLOCKED. هفت علت و دو سؤال تحلیلی با تفکیک دقیق در JSON همراه‌اند.
گیت SQL-error/permission و حفظ state فقط آفلاین PASS؛ هیچ پذیرش مدل زنده یا SSE شبیه‌سازی‌شده به‌عنوان واقعی شمرده نشده است.
