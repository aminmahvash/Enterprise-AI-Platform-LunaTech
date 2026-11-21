# آمار تجمیعی دموی فروش (فقط‌خواندنی، بدون PII)

## ۱) تعداد رکورد و بازهٔ CreatedOn — شش موجودیت
- **Quote** (فیزیکی: `QuoteBase`): تعداد=32؛ قدیمی‌ترین CreatedOn=2023-02-09T08:58:20؛ جدیدترین CreatedOn=2025-12-30T09:15:57
- **SalesOrder** (فیزیکی: `SalesOrderBase`): تعداد=15؛ قدیمی‌ترین CreatedOn=2023-02-09T12:26:57؛ جدیدترین CreatedOn=2025-09-07T08:14:47
- **Invoice** (فیزیکی: `InvoiceBase`): تعداد=16؛ قدیمی‌ترین CreatedOn=2023-02-06T06:39:10؛ جدیدترین CreatedOn=2025-09-07T08:14:51
- **QuoteDetail** (فیزیکی: `QuoteDetailBase`): تعداد=76؛ قدیمی‌ترین CreatedOn=2023-02-09T08:58:20؛ جدیدترین CreatedOn=2025-12-30T09:18:39
- **SalesOrderDetail** (فیزیکی: `SalesOrderDetailBase`): تعداد=21؛ قدیمی‌ترین CreatedOn=2023-02-09T12:27:02؛ جدیدترین CreatedOn=2025-09-07T08:14:48
- **InvoiceDetail** (فیزیکی: `InvoiceDetailBase`): تعداد=21؛ قدیمی‌ترین CreatedOn=2023-02-06T06:39:16؛ جدیدترین CreatedOn=2025-09-07T08:14:51

## ۲) سه موجودیت سربرگ
### Quote
  - statecode=0 عنوان=Draft → تعداد=8
  - statecode=1 عنوان=Active → تعداد=4
  - statecode=2 عنوان=Won → تعداد=14
  - statecode=3 عنوان=Closed → تعداد=6
- ارز متمایز=1؛ بدون ارز=0
- بدون مشتری=0
- سند بدون قلم=1
### SalesOrder
  - statecode=0 عنوان=Active → تعداد=4
  - statecode=3 عنوان=Fulfilled → تعداد=11
- ارز متمایز=1؛ بدون ارز=0
- بدون مشتری=0
- سند بدون قلم=0
### Invoice
  - statecode=0 عنوان=Active → تعداد=7
  - statecode=2 عنوان=Paid → تعداد=9
- ارز متمایز=1؛ بدون ارز=0
- بدون مشتری=0
- سند بدون قلم=0

## ۳) پرسش‌های جانبی
- نسخهٔ Dynamics: 9.1.9.30 — جدول BuildVersion همین دیتابیس
- خاستگی اسناد: هیچ ستون نشانهٔ یکپارچگی/ERP روی سه جدول سربرگ پیدا نشد — این سه موجودیت جزو موجودیت‌های استاندارد خود Dynamics هستند و احتمال تولید داخلی CRM بالاست
- اطمینان استنتاج: محتمل تولید داخلی CRM؛ تأیید قطعی نیازمند بررسی رکوردهای PluginType/Integration Solution در خود CRM است (خارج از دامنهٔ این login فقط‌خواندنی)
- دامنهٔ آمار: کل سازمان در سطح همین دیتابیس: کوئری‌ها روی جدول‌های Base مستقیم و بدون هیچ فیلتر مالکیت/کاربر اجرا شده‌اند، پس آمار به دسترسی حساب اجراکننده محدود نیست — مگر اینکه خود login دید سطح‌ردیفی (RLS/دید شخصی‌سازی‌شده) داشته باشد که تأیید آن خارج از دامنهٔ این بررسی فقط‌خواندنی است
- مسیر خواندن: SqlClient.exec_readonly (validate_select فقط SELECT + ApplicationIntent=ReadOnly؛ timeout=25s؛ row-cap=200؛ فاصلهٔ 0.4s بین کوئری‌ها)
- نام‌های موجودیت: نام منطقی = نام استاندارد موجودیت Dynamics (quote، salesorder، invoice و …)؛ نام‌های فیزیکی از INFORMATION_SCHEMA همین نصب استخراج شد (کاتالوگ schema_catalog.json شش موجودیت فروش را ندارد)
- ObjectTypeCode (از EntityView): Quote=1084, SalesOrder=1088, Invoice=1090, QuoteDetail=1085, SalesOrderDetail=1089, InvoiceDetail=1091