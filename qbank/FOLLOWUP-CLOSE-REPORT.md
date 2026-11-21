# گزارش followup-close-20261120

پیش‌بررسی شاخهٔ feature/followup-overview-20261119، HEAD=8bbd706، git تمیز، PID=18212، build=b6466ff16f5fc7c5، v19 و trace=e294ef73d711. new_CaseTimers فعال نبود و A8 موضوعیت نداشت.
نهایی ۱۸۰۰۴، v19، PID=4444، build=4f7d7bb2945afbfe، trace=9eda1a3e6319. فلگ PENDING_SOURCE_FOLLOWUP خاموش، OVERVIEW_SUMMARY خاموش، CLARIFY_BUTTONS خاموش و DEFAULT_TIME_CREATEDON روشن است.

| بخش | کامیت | نتیجه |
|---|---|---|
| الف | 3c93d51 | «همه» در pending درخواست انتخاب یک منبع می‌دهد. SQL اجرا نمی‌شود و بازه با همان مهلت باقی می‌ماند. انتخاب‌های تکی با trace و Reader برابر: 2/۳. |
| ب | 8da82f3 | ابزار ASGI ماژول ui_info را از شاخهٔ درست بارگذاری کرد. overlay فقط در حافظه بود. تطبیق زندهٔ مجموع منابع: 0/۴. |
| پ | 57c2dc1 | نوع استثنا، علت رد، نوع پاسخ، شمار فیلدها و نوع/طول answer ثبت می‌شود. دادهٔ سلول و متن مدل در این رویداد ذخیره نمی‌شود. گارد عدد همان است. |

| سؤال | عدد/نتیجه | Reader | trace | درست؟ |
|---|---|---|---|---|
| همه | درخواست انتخاب یک منبع، بدون SQL | — | a7ff37f027a6 | بله |
| همه | درخواست انتخاب یک منبع، بدون SQL | — | 11128ddc5063 | بله |
| فعالیت های کاربران | 23 | 23 | 240944cff459 ← a759c5dd79ca | بله |
| تیکت‌ها | session | 0 | 374d9f35247e ← dd26a660db4d | خیر |
| سرنخ‌ها | 4 | 4 | a25486f10d55 ← 7fe277330e7f | بله |
| فرصت‌های باز چندتاست؟ | 35 | 35 | 83f22ec23dc9 | بله |
| امروز داینامیکس چه خبره؟ | پاسخ عمومی | فعالیت‌های کاربران=23، تیکت‌ها=0 | d4c29e23e01b | خیر |
| این ماه چیا شده؟ | model_timeout | فعالیت‌های کاربران=1251، تیکت‌ها=73 | 2431b8a69bb9 | خیر |
| این هفته وضع چطور بوده؟ | پاسخ تک‌منبعی خارج از مسیر خلاصه | فعالیت‌های کاربران=249، تیکت‌ها=10 | 92cfc8ffb327 | خیر |
| امروز در تیکت‌ها چه خبره؟ | مسیر عادی بدون خلاصه | تیکت‌ها=0 | 38ca7681f6d4 | خیر |
| R01 تیکت‌های باز چندتاست؟ | 16 | 16 | cc915fd10d1f | بله |
| R02 لیست کن | 16 | 16 | 4f05d8f788e7 | بله |
| R03 سومی رو توضیح بده | 1 | تطبیق شمارهٔ ردیف انتخابی | e3be95a61688 | بله |
| R04 پنج مشتری برتر از نظر تیکت | 517/165/146/135/116 | 517/165/146/135/116 | 7030d4a1342b | بله |
| R05 فرصت‌های باز چندتاست؟ | 35 | 35 | f4563d7cf41e | بله |
| R06 شماره تلفن شرکت نیرو فراب | 1 | تلفن ثبت‌شده | e637dae453dc | بله |
| R07 چند کاربر فعال داریم؟ | 18 | 18 | 0d0c3f746336 | بله |
| R08 کاربرهای فعال را با سمتشان لیست کن | model_timeout | 18 | 93aaccc2e0c1 | خیر |
| R09 ایمیل کارشناسی که بیشترین تیکت باز را دارد چیست؟ | rows=1، first_count=5 | top_count=5، single_email=True | 3c1bde88708a | ردیف اول درست، تک‌ردیفی |
| R10 مخاطبین شرکت ملک مقوا را لیست کن | 8 | 8 | 2aa06f5c091f | بله |
| R11 این ماه چند مخاطب جدید ثبت شده؟ | model_timeout | 10 | eda0a886d53b | خیر |
| R12 تیکت های باز را لیست کن | 16 | 16 | 3a358311f90b | بله |
| R13 چهارمی رو توضیح بده | 1 | تطبیق شمارهٔ ردیف انتخابی | fe5fd53efa22 | بله |
| R14 لیست فرصت‌های باز | provider_temporary | 35 | a87e4c7eb45a | خیر |
| R15 مشتری‌ها را لیست کن | provider_temporary | 50 | 7140600185dd | خیر |
| A1 امروز چه فعالیت‌هایی ثبت شده؟ | provider_temporary | 23 | b8238f81bca4 | خیر |
| A2 این ماه چه کسی بیشترین فعالیت را داشته؟ | provider_temporary | 828/303/49/46/14 | 1a49eebb8e00 | خیر |
| A4 این ماه چه کسی بیشترین تیکت را جواب داده؟ | provider_temporary | unsupported_concept، بدون SQL و عدد | 4a22c870469e | خیر |
| R04-2 پنج مشتری برتر از نظر تیکت | provider_temporary | 517/165/146/135/116 | 4b35513ec799 | خیر |
| R04-3 پنج مشتری برتر از نظر تیکت | provider_temporary | 517/165/146/135/116 | 548e5d844231 | خیر |
| R09-2 ایمیل کارشناسی که بیشترین تیکت باز را دارد چیست؟ | provider_temporary | top_count=5، single_email=True | 46c02da325a4 | پاسخ داده‌ای نرسید |
| R09-3 ایمیل کارشناسی که بیشترین تیکت باز را دارد چیست؟ | provider_temporary | top_count=5، single_email=True | 847441a18384 | پاسخ داده‌ای نرسید |
| R08 (تکرار) کاربرهای فعال را با سمتشان لیست کن | provider_temporary | 18 | b83aaac34871 | خیر |
| R11 (تکرار) این ماه چند مخاطب جدید ثبت شده؟ | 10 | 10 | d5d32dd39e0f | بله |

پایه 12/۱۵. رگرسیون به‌جز R09 11/۱۴. R04 در 1/۳ برابر بود. R09 از نظر ردیف اول 1/۳ (33%) و از نظر پاسخ تک‌ردیفی 1/۳ بود. از 3 اجرا، 1 پاسخ داده‌ای رسید. R واردشده به pending یا overview برابر صفر در trace‌های موجود.
ui_info.py در checkout مرجع وجود نداشت و در worktree وجود داشت. Python تازه، ماژول‌های worktree و peer لوپ‌بک را برای ASGI بارگذاری کرد. Reader از actor رسمی runtime استفاده کرد. خطاهای TestClient و actor نامعتبر با تغییر ابزار برطرف شدند. GET /api/ui_info روی build نهایی HTTP 200 داد (271830beef4f). [ابزار آزمون](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/followup_close_harness.py)
آزمون تیکت‌ها پس از timeout پیام اولیه نشست قابل‌ادامه نداشت. انتخاب فعالیت‌ها (۲۳ ردیف) و سرنخ‌ها (۴ ردیف) بازهٔ قبلی را حفظ کردند. پرسش نامرتبط ۳۵/۳۵ بود. پذیرش زندهٔ الف کامل نشد.
در بخش ب، trace d4c29e23e01b با provider_temporary در تشخیص. trace 2431b8a69bb9 مهلت ۹۰ ثانیه را در همان مرحله پر کرد (۷۹ ثانیه تشخیص پس از ۱۰ ثانیه فهم). برای هر دو تعداد SQL خلاصه صفر بود. trace 92cfc8ffb327 در فهم اولیه به aggregate رسید و اصلاً وارد تشخیص مرور نشد. هزینهٔ SQL چندمنبعی علت این timeout نبود.
R08، R14، R15 و A1/A2/A4 تا سقف تکرار پاسخ داده‌ای ندادند. دو تکرار R04 و دو تکرار R09 نیز همین وضعیت را داشتند. پذیرش نهایی کامل نشد.
خطای موقت تا سقف آزمون عددی از برنامه تولید نکرد و با صفر واقعی فرق دارد. trace هر تلاش در پروندهٔ رگرسیون ثبت است.
بخش پ با fixtureهای JSON خراب، شکل پاسخ نادرست و ValueError سنجیده شد. علت دقیق رخداد تاریخی ab497f8a7ecb در trace قبلی ثبت نشده است. ۲۷ آزمون مرتبط موفق بود. بسته‌های گسترده‌تر، خطای fixture در test_ui_info و 403 در دو test_customer_followup_admission داشتند.
شواهد زنده: [خلاصه و مرجع Reader](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-OVERLAY3.json) · [انتخاب منبع](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-PENDING2.json) · [رگرسیون](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-REGRESSION.json).
پیگیری تلاش‌های موقت با مکث ۶۰ ثانیه بین تکرارها: 343f72d50135, 06884b724c62, 9ac740712868, 502908cb6812, 7cf6c0faaed0, 8bcc73f31f2e, de768f145556, 7a9582dc1506, 6233e7e15f46, 8530d82e7682, 0d9efb09e5dc, a87e4c7eb45a, b4cb17866e12, 5d69cc59b53f, 7140600185dd, ecd4f61e8b16, 8982b33c2144, b8238f81bca4, 5b4076236fd7, 54e4c1c4c374, 1a49eebb8e00, 18a551f3f922, db8d8b62be3f, 4a22c870469e, 3e51954b7966, af4647c5684c, 4b35513ec799, 58356e499d78, df3611b92656, 548e5d844231, e77dcb235d9b, 999b65f495e1, 46c02da325a4, 69536a8f30b5, bc546e3913c2, 847441a18384, b64734a44403, b83aaac34871.
هش هر ۲۵ فایل برابر ماند. [قبل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-HASHES-BEFORE.json) · [بعد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-HASHES-AFTER.json) · [grep صفر مورد در کد افزوده](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-GREP.json) · [audit مسیرها](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/FOLLOWUP-CLOSE-ROUTES.json)
برای برگشت همین کارت در worktree، `git revert --no-edit 8da82f3 3c93d51 57c2dc1` را اجرا کنید و سپس ری‌استارت کنید.
برای برگشت به مبنا در worktree، `git switch --detach demo-freeze-20261119-v19b` را اجرا کنید و سپس ری‌استارت کنید.
برای ری‌استارت، `& "C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/OWNER-SCOPE-REAPPROVE.ps1" -Action restart` را اجرا کنید.
فرمان پیشنهادی برای امین بعد از پذیرش: `git switch feature/manager-hitl-20261119` و سپس `git merge --ff-only feature/followup-overview-20261119`. در این کارت merge انجام نشد.
