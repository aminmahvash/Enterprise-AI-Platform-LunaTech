# گزارش کاربران سیستمی ActivityPointer — ۲۸ آبان
v19 فعال ماند: عددهای A1/A2/R04 برابر Reader و برچسب جدول‌ها درست بود؛ تطبیق نام نفر اول انسانی در توضیح A2 احراز نشد، بنابراین شرط کامل A2 برآورده نشده است. پذیرش نهایی ادعا نمی‌شود.
پیش‌بررسی: git status --short خالی؛ HEAD=4c8a7aa793c10f208cf5e369f235bf4463b16acc؛ PID=11796؛ active=v18؛ build=fe6d5f516f12d2f5؛ trace=ea355ee8c8b5؛ ۲۴ هش ثبت شد.
پنل کادر system_users و انتخاب چندتایی person_columns دارد: [SchemaBuilderPanel.jsx:414](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:414)، [خط 417](C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components/SchemaBuilderPanel.jsx:417). value_labels کادر ویرایش مستقیم ندارد؛ فرم Suggestions از خط 388 تا پایان آن را رندر نمی‌کند.
[راهنمای کلیکی، بخش تازهٔ خ](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/PANEL-CLICK-GUIDE.md:64) روش پرکردن دو کادر و محدودیت UI برچسب کدها را توضیح می‌دهد. فرانت تغییر نکرد؛ آزمون مرورگر جدید انجام نشد.
تطبیق SELECT DISTINCT CreatedByName با Reader: شکل دقیق دو حساب مشاهده‌شده «مدیر سیستم» و SYSTEM است. «توسعه دهنده» و «پشتیبانی داینامیکس 365» در مقادیر فعلی پیدا نشدند، حتی پس از یکسان‌سازی ی/ک، ارقام، فاصله و نیم‌فاصله؛ این دو فقط مطابق فهرست صریح مالک ثبت شدند، نه به ادعای مشاهده در Reader. نام شخص واقعی چاپ نشده است.
ثبت فقط سه فیلد از API رسمی: person_columns=[CreatedByName,OwnerIdName]؛ system_users همان چهار نام مصوب؛ value_labels شامل ۱۳ نوع ActivityTypeCode و چهار StateCode خواسته‌شده است. هیچ کد یا فیلدی رد نشد؛ reason_code رد ندارد.
پیش‌نویس HTTP200، trace=d14862df247f؛ فعال‌سازی HTTP200، trace=1845f8a0d436؛ v19. [شاهد](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-SYSTEM-ACTIVATION.json). راهنما، عنوان‌ها، ستون‌ها و ساختار دقیقاً مثل v18؛ تمام overlayهای دیگر و Incident برابر v18 و Incident همچنان بدون overlay است.

| سؤال | جواب | عدد Reader | trace | درست؟ |
|---|---|---|---|---|
| A1 امروز چه فعالیت‌هایی ثبت شده؟ | ۷ ردیف؛ نوع فارسی، بدون کد خام | ۷ | a2a2cd3da3b4 | بله |
| A2 این ماه چه کسی بیشترین فعالیت را داشته؟ | ۸۱۶/۳۰۱/۴۹/۴۶/۱۳؛ دو حساب سیستمی حاضر هر دو برچسب دارند | ۸۱۶/۳۰۱/۴۹/۴۶/۱۳ | e738870cc25a | عدد و جدول بله؛ توضیح کامل خیر |
| R04 پنج مشتری برتر از نظر تیکت | ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶ | ۵۱۷/۱۶۵/۱۴۶/۱۳۵/۱۱۶ | 6b33f51e7f2f | بله |

توضیح A2: تطبیق دقیق نام نفر اول انسانی با متن پاسخ احراز نشد؛ trace=0493650601a9. عبارت معیار زمان نیز در این توضیح دیده نشد. توضیح A1 عبارت مصوب را یک‌بار داشت؛ trace=757e3807a95b. پاسخ‌های توضیح از HTTP200 مدل آمده‌اند، ولی وضعیت guard در trace عمومی «other» ذخیره شده؛ علت دقیق کمبود متن از این لاگ قابل اثبات نیست.
هر سؤال گفتگوی تازه؛ مرجع Reader با COUNT(ActivityId)/COUNT(IncidentId)، حدود ۶٫۲ تا ۶٫۴ ثانیه پس از پاسخ. معیار زمان CreatedOn و مرز تهران: امروز 2026-11-18T20:30:00 و ماه 2026-10-22T20:30:00 UTC؛ اعلان‌های 10119/10121 حذف‌اند. [آزمون‌ها](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-SYSTEM-TESTS.json)، [شاهد توضیح](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-SYSTEM-EXPLANATION-TRACE.json).
SHA256: [قبل، ۲۴ فایل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-SYSTEM-HASHES-BEFORE.json)، [بعد، ۲۵ فایل](C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/ACTIVITY-SYSTEM-HASHES-AFTER.json). تنها schema_active.json تغییر کرد و schema_v19.json از مسیر رسمی اضافه شد؛ همهٔ نسخه‌های قبلی و چهار فایل مالک ثابت‌اند.
برگشت مجاز در صورت نیاز: مدیریت اسکیما ← نسخه‌ها ← تاریخچه ← v18 ← «بازگشت به این نسخه»؛ سپس نشان فعال و A1/A2/R04 را با Reader کنترل کنید. در این کارت rollback انجام نشد؛ به v15 برنگشتیم.
کد تغییر نکرد، کامیت تازه و ری‌استارت نداشت. دامنه، مجوزها و منابع دیگر تغییر نکردند.
نهایی: active=v19؛ 10 منبع؛ PID=11796؛ build=fe6d5f516f12d2f5؛ سرور روشن؛ trace وضعیت=ff09c02df438.
