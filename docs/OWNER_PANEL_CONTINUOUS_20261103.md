# پنل مستمر مالک — ۲۰۲۶-۱۱-۰۳

**آماده تست اکتشافی مالک — هنوز پذیرش نهایی نیست.** A تکمیل شد؛ پذیرش B به‌علت نبود شاهد مرورگر و تأیید مالک جزئی است. تکمیل همه جدول‌های فروش، کل MVP یا RAG ادعا نمی‌شود.

## اجرا و نسخه

```powershell
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\launcher.bat'
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\launcher.bat' --status
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\launcher.bat' --stop
```

URL: http://127.0.0.1:18001 . start عادی سرور تکراری نمی‌سازد و ورود مرورگر را از کنترل خصوصی موجود باز می‌کند؛ ENROLL/رمز تازه نمی‌خواهد. ابطال رسمی با `--revoke-owner`؛ حقوق SQL تغییر نمی‌کند. بازفعال‌سازی صریح با `--configure-owner` و بررسی مجدد همان هویت/دامنه است. autostart یا Windows service نصب نشده است.

کد runtime: `cbf9c3c`؛ build `fcee0403d778486e`؛ PID4756؛ شروع 08:16:29.421484Z. کد بارشده توابع حیاتی با source تطبیق و manifest از launcher در پوشه خصوصی `builds` ثبت شد؛ این attestation تمام globals/کتابخانه‌های native نیست. readiness در 08:22:24Z احراز شد. commit مستندات بعدی کد runtime را تغییر نمی‌دهد. نمونه B در worktree/پورت/نشست جدا آزموده و سپس از کنترل رسمی stop شد. دو تعویض مالک با هماهنگی صریح انجام شدند؛ session حافظه‌ای فرایند قبلی منتقل نشد.

## اصلاحات

- `7121f1e`: تنظیم مستمر قابل‌لغو، trace خصوصی و launcher؛ رکورد منقضی قبلی بایگانی و ledger/مصرف قدیمی حفظ شدند. readonly، هویت، scope، validator، timeout، ظرفیت، session و Origin/Host حفظ شدند.
- `d23d65b`: جمع داخل alias مانند «فرصت‌های فروش» closed grammar را می‌شکست؛ تطبیق همان alias اصلاح شد. شرط ناشناخته حذف نمی‌شود.
- `cbf9c3c`: مدل می‌توانست پیگیری کامل مشتری و ROW_DETAIL معتبر را به clarification تبدیل کند. قرارداد ابزار موجود حفظ شد؛ ID، TTL، نسخه، lookup و grant همچنان در ابزار بررسی می‌شوند. خطا یا خروجی نامعتبر provider همچنان قبل از ابزار متوقف است.
- commitهای آزمایشی `a6f814e`، `6eae48b`، `5d177ce` جدا حفظ‌اند. اصلاح آزموده با patch بررسی‌شده و commit تازه منتقل شد؛ merge/reset/amend/push انجام نشد.

## آزمون واقعی

شواهد زیر در `C:\Lunatech\review_out\dynamics-continuous-20261103` خارج Git هستند؛ نام/ID/متن یادداشت و params خصوصی در آن‌ها ذخیره نشده‌اند.

| سناریو | normal | HTTP SSE | مرجع و شاهد | مرورگر |
|---|---|---|---|---|
| COUNT فرصت، آخرین تیکت CreatedOn/ID، جزئیات اولی | PASS روی نسخه نهایی مالک | آخرین/اولی روی B نیز PASS | aggregate مستقل و MAX زمان + tie-breaker؛ a-delivery-final.json | NOT RUN |
| کل/برنده فرصت، کل/باز سرنخ | PASS | PASS، یک done | StringMap جاری و aggregate مستقل؛ b-acceptance.json روی a6f814e؛ اجرای دوباره همه موارد روی cbf9c3c ادعا نمی‌شود | NOT RUN |
| نام کوتاه → مالک → گزینه → count | PASS | PASS | lookup محدود و COUNT مستقل؛ b-acceptance.json | NOT RUN |
| مشتری → بازها → اولویت → ردیف دوم → آخرین یادداشت | PASS روی نسخه نهایی | PASS روی نسخه نهایی، یک done | ID/زمان فقط در RAM با مرجع مستقل؛ owner-chain-final.json | NOT RUN |
| Account فعال و محدود | PASS روی B | NOT RUN تازه | فیلتر metadata و فهرست مستقل؛ b-followup-final.json | NOT RUN |
| پیام عمومی و بازگشت به همان فهرست | PASS روی نسخه نهایی | NOT RUN این سناریو | مرجع فهرست ثابت؛ owner-behavior-final.json | NOT RUN |
| مشتری ناموجود | PASS رفتار عدم تطبیق؛ count ساختگی نشد | NOT RUN | customer_not_found؛ b-followup-final.json | NOT RUN |
| درخواست نوشتنی/خارج از دامنه امنیتی | امتناع PASS، صفر SQL | قطع stream امتناع، صفر SQL | owner-behavior-final.json؛ query نوشتنی ارسال نشد | NOT RUN |

قطع HTTP پس از stream_started انجام شد؛ لغو query طولانی درحال اجرا **NOT RUN** است. نمونه اول فقط یک تیکت باز داشت و row2/یادداشت آن NOT RUN ماند؛ پس از جست‌وجوی محدود TOP20، نمونه مناسب پیدا و مسیر موفق مستقل اجرا شد. شکست‌های اولیه در a-live.json، b-acceptance.json و b-row2-note.json حفظ شدند؛ PASS بازنویسی نشدند.

مرورگر با launcher باز شد؛ Computer Use نتوانست URL مرورگر Windows را مطمئن احراز کند و ابزار UI متوقف شد. دور زده نشد؛ build/API جای browser PASS نیست. تأیید دستی مالک ثبت نشده است.

## مجوز، داده و مصرف

تنظیم رسمی مستمر از **2026-11-03T07:45:13.491864Z** / **۱۱:۱۵:۱۳ تهران**؛ end=null، limits=null، قابل‌لغو و بدون مهلت/سهمیه تجمعی/claim پایلوت. scope_hash:
`f99cd2174ad464cfed12395be2ade2c76f92af5087e93eae34f6eb25ce2a7edd`.

هویت واقعی login/user و دیتابیس با بررسی فنی تأیید شدند: lunatech_local_reader / LunaGroup_MSCRM. هر اتصال تازه در این نسخه ۱۶ ارسال preflight دارد؛ حقوق سرور، دیتابیس، نقش، ستون، schema و اشیاء/EXECUTE بررسی شدند؛ هیچ probe نوشتنی یا تغییر مجوز اجرا نشد. نتیجه به دیتابیس دیگر تعمیم ندارد. مسیر پایه/نما با reader است، نه Filtered View با هویت هر کاربر CRM؛ فقط مالک محلی در scope مصوب مجاز است. مرجع اختیار سازمانی: **اظهار مالک، احراز مستقل‌نشده**؛ کنترل فنی جایگزین این اظهار نشده است.

در 08:22:24Z: **۳۸۸ تلاش native** = preflight۲۴۰ + lookup۲۴ + metadata۲۱ + product۶۳ + reference۴۰؛ شکست native صفر (زیرمجموعه، دوباره جمع نمی‌شود). ۱۵ تلاش ledger منقضی قبلی جدا محفوظ است. مشاهده آغاز این epoch پیش از smoke۱۶ بود. «مانده سهم مالک» در حالت مستمر موضوعیت ندارد؛ timeout≤۱۵ثانیه، نتیجه≤۲۰ و کنترل ظرفیت باقی‌اند.

۶۶ تلاش chat HTTP شامل stream قطع‌شده، جدا از login/control/readiness/static GET؛ ۶۳ تلاش واقعی transport مدل و ۶۳ پاسخ200 از trace ماندگار ثبت شدند. probe جدا یا retry درایور انجام نشد. این دور ۴۲۹ نداشت؛ علت تاریخی ۴۲۹ همچنان احرازنشده است. Groq/openai/gpt-oss-120b از profile مقصد pin‌شده فراخوانی شد؛ provider/model/key عوض نشد.

policy ساختاری محدودتر موجود حفظ شد؛ history مختلط، ID، متن خام CRM/یادداشت و repair حساس خودکار ارسال نمی‌شوند. متن یادداشت داده غیرقابل اعتماد است؛ DocumentBody خوانده نشد. لاگ خارج Git در `%LOCALAPPDATA%\LunaTech\sql-agent-owner-pilot\trace-18001\owner-trace.jsonl`، با ACL خصوصی و حداکثر هشت فایل۲MiB است. Q/A قالب معنایی غیرقابل‌بازسازی و SQL/نوع params پالایش‌شده‌اند؛ متن کامل یا مقادیر خصوصی ثبت نمی‌شوند. خطا را با ساعت و trace ID کوتاه زیر پاسخ گزارش کنید.

## تست و build

Python3.12.7 و bootstrap موجود با env پاک، منع .env/SQL/provider/network و نوشتن فقط در خروجی مصنوعی؛ denied={} و هیچ assertion حذف نشد. گیت پایه128تست/17فایل با نسخه خودش محفوظ است. گیت نهایی **20تست/3فایل** در owner-context-gate با source_unchanged=true و **صفر mismatch فعلی** به نسخه تحویل متصل است. گیت12تست/3فایل final-affected-gate، گیت21تست/4فایل B-gate و گیت27تست/4فایل row-admission-gate شاهد تغییرهای مرتبط‌اند؛ اعداد همپوشانی دارند و جمع قابلیت یا تست یکتا نیستند. redها در sales-red، followup-red و row-admission-red-assert محفوظ‌اند. Vite معمول از launcher هنگام نیاز build و سپس frontend_hash یکسان reuse شد؛ کل مخزن سبز اعلام نمی‌شود.

## پوشش ۱۸ منبع

همه نگاشت‌های جدول زیر از metadata ذخیره‌شده schema_catalog.json و schema=`dbo` هستند؛ refresh زنده همه۱۸منبع ادعا نمی‌شود. فقط ستون‌های مصوب هشت منبع selected در preflight جاری SELECT مؤثر داشتند. metadata مجوز داده نیست؛ برای inactiveها نیاز به GRANT از گزارش قدیمی فرض نشده است.

| موجودیت/نگاشت | نوع ذخیره‌شده | کاتالوگ/مجوز داده این runtime | عملیات و کمبود |
|---|---|---|---|
| Incident | VIEW | selected / ستون مصوب verified | list/count/row/current note/customer/owner؛ live |
| OpportunityBase | USER_TABLE | selected / ستون مصوب verified | list/count و وضعیت؛ live منتخب |
| LeadBase | USER_TABLE | selected / ستون مصوب verified | list/count و وضعیت؛ live منتخب |
| Account | VIEW | selected / ستون مصوب verified | resolver دقیق و فهرست فعال محدود؛ live |
| Contact | VIEW | selected / ستون مصوب verified | وابستگی typed؛ خواندن مستقل پذیرفته نشده |
| AnnotationBase | USER_TABLE | selected / ستون مصوب verified | فقط آخرین یادداشت رکورد current typed؛ live |
| ActivityPointerBase | USER_TABLE | metadata-only / خارج scope | فعال نشد |
| SystemUser | VIEW | selected / ستون مصوب verified | وابستگی؛ query مستقل پذیرفته نشده |
| StringMapBase | USER_TABLE | selected / ستون مصوب verified | کلید موجودیت+فیلد+مقدار+زبان؛ live metadata |
| QuoteBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| QuoteDetailBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| SalesOrderBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| SalesOrderDetailBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| InvoiceBase | USER_TABLE | metadata-only / داده احرازنشده | inactive؛ سؤال فاکتور پشتیبانی اجرایی ندارد |
| InvoiceDetailBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| OpportunityProductBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| ProductBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |
| TransactionCurrencyBase | USER_TABLE | metadata-only / داده احرازنشده | inactive |

رابطه/JOIN حدسی اضافه نشد. پوشش کامل نیازمندی‌های کسب‌وکار احرازنشده است. منبع رسید/پرداخت در اتصال فعلی شناسایی یا تأیید نشده؛ مالی/ارز پایه/وصول unknown / تصمیم مالک است.

## باقی‌مانده

RAG ساخته یا فعال نشد. owner_runtime دسترسی factory retrieval را خارج از دامنه محلی رد می‌کند. مسیر عمومی app/rag/pipeline.py فیلتر file_ids و delete_file دارد؛ TableRagService برای رکورد تغییرکرده delete_where/بازسازی دارد. ACL رکوردی عمومی و sync رکورد حذف‌شده از منبع اینجا اثبات نشده‌اند. وجود کد شاهد امنیت یا پذیرش RAG نیست. بهینه‌سازی C/preflight انجام نشد و تحویل A را عقب نینداخت.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| A، smoke مالک، Context/یادداشت normal/SSE، readonly، trace/launcher | مرورگر و تأیید کسب‌وکار | ابزار UI به علت احراز URL متوقف شد | مالک launcher را اجرا و سؤال/گزینه/پایان stream/trace ID را بررسی کند؛ راز نفرستد |
| ۲۵ قرارداد بدون تغییر محفوظ | تأیید موردی و موارد اجرا‌نشده | همه۲۵ مورد سؤال طبیعی نیست؛ pending فعال نیست | پیوست موجود و شاهد تکمیلی، بدون تغییر سؤال برای سبزشدن |
