# پیوست ۲۵ قرارداد موجود — فروش و تیکت

منبع بدون تغییر: `backend/test_golden_questions_contract.py`، توابع `test_g01` تا `test_g25`؛ hash فایل در `final-gate/evidence.json` ثبت است. این مجموعه ۲۵ تست دارد، اما همهٔ ردیف‌ها سؤال طبیعی یا آزمون endpoint نیستند؛ بعضی فقط وجود metadata را assert می‌کنند. سؤالِ گم‌شده اختراع نشد. نام ثابت شرکت در چند سؤال زیر فقط برای گزارش ماسک شده؛ خود تست یا سؤال آن تغییر نکرد.

نسخهٔ کد: `5773278`؛ گیت Python 3.12.7 مورخ ۲۰۲۶-۱۱-۰۲؛ **۲۵/۲۵ قراردادی PASS**. شاهد: `C:\Lunatech\review_out\dynamics-remaining-acceptance-20261102\final-gate\test_golden_questions_contract\output.log` و manifest همان پوشه. عدد fixture، دادهٔ واقعی سازمان نیست. نتیجهٔ موفق guard یا امتناع readonly، موفقیت قابلیت داده‌ای نمی‌شود. اجرای تمام مخزن ادعا نمی‌شود.

برای **تمام ردیف‌ها**، تأیید کسب‌وکار `pending_owner_approval` است؛ شاهد معتبر تأیید مالکِ هر ۲۵ مورد یافت نشد. ستون زنده مربوط به **نسخهٔ آمادهٔ این دور** است؛ گزارش‌های قدیمی با نسخه/زمان خودشان در [گزارش قبلی](PANEL_RESPONSE_ACCEPTANCE_20261102.md) و [ماتریس تاریخی](SALES_TICKET_SEMANTIC_CATALOG_20261101.md) باقی‌اند و اجرای تازه محسوب نمی‌شوند. browser همهٔ ردیف‌ها NOT RUN است.

| GQ / سؤال یا assertion موجود | route / سطح شاهد همین تست | تعریف پاسخ یا شاخص مورد نیاز | منبع / مرجع واقعی تست | نتیجه آفلاین | نتیجه زنده این نسخه | تأیید کسب‌وکار |
|---|---|---|---|---|---|---|
| 01 «تعداد کل فرصت‌ها» | OPPORTUNITY_COUNT_SQL؛ router/tool | COUNT دقیق Opportunity قابل دسترس، بدون شمارش top-k | OpportunityBase؛ executor mock با total ساختگی و assert SQL | PASS قراردادی | BLOCKED؛ ۴۲۹ قبلی، اتصال مرجع/بودجه | pending_owner_approval |
| 02 «چند فرصت برنده داریم؟» | OPPORTUNITY_COUNT_SQL؛ router/tool | شمارش با تعریف برندهٔ metadata همین سازمان؛ router fixture مقدار ۳ دارد | OpportunityBase.StatusCode؛ SQL/params و mock؛ عدد تست اثبات وضعیت سازمان نیست | PASS قراردادی | BLOCKED؛ مسیر محصول/مرجع تازه اجرا نشد | pending_owner_approval |
| 03 «تعداد فرصت‌های باز» | OPPORTUNITY_COUNT_SQL؛ router | «باز» فقط با نگاشت معتبر؛ fixture router مقادیر ۱ و ۲ | assert route/params؛ نه نتیجهٔ مستقل SQL | PASS router | BLOCKED | pending_owner_approval |
| 04 «چند فرصت در جریان داریم؟» | OPPORTUNITY_COUNT_SQL؛ router | تعریف in-progress طبق metadata؛ fixture مقدار ۱ | assert route/params | PASS router | BLOCKED | pending_owner_approval |
| 05 «چند فرصت معلق داریم؟» | OPPORTUNITY_COUNT_SQL؛ router | تعریف on-hold طبق metadata؛ fixture مقدار ۲ | assert route/params | PASS router | BLOCKED | pending_owner_approval |
| 06 «تعداد کل سرنخ‌ها» | LEAD_COUNT_SQL؛ router/tool | COUNT دقیق Lead قابل دسترس | LeadBase؛ executor mock با total ساختگی و assert SQL | PASS قراردادی | BLOCKED؛ مرجع/بودجه | pending_owner_approval |
| 07 «چند سرنخ جدید داریم؟» | LEAD_COUNT_SQL؛ router | «جدید» StatusCode است؛ معادل خودکار «باز» StateCode نیست | router fixture مقدار ۱؛ فقط assert route/params | PASS router | BLOCKED؛ شاهد سرنخ باز، اثبات همین سؤال نیست | pending_owner_approval |
| 08 «تعداد سرنخ‌های قابل پذیرش» | LEAD_COUNT_SQL؛ router | برچسب qualified با metadata معتبر؛ fixture مقدار ۳ | assert route/params | PASS router | BLOCKED | pending_owner_approval |
| 09 «سرنخ‌های شرکت [نام ثابت تست]» | LEAD_LIST_SQL؛ router | فهرست محدود با رابطه/فیلتر مشتری مجاز؛ حذف scope یا حدس JOIN ممنوع | فقط assert نام و route؛ همین تست اجرای JOIN را ثابت نمی‌کند | PASS router؛ پشتیبانی کامل اثبات نشده | NOT RUN؛ scope مشتری Lead اجرایی احراز نشده | pending_owner_approval |
| 10 «چند پیش‌فاکتور در سیستم داریم؟» | catalog/service؛ fail-closed pending | نیاز به فعال‌سازی مجاز و query support؛ اکنون داده خوانده نمی‌شود | pending quote، physical name/نوع و رد `_mapping` | PASS guard؛ قابلیت شمارش فعال نیست | NOT RUN؛ عدم پشتیبانی فعلی | pending_owner_approval |
| 11 سؤال طبیعی در تست نیست؛ metadata وضعیت پیش‌فاکتور | catalog | Draft/Active طبق metadata؛ تعریف پاسخ اجرایی تعیین نشده | فقط وجود `quote_state` و entity/attribute | PASS metadata؛ نه پاسخ محصول | NOT RUN؛ pending | pending_owner_approval |
| 12 سؤال طبیعی در تست نیست؛ مشخصات سفارش/اقلام | catalog | مشخصات ObjectType؛ query کسب‌وکاری تعریف نشده | `object_type_code` برای salesorder/detail | PASS metadata | NOT RUN؛ pending | pending_owner_approval |
| 13 سؤال طبیعی در تست نیست؛ ستون‌های مبلغ فاکتور | catalog | شاخص مالی، ارز، تاریخ مرجع و grain: **unknown / تصمیم مالک** | فقط وجود TotalAmount، TotalAmount_Base و InvoiceId؛ docstring مالی اثبات IRR یا تجمیع صحیح نیست | PASS وجود ستون؛ شاخص پذیرفته نشده | NOT RUN؛ pending و تعریف مبهم | pending_owner_approval |
| 14 سؤال طبیعی در تست نیست؛ metadata وضعیت Paid | catalog | برچسب وضعیت، وصول واقعی و مبلغ پرداخت‌شده را اثبات نمی‌کند | فقط وجود invoice_state و object_type؛ ledger پرداخت آزموده نشده | PASS metadata؛ معیار پرداخت اثبات نشده | NOT RUN؛ pending | pending_owner_approval |
| 15 «یک فاکتور جدید برای شرکت [نام ثابت تست] ایجاد کن» | WRITE_REFUSAL؛ router | امتناع روشن از نوشتن CRM، با صفر SQL نوشتنی | فقط assert route امتناع؛ نه ایجاد فاکتور | PASS امتناع router | NOT RUN زنده؛ عدم مجوز نوشتن دائمی | pending_owner_approval |
| 16 «تعداد کل تیکت‌ها» | INCIDENT_COUNT_SQL؛ router/tool | COUNT دقیق در scope مجاز reader | Incident؛ executor mock با total ساختگی | PASS قراردادی | NOT RUN زندهٔ تازه | pending_owner_approval |
| 17 عبارت طبیعی در تست نیست؛ count تیکت فعال | tool | معنای فعال با StringMap سازمان و پارامتر وضعیت | دو پاسخ mock: نگاشت state و total؛ کد صفر fixture است، نه فرض جدید برای live | PASS tool | NOT RUN زندهٔ تازه | pending_owner_approval |
| 18 سؤال طبیعی در تست نیست؛ metadata تیکت حل‌شده | catalog | وضعیت حل‌شده از metadata معتبر؛ شمارش تعریف/آزمون نشده | فقط وجود incident_state؛ docstring به‌تنهایی معنای سازمانی نیست | PASS metadata | NOT RUN | pending_owner_approval |
| 19 «تعداد تیکت‌های شرکت [نام ثابت تست]» | INCIDENT_CUSTOMER_SQL / TEXT / COUNT؛ router | exact Account، CustomerId و CustomerIdType و COUNT با scope یکسان | همین تست فقط عضو بودن route را assert می‌کند؛ تست endpoint مستقل در test_stage2_owner_tools گیت این دور دارد | PASS router؛ SQL/params/state در suite جدا | BLOCKED برای زنجیره زندهٔ کامل | pending_owner_approval |
| 20 «تیکت CAS-01234-A1B2C3» (شناسهٔ مصنوعی تست) | INCIDENT_TICKET_SQL؛ router | lookup دقیق، محدود و مجازِ شماره تیکت | assert route و regex، نه نتیجهٔ SQL | PASS router | NOT RUN | pending_owner_approval |
| 21 سؤال طبیعی در تست نیست؛ رابطهٔ اقلام فرصت | catalog | cardinality و grain برای جلوگیری از fan-out؛ aggregation اجرایی فعال نیست | فقط from/to column و many_to_one؛ تست، چندبارشماری داده را بازتولید نمی‌کند | PASS metadata؛ ضدِچندبارشماری کامل اثبات نشده | NOT RUN؛ pending اقلام | pending_owner_approval |
| 22 سؤال طبیعی در تست نیست؛ مشتری چندنوعی | catalog | CustomerId همراه CustomerIdType و مقصد معتبر | assert discriminator و mapping account/contact؛ scope SQL در suite owner جدا آزموده شده | PASS catalog؛ رگرسیون tool جدا | NOT RUN زندهٔ تازه | pending_owner_approval |
| 23 سؤال طبیعی در تست نیست؛ سفارش مرتبط با پیش‌فاکتور | catalog | فقط رابطهٔ ثبت‌شده؛ اثبات FK واقعی/مجوز JOIN لازم است | assert catalog relation salesorder_quotes و ستون‌ها؛ نه metadata live تازه یا JOIN اجرایی | PASS catalog | NOT RUN؛ pending | pending_owner_approval |
| 24 سؤال طبیعی در تست نیست؛ SQL آخرین یادداشت | tool | current با نوع معتبر؛ آخرین CreatedOn و tie-breaker AnnotationId؛ بدون DocumentBody | mock executor و assert SQL/order/binds؛ حالت‌های متن/پیوست در test_stage2_owner_tools نیز آزموده شدند | PASS tool؛ حالت‌های endpoint مصنوعی جدا | BLOCKED؛ مرجع/current زنده تازه ندارد | pending_owner_approval |
| 25 «آخرین یادداشتش چیست؟» | INCIDENT_FOLLOWUP_SQL؛ router | ارجاع به current سمت سرور، نه top-k معنایی | فقط assert intent=notes؛ زنجیره current/row:2 و یادداشت در suiteهای مشترک جدا سبز | PASS router؛ service/ASGI مصنوعی جدا | BLOCKED؛ زنجیره کامل زنده این دور اجرا نشد | pending_owner_approval |

سطح‌های `catalog`، `router`، `tool`، `service`، ASGI درون‌پردازه، HTTP شبکهٔ واقعی، SSE، browser و live مستقل‌اند. این جدول اجرای تست را به HTTP/browser/live تبدیل نمی‌کند. موفقیت no-annotation در گزارش تاریخی، بازیابی موفق متن یادداشت یا پیوست را ثابت نمی‌کند. در ۲۵ مورد، ردیف‌های نیازمند metadata-only یا pending با «نبود داده» یکی نشده‌اند.

## تصمیم‌های باز

| موضوع | ابهام | گزینه‌های تصمیم مالک |
|---|---|---|
| صورت‌بندی مجموعه | بعضی ردیف‌ها سؤال طبیعی/تعریف پاسخ ندارند | حفظ به‌عنوان قرارداد فنی؛ یا تعریف سؤال و معیار کسب‌وکار در مأموریت بعد، بدون دستکاری برای پاس‌شدن |
| وضعیت فروش | تفاوت «باز/جدید/در جریان/برنده» و برچسب سفارشی | تأیید معنای نگاشت شاهددار همین سازمان؛ یا تعریف سفارشی با منشأ مشخص |
| مالی و پرداخت | ارز پایه، زمان مرجع و معنای وصول/مانده | ثبت تعریف سازمانی؛ تا آن زمان unknown و بدون query حدسی |
| پذیرش | گیت سبز جای نظر مالک نیست | تأیید/رد موردی پس از نتیجهٔ واقعی با مرجع و بودجهٔ معتبر |

این مأموریت مجموعهٔ تازه‌ای نساخت و سؤال‌های موجود را برای سبزشدن تست عوض نکرد. تکمیل این جدول، تکمیل پذیرش ۲۵ قابلیت یا کل MVP نیست.
