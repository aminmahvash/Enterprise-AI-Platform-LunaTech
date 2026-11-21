# text2sql-finish-18004-20261110

**۱۸۰۰۴ آماده است.** PID `9676`، build `d030f09ccff27e2b` و `TEXT2SQL_ENABLED=false` در همان runtime تأیید شد. ریستارت کامل بود.
فلگ به‌دلیل ثبت صفر به‌جای ۵۱۷ در شمارش کل نیرو فراب خاموش ماند. تکرار نهایی ۵۱۷ بود. چت عادی چهار برابری و دو رد امن داشت، بنابراین revert انجام نشد.
Worktree در بررسی اولیه تمیز بود. کامیت‌ها به‌ترتیب `800683a`، `7944e7d`، `0e6ca03`، `823f032`، `8617207`، `774d6f2` و `65fc722`.

```text
$ git diff --stat f81b322 HEAD
 backend/app/text2sql/catalog.py                    |   2 +
 backend/app/text2sql/display_labels.py             |  99 ++++++
 backend/app/text2sql/engine.py                     | 366 ++++++++++++++++++---
 .../text2sql/installations/lunatech-review.json    |   8 +
 backend/app/text2sql/live.py                       |   4 +-
 backend/app/text2sql/service.py                    |  21 +-
 backend/test_text2sql_wire.py                      | 129 +++++++-
 frontend/src/components/Text2SqlPanel.jsx          |  63 ++--
 8 files changed, 620 insertions(+), 72 deletions(-)
```

## SQL آزاد و تکرارها

| سؤال | request id | مدل | نتیجه | مرجع | وضعیت |
|---|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `079e6dd0-5612-4489-889b-da87ef374be2` | gemini-3.5-flash-lite | ۱۲ | ۱۲ | برابر |
| تیکت‌های باز را نشان بده | `b6467659-6f2e-484a-8fe1-2e31bc423a86` | gemini-3.5-flash-lite | ۱۲ ردیف | ۱۲ | برابر |
| نیرو فراب چند تیکت زده؟ | `db9222b2-1325-457d-b5d8-390b9afd75ce`<br>`9ae352a1-500c-4945-908d-5a9d672455f2`<br>`4074c60b-a0f5-41c0-893c-4521cc608681` | gemini-3.5-flash-lite | `validation`<br>۰<br>۵۱۷ | ۵۱۷<br>۵۱۷<br>۵۱۷ | خطا<br>نابرابر<br>برابر |
| فاکتورهای نیرو فراب پاسارگاد | `d7084796-aa7b-405c-a27a-1a83bf1643f6` | gemini-3.5-flash-lite | ۲، ۲ نام | ۲ | برابر |
| مشتری‌هایی که بیشترین تیکت را دارند | `c2ccfc04-9243-4e95-b5e5-511dc498560f`<br>`d83b0997-01b0-4be4-ae85-4a08a4b1d9d0`<br>`4e6bd4cd-7d38-4bb5-9ec4-410365b742f8` | gemini-3.5-flash-lite | ۱۰ گروه با نام، بیشترین ۵۱۷<br>`validation`<br>۳۹ گروه با نام، بیشترین ۵۱۷ | بیشترین ۵۱۷<br>بیشترین ۵۱۷<br>۳۹ گروه، بیشترین ۵۱۷ | برابر<br>خطا<br>برابر |
| شماره تلفن اصلی نیروفراب | `87e2d241-f75f-4950-9252-0bef05ecca9f` | gemini-3.5-flash-lite | مقدار یکسان، خصوصی | تلفن ثبت‌شدهٔ حساب، خصوصی | برابر |
| بیشترین مبلغ فاکتور و مشتری آن | `6128070c-5532-4c61-8120-9fc28ec574f8`<br>`b132a300-8722-40aa-ad93-396a0c1d1f84` | gemini-3.5-flash-lite | دو پاسخ جدا به‌جای یک پاسخ<br>۷۹۷۰۰۰۰۰۰۰، ۱ نام | مقایسهٔ پاسخ تک‌بخشی انجام نشد<br>۷۹۷۰۰۰۰۰۰۰ | نابرابر<br>برابر |
| هر مالک چند تیکت باز دارد؟ | `0633c229-3700-4899-9c9e-ef99046ac117` | gemini-3.5-flash-lite | ۵، ۵ نام | ۵ گروه | برابر |
| تعداد باز و تعداد تیکت نیرو فراب | `e54550b5-8f3e-4501-bba1-21220350545e` | gemini-3.5-flash-lite | ۱۲ و ۵۱۷ | ۱۲ و ۵۱۷ | برابر |
| ۵ مشتری با بیشترین تیکت با اسم | `b0e168f8-0e7c-497b-bffd-2d96154271c6` | gemini-3.5-flash-lite | ۵ گروه با نام، بیشترین ۵۱۷ | ۵ رتبه، بیشترین ۵۱۷ | برابر |
| تیکت‌های باز نیرو فراب چند تاست؟ | `06df290a-beb5-4207-9401-35d2a9498215` | gemini-3.5-flash-lite | ۰ | ۰ | برابر |
| جمع مبلغ فاکتورهای نیرو فراب پاسارگاد | `0431f2b9-d7e0-418c-8f9d-50f440bca0c9`<br>`deac99f1-8c85-429e-9239-17735553423e` | gemini-3.5-flash-lite | `validation`<br>۱۹۳۵۰۰۰۰۰ | یک ردیف تجمیعی<br>۱۹۳۵۰۰۰۰۰ | خطا<br>برابر |
| تیکت‌های باز هر مشتری با اسم | `6e22d1ad-616d-40c1-a0bc-469dc396ab4a`<br>`e42b91e9-5924-487b-8329-7e47d69ba6a0`<br>`6b413203-6a76-4fa2-bdb0-5e83eb9d6ce4` | gemini-3.5-flash-lite | `validation`<br>`validation`<br>`validation` | ۷ گروه<br>۷ گروه<br>۷ گروه | خطا<br>خطا<br>خطا |
| در آبان ۱۴۰۵ چند تیکت ثبت شده؟ | `1b8e8ecf-f516-4bdb-b7f3-b9231890ef0d` | اجرا نشد | `date_basis` | مبنای ذخیره تأیید نشده | رد امن |
| بیشترین فاکتور برای کدام مشتری است؟ با اسم | `95f423a7-dd27-437f-be97-0f79ddb10d71` | gemini-3.5-flash-lite | ۷۹۷۰۰۰۰۰۰۰، ۱ نام | ۷۹۷۰۰۰۰۰۰۰ | برابر |

## چت عادی با فلگ خاموش

| سؤال | request id | نتیجه | مرجع همان دقیقه | وضعیت |
|---|---|---|---|---|
| تیکت‌های باز چند تاست؟ | `596146e7a438` | ۱۲ | ۱۲ | برابر |
| تیکت‌های باز را نشان بده | `9e363860de7b` | ۱۲ ردیف، ترتیب یکسان | ۱۲ | برابر |
| نیرو فراب چند تیکت زده؟ | `83476d8a11d9` | ۵۱۷ | ۵۱۷ | برابر |
| چند فرصت باز داریم؟ | `a31f995c43e2` | بدون اجرای SQL | `Opportunity.StateCode` خارج از scope | رد امن |
| بزرگ‌ترین فرصت باز کدومه؟ | `bde8e14e9ee5` | بدون اجرای SQL | `Opportunity.StateCode` خارج از scope | رد امن |
| بیشترین مبلغ فاکتور | `a97bc640b976` | ۷۹۷۰۰۰۰۰۰۰ | ۷۹۷۰۰۰۰۰۰۰ | برابر |

- **گارد شمارش کل مشتری.** الگوی عمومی «چند تیکت زده/ثبت کرده» پس از نرمال‌سازی، اگر سؤال صراحتاً باز نباشد، اجرای شمارش را به حساب resolve‌شده، منبع Incident، بدون JOIN/CTE و فقط ستون‌های `CustomerId` و `CustomerIdType` در WHERE محدود می‌کند. شرط `StateCode` پیش از Reader رد می‌شود. نام مشتری و مقدار عددی ثابت در این گارد وجود ندارد. [تشخیص](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/engine.py:22>) · [گارد](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/engine.py:442>)
- **تیکت باز هر مشتری با اسم.** هر دو پیشنهاد نهایی با `customer_type_scope` رد شدند. یکی `TicketNumber` را به GROUP BY اضافه کرد و دیگری GROUP BY و شمارش نداشت. پیشنهاد این است که موتور طرح گروه‌بندی را به `CustomerId, CustomerIdType, COUNT_BIG(*)` محدود کند، شرط باز و هر دو نوع تأییدشده را bind کند و نام را پس از اجرا بگیرد. [اعتبارسنجی](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/engine.py:472>)
- **آبان ۱۴۰۵.** تبدیل تقویم انجام‌پذیر است، اما UTC بودن ذخیرهٔ `Incident.CreatedOn` در metadata تأیید نشده است. پیش از فعال‌کردن مرجع و مسیر تاریخ، مبنای ذخیره باید با شواهد رسمی همان منبع تأیید شود. در این اجرا برای این سؤال SQL و مرجع زمانی اجرا نشد. [گارد تاریخ](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/engine.py:183>) · [اتصال metadata](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/text2sql/catalog.py:182>)
- **بازگشت.** `git revert --no-edit 65fc722 774d6f2 8617207 823f032 0e6ca03 7944e7d 800683a` در worktree ۱۸۰۰۴، سپس stop/start با `launch_b.py` و فلگ خاموش.
- **بودجهٔ کل مأموریت.** پذیرش SQL `1758 → 1854`، Provider `1276 → 1320`، چرخه `13 → 13`، native `4448 → 4744`.
- [FINISH-SSMS.sql](<C:/Lunatech/review_out/dynamics-text2sql-20261110/FINISH-SSMS.sql>) · [شواهد خاموش](<C:/Lunatech/review_out/dynamics-text2sql-20261110/.runtime-18006/complete-18004/finish-ordinary.jsonl>)

