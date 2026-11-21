# بررسی دامنهٔ مجوز Reader در ۱۸۰۰۴

**۱۹ آبان ۱۴۰۵** · کامیت `2492bdb`

خروجی مالک شامل **۹۱ ردیف GRANT SELECT** و یک `VIEW DEFINITION` است. این مجوزها همهٔ **۲۲۳ ستون مورد انتظار در ۱۸ منبع** را طبق قواعد گارد پوشش می‌دهند. برای `Incident` ردیف مجوز ستونی در خروجی نیست. `SELECT` کامل همان ۱۵ ستون را برای گارد پوشش می‌دهد و با سیاست ستونی مستند تفاوت دارد.

## مقایسهٔ مجوزها

- **کم‌شده طبق گارد:** هیچ‌کدام. `AnnotationBase` هر ۹ مجوز ستونی مورد انتظار را از قبل دارد. اسکریپت آن را تغییر نمی‌دهد.
- **اضافه نسبت به کاتالوگ:** SELECT کامل روی ۱۱ شیء خارج از کاتالوگ ثبت شده است. سه ویوی `dbo.Opportunity`، `dbo.Invoice` و `dbo.Lead` همان موارد گزارش‌شده پس از publish هستند. هشت مورد دیگر در اسکریپت ۵ نوامبر نیز آمده‌اند: `dbo.ActivityPartyBase`، `dbo.ContractBase`، `dbo.ContractDetailBase`، `dbo.EmailBase`، `dbo.EntitlementBase`، `dbo.PhoneCallBase`، `dbo.SubjectBase`، `dbo.UoMBase`. این اشیا وارد مقایسهٔ ستونی گارد نمی‌شوند. [اسکریپت قدیمی](<C:/Lunatech/review_out/grant-select-20261105.sql>)
- **وسیع‌تر از سیاست ستونی Incident:** مجوز کامل `dbo.Incident` به‌جای ۱۵ ردیف SELECT ستونی آمده است. این شکل در کد مجاز است. `VIEW DEFINITION` هم مطابق اسکریپت قبلی و مورد پذیرش گارد است. [اسکریپت ستونی](<C:/Lunatech/review_out/grant-incident-20261107.sql>)
- **استثناهای پذیرفته‌شده:** `dbo.OpportunityBase.StateCode` تنها ستون اضافهٔ صریح روی یک شیء کاتالوگ است و کد آن را می‌پذیرد. SELECT کامل روی هر ۱۱ منبع کاتالوگی که این نوع مجوز را دارند نیز در استثناهای گارد است.

## منبع انتظار گارد

`verify_execution_connection` نام فیزیکی و ستون‌های هر منبع را از `schema_catalog.json` ایزوله می‌گیرد و با مجوز مؤثر `sys.fn_my_permissions(name, 'OBJECT')` می‌سنجد. در `scope-baseline.json` همان ۱۸ منبع و همان ستون‌ها وجود دارد. baseline برای کنترل دامنهٔ اشیا، ستون‌ها و روابط برنامه است و ردیف‌های GRANT پایگاه را ذخیره نمی‌کند. [کاتالوگ فعال](<C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004/schema_catalog.json>) · [baseline](<C:/Users/Administrator/AppData/Local/LunaTech/sql-agent-sales-b-18004/scope-baseline.json>) · [گارد اتصال](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql/client.py:485>)

آخرین trace از چک ستون‌ها عبور کرده است. نتیجهٔ مالک هم مجوزهای نوشتن و اجرا را که بررسی کرده رد می‌کند. علت خطای فعلی هنوز مشخص نیست. برای بررسی مرحلهٔ تکمیلی، نشست مستقیم با login خود Reader لازم است. گارد `ORIGINAL_LOGIN()`، `SUSER_SNAME()` و `USER_NAME()` را با نام Reader می‌سنجد. `EXECUTE AS` مقدار `ORIGINAL_LOGIN()` را عوض نمی‌کند. چک تکمیلی علاوه بر شش مجوز بررسی‌شده، `TAKE OWNERSHIP` و `IMPERSONATE` را نیز بررسی می‌کند. [چک تکمیلی](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql/client.py:534>)

## اسکریپت و ریستارت

[fix-reader-scope-20261110.sql](<C:/Lunatech/review_out/fix-reader-scope-20261110.sql>) با `@Apply=0` پیش‌نمایش می‌دهد. در حالت اعمالِ مالک، فقط چهار SELECT کامل گزارش‌شده روی ویوهای `Incident`، `Opportunity`، `Invoice` و `Lead` را در صورت وجود پس می‌گیرد و ۱۵ ستون مستند `Incident` را در یک تراکنش برمی‌گرداند. هشت GRANT قدیمی، Baseها، `VIEW DEFINITION` و `AnnotationBase` دست‌نخورده می‌مانند. مقایسهٔ انتهایی تمام منابع و مجوزهای مستقیم خارج از کاتالوگ را گزارش می‌کند. اجرای اسکریپت برای بازگرداندن سیاست ستونی است و رفع خطای سرویس را اثبات نمی‌کند.

برای این اتصال مردود **ریستارت لازم نیست**. کانکشن مردود در حافظه نگه داشته نمی‌شود و درخواست بعدی دوباره مجوزها را می‌سنجد. اسکریپت اجرا نشد و Git تمیز بود. [مسیر اتصال](<C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/sql_agent/owner_runtime.py:45>)
