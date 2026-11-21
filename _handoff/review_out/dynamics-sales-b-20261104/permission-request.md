# مجوزهای باقی‌مانده — مشاهده 2026-11-05

حساب lunatech_local_reader / LunaGroup_MSCRM با SELECT خواندنی احراز شد؛ هیچ GRANT یا نوشتنی CRM انجام نشد. خطای 229 در SELECT TOP0 ثابت می‌کند ستون حداقلی منابع زیر مجاز نیست. تنها قابلیت وابسته BLOCKED است.

| منبع | ستون‌های موردنیاز از schema موجود | دلیل | شاهد |
|---|---|---|---|
| dbo.ActivityPointerBase | ActivityId, MessageId, InReplyTo, Sender, ToRecipients, EmailSender | جزئیات اختصاصی ایمیل؛ شرح محدود ActivityPointerBase اکنون فقط در ارتباط با رکورد خواندنی است | SQLSTATE42000 / native229 |
| dbo.ActivityPartyBase | ActivityPartyId, ActivityId, PartyId, PartyObjectTypeCode, ParticipationTypeMask, AddressUsed | شناسایی نوع‌دار فرستنده/گیرنده و نقش شرکت‌کننده | SQLSTATE42000 / native229 |
| dbo.UoMBase | UoMId, Name | نام واحد اقلام؛ فعلاً فقط UoMId ثبت‌شده | SQLSTATE42000 / native229 |
| dbo.OpportunityBase | OriginatingLeadId | مسیر معکوس سرنخ به فرصت؛ lookup تهی اثبات نبود همه فرصت‌ها نیست | effective column SELECT0 |
| dbo.OpportunityBase | CustomerIdType | فیلتر نوع‌دار مشتری فرصت | effective column SELECT0 |

SystemUser/team ObjectTypeCode همچنان به شاهد metadata معتبر نیاز دارد؛ نام/ساختار یک منبع جدید برای GRANT حدس زده نشده است.
برچسب وضعیت: خواندن فعلی StringMapBase انجام شد (211 ردیف metadata برای 11 نوع). entity/attribute/زبان جدا هستند؛ کد فاقد برچسب معتبر خام نمایش داده می‌شود. قرارداد UTC از datetime بودن ستون استنباط نشده است.
Base SELECT معادل ACL رکورد/فیلد Dynamics نیست؛ فقط پایلوت مالک. رضایت ابر وجود دارد؛ اختیار سازمانی/نگهداری بدون شاهد احرازشده نامیده نشده‌اند.

---
## گزارش تاریخی (جایگزین‌شده در موارد تعارض)
# درخواست تجمیع‌شده دقیق — بدون افزایش خودکار دسترسی

حساب اجرایی lunatech_local_reader و DB=LunaGroup_MSCRM با بررسی خواندنی احراز شدند (permission-probe.json). برنامه از اعتبار ادمین برای تست استفاده نکرد. منابع فروش جدید و ستون‌های انتخابی در startup نیز preflight شدند. Base SELECT معادل ACL کاربران Dynamics نیست؛ فقط پایلوت مالک.

| مورد | شاهد فعلی | نیاز و دلیل |
|---|---|---|
| dbo.OpportunityBase.OriginatingLeadId | schema uniqueidentifier؛ effective SELECT=0 | مجوز SELECT این ستون برای بررسی فرصت‌های مرتبط از سمت سرنخ؛ نبود lookup رو‌به‌جلو اثبات نبود همه فرصت‌ها نیست |
| dbo.OpportunityBase.CustomerIdType | schema int؛ effective SELECT=0 | SELECT برای فیلتر نوع‌دار مشتری فرصت، جلوگیری از اتصال polymorphic نامعتبر |
| SystemUser/team discriminator metadata | نگاشت احرازشده در catalog موجود نیست؛ probe metadata با ProgrammingError شکست خورد | شاهد metadata معتبر entity/type-code و رابطه OwnerIdType لازم است؛ علت خطا نامعلوم، GRANT حدسی درخواست نشده |
| UoM نام واحد | UoMBase در probe قابل مشاهده نبود | اختیاری: تنها در صورت نیاز نمایش نام، ابتدا schema/منبع واقعی/ستون کلید و نام و مجوز موجود احراز شود؛ فعلاً UoMId خام |
| Quote StatusCode=5 labels | تعارض برچسب‌های فارسی | entity، attribute و language/layer معتبر مشخص شود؛ تا آن زمان کد خام + هشدار |

هیچ GRANT، نقش جدید یا اتصال ادمین انجام نشد. موارد بالا مجوز آزمایش خودسرانه نیستند. شاخص پاسخ‌دادن نیازمند منبع رخداد معتبر است و با مالکیت یا ایجاد یادداشت جایگزین نمی‌شود.
رضایت مالک برای ابر ثبت است؛ اختیار سازمانی و مقصد/نگهداری بدون شاهد احرازشده نامیده نشده‌اند. کلید قبلی به تصمیم مالک لغو نشده و ریسک افشا باز است.
