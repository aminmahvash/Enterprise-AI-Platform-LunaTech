# راهنمای کلیکی مدیریت اسکیما — امین / ۲۸ آبان
این راهنما از کد فرانت مالک استخراج شده؛ آزمون مرورگر جدید انجام نشده است. فعال‌سازی، نسخه می‌سازد و نتیجه باید با Reader سنجیده شود.

## الف) کدام نسخه فعال است؟
۱. در نشست مالک، «مدیریت اسکیما» را باز کنید. [شاهد ورودی](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/ChatPanel.jsx:235)
۲. بالای «نسخه‌ها»، کارت دارای نشان «فعال» شمارهٔ نسخه و تعداد جدول‌ها را نشان می‌دهد. در «اشیای فعال» هر منبع «فعال در vN» دارد. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:182)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:334)

## ب) افزودن یک جدول تازه
۱. در «انتخاب منبع»، نام واقعی جدول/نما را در «نام جدول یا نما» بنویسید و «جستجو» بزنید. روی منبع «قابل افزودن» کلیک کنید. «نیاز به مجوز» با «نیاز به دامنهٔ مصوب مالک» دو مانع جدا هستند. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:219)
۲. ستون‌ها را تیک بزنید؛ کلید واقعی و CreatedOn را نگه دارید. «عنوان فارسی» ستون‌های منتخب را پر کنید. ستون حساس را فقط با تصمیم خودتان انتخاب کنید. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:255)
۳. «ساخت پیش‌نویس» را بزنید. عنوان فارسی جدول و کادر «پیشنهاد مدل / راهنمای مصوب جدول» بعد از ساخت، در بخش «پیشنهاد مدل» ظاهر می‌شوند؛ پیش از ساخت، فقط عنوان ستون‌ها قابل ویرایش است. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:104)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:388)
۴. عنوان، «عنوان‌های فارسی ستون‌ها»، مترادف‌ها، راهنمای مصوب، ستون‌های پیش‌فرض و سؤال‌های نمونه را بررسی کنید. راهنما حداکثر ۳۰۰۰ نویسه است؛ مترادف یا برچسب نامرتبط اضافه نکنید. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:390)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:411)
۵. «پیشنهادهای ردشده» و خطاها را رفع کنید؛ سپس «تأیید و فعال‌سازی» بزنید. شمارهٔ تازه و کد پیگیری را یادداشت و در «نسخه‌ها» نشان فعال را بررسی کنید. این دکمه جدول را وارد چت می‌کند؛ ساخت پیش‌نویس به‌تنهایی چنین اثری ندارد. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:310)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:320)

## پ) ویرایش راهنمای جدول فعال
۱. در «اشیای فعال»، کنار جدول «ویرایش پیشنهاد مدل / نسخهٔ جدید» را بزنید. این مسیر خودش یک پیش‌نویس تازه می‌سازد. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:199)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:90)
۲. «پیشنهاد مدل / راهنمای مصوب جدول» را ویرایش کنید؛ عنوان و ستون‌ها را برای تغییر صرفِ راهنما دست نزنید.
۳. مستقیماً «تأیید و فعال‌سازی» بزنید. دوباره زدن «ساخت پیش‌نویس» فرم فعلی را پاک و بازسازی می‌کند. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:106)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:119)

## ت) برگشت از تاریخچه
«نسخه‌ها ← تاریخچه» را باز کنید؛ روی کارت نسخهٔ موردنظر، «بازگشت به این نسخه» را بزنید. برای برگشت این مأموریت v15 را انتخاب و نشان «فعال» را بررسی کنید. نسخه‌ها حذف نمی‌شوند. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:188)؛ [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:347)

## ث) خطاها
خطا را همراه reason_code، فیلد، جدول متداخل و کد پیگیری بخوانید؛ این اطلاعات کنار پیام نشان داده می‌شود. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:7)

| خطا | اقدام |
|---|---|
| 409 / draft_missing | پیش‌نویس در حافظهٔ همین نشست یافت نشده؛ منبع را دوباره باز و پیش‌نویس تازه بسازید. |
| 409 / version_stale یا metadata_changed | نسخه یا متادیتا عوض شده؛ پنل را تازه و پیش‌نویس را از نسخهٔ فعال بازسازی کنید. |
| proposal_too_long / proposal_field_type / proposal_rejected | فقط فیلد اعلام‌شده را کوتاه یا اصلاح کنید؛ پیشنهاد ردشده را دور نزنید. |
| column_title_empty / key_not_selected | عنوان را کامل یا کلید واقعی مشخص‌شده را انتخاب کنید؛ نام کلید را حدس نزنید. |
| column_permission / metadata_permission / projection_permission | Reader ستون را نمی‌خواند؛ انتخاب ستون را اصلاح یا از DBA بررسی مجوز بخواهید. |
| base_protected / key_conflict | قانون پایه را تغییر ندهید؛ همراه trace به مسئول فنی بدهید. |
| تداخل مترادف/عنوان با جدول دیگر | همان مترادف/عنوان تکراری را اصلاح کنید؛ نام جدول متداخل در خطا آمده است. |
| «افزودن به چت به دامنهٔ مصوب مالک نیاز دارد» / source_outside_scope | داشتن SELECT کافی نیست؛ امین باید مسیر رسمی و تعاملی بازتأیید مالک را اجرا کند، سپس پنل را باز کند. تأیید دامنه در وب وجود ندارد. |
| 503 یا 429 | همان مدل و کلید؛ ۶۰ ثانیه صبر، حداکثر دو بار دیگر. خطا هنگام ساخت/فعال‌سازی را با «نسخه‌ها» کنترل کنید؛ اگر نسخه ساخته شده، دوباره Activate نکنید. |
تعریف خطاهای پیش‌نویس و نسخه: [شاهد بک‌اند](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:314)؛ مجوز ستون و منبع: [شاهد بک‌اند](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_projection.py:20)؛ پیام دامنه در فرانت: [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:150)

## ج) دو هشدار
بین ساخت پیش‌نویس و فعال‌سازی ری‌استارت نکنید: پیش‌نویس در حافظهٔ نشست نگهداری می‌شود. پس از هر فعال‌سازی، چند سؤال ثابت R و مراجع Reader را دوباره اجرا کنید. [شاهد بک‌اند](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:315)
ساخت پیش‌نویس، تغییر ستون یا عنوان ممکن است فرم پیشنهاد فعلی را پاک کند؛ متن مهم را پیش از این کار نگه دارید. [شاهد فرانت](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:265)

## چ) new_CaseTimers: متن آماده و شاهد واحد زمان
این منبع در این مأموریت اضافه/فعال نشده است. فقط SELECT خواندنی برای سنجش واحد اجرا شد: ۲۰ رکورد اخیر دارای مقدار و شروع/پایان؛ ۱۹ فاصلهٔ مثبت، ۱۰ مورد مطابق دقیقه با تلورانس بزرگ‌ترِ ۰٫۰۵ دقیقه یا ۲٪؛ ۱۵ مورد با new_durationseconds/60 سازگار بود. نتیجه یکنواخت نیست؛ فعلاً نسخهٔ شمارش ثبت‌ها امن‌تر است.
[خلاصهٔ عددی شاهد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/CASETIMERS-TIME-UNIT-EVIDENCE.json)؛ رکورد خام، نام شخص و شناسه چاپ/ذخیره نشده‌اند. جمع مدت را تا روشن‌شدن داده/واحد تأیید نکنید.
متن را در کادر راهنمای جدول پیست کنید:

~~~text
معیار زمان فقط CreatedOn، زمان ثبت رکورد در CRM، است. ذخیره به UTC است؛ امروز، این هفته و ماه شمسی با مرز تهران محاسبه شوند. این ماه از ۱ آبان است. در هر پاسخ زمانی یک‌بار بگو «بر اساس زمان ثبت در CRM». برای تعداد ثبت‌ها از COUNT(new_CaseTimersId) استفاده کن. نام جدول زمان‌سنج پرونده‌هاست. اگر تفکیک شخص خواسته شد، شخص new_RefToUserName است. واحد و معنای new_TimeMin با فاصلهٔ شروع و پایان به‌طور یکنواخت تأیید نشده؛ مجموع زمان یا ساعت عملکرد نساز. سؤال با مفهوم یا سنجهٔ تعریف‌نشده را unsupported_concept اعلام کن، بدون عددسازی.
~~~
سؤال A8: «این ماه چند زمان‌سنج پرونده ثبت شده؟»؛ مرجع SSMS در جدول زیر. عنوان پیشنهادی «زمان‌سنج پرونده‌ها» و کلید new_CaseTimersId است؛ CreatedOn را حتماً انتخاب کنید.

## ح) بعد از هر جدول تازه این سه سؤال
برای این نمونهٔ new_CaseTimers، هر سؤال در گفتگوی تازه و مرجع همان دقیقه باشد. اگر جدول دیگری افزودید، سؤال اول و COUNT کلید را با جدول خود جایگزین کنید.

| سؤال | مرجع SSMS آماده | شرط قبول |
|---|---|---|
| A8: این ماه چند زمان‌سنج پرونده ثبت شده؟ | [کوئری شمارش](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE-SSMS.sql:2) | برابر Reader، CreatedOn و مرز تهران؛ عبارت معیار زمان یک‌بار |
| A1: امروز چه فعالیت‌هایی ثبت شده؟ | [کوئری فعالیت](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE-SSMS.sql:14) | جمع و نوع‌ها برابر؛ حذف اعلان‌ها صریح؛ معیار زمان یک‌بار |
| R04: پنج مشتری برتر از نظر تیکت | [کوئری رتبه](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE-SSMS.sql:29) | هر پنج عدد و ترتیب برابر جمعیت کامل؛ بدون فیلتر ارثی |

مرز ماه در فایل برای همین آبان ۱۴۰۵ است؛ پس از تغییر ماه باید مرز UTC ماه شمسی جدید جایگزین شود. یکسان‌بودن عدد با SSMS پذیرش خودکار همهٔ جزئیات نمایش نیست.

## خ) کاربران سیستمی و برچسب کدها — تکمیل ۲۸ آبان

بعد از «ساخت پیش‌نویس» یا «ویرایش پیشنهاد مدل / نسخهٔ جدید»، در بخش «پیشنهاد مدل»:

۱. در «کاربران سیستمی، هر نام در یک خط»، فقط نام حساب‌های سیستمیِ مصوب را با شکل دقیق رکورد وارد کنید؛ نام اشخاص واقعی وارد این فهرست نشود. در ActivityPointer دو نام مشاهده‌شدهٔ CreatedByName «مدیر سیستم» و SYSTEM بودند. «توسعه دهنده» و «پشتیبانی داینامیکس 365» در CreatedByName فعلی پیدا نشدند؛ در v19 صرفاً نام مصوب مالک‌اند. [شاهد کادر](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:414).
۲. در «ستون‌های نام کاربر»، با Ctrl دو گزینهٔ CreatedByName و OwnerIdName را انتخاب کنید. این فهرست برای نام نمایشی است؛ شناسهٔ GUID انتخاب نکنید. برچسب سیستم فقط با تطبیق نام دقیق و یکی از همین ستون‌ها به جدول افزوده می‌شود. [شاهد انتخاب چندتایی](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:417)، [شاهد اعمال برچسب](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/entity_display.py:129).
۳. برای value_labels در نسخهٔ فعلی پنل کادر ویرایش مستقیم وجود ندارد: جزء Suggestions از خط 388 تا پایان، این فیلد را رندر نمی‌کند. «معنی وضعیت» فقط states با دو معنی باز/بسته است؛ متن راهنما نیز جای value_labels نیست. [شاهد فرم](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:388).
برای جدول بعدی، اگر متادیتای واقعی برچسب‌ها را نیاورد، همین کمبود پنل را با trace به مسئول فنی بدهید. مسیر فعلی رسمی API پیش‌نویس/فعال‌سازی value_labels را می‌پذیرد، اما فقط کدهای موجود در option_labels همان پیش‌نویس مجازند؛ JSON اسکیما را دستی ویرایش نکنید. [شاهد اعتبارسنج](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/schema_manager.py:106).
۴. «تأیید و فعال‌سازی» بزنید، نسخه را کنترل و A1/A2/R04 را با Reader بسنجید. متن راهنما، عنوان و ستون‌ها برای تغییر صرف این تنظیمات ثابت بمانند؛ بین ساخت و فعال‌سازی ری‌استارت نکنید.
