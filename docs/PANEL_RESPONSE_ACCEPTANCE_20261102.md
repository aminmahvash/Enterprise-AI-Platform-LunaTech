# رفع پاسخ‌گویی پنل — پذیرش ۲۰۲۶-۱۱-۰۲

سه شکست اصلی در HTTP واقعی اصلاح و با مرجع مستقل تطبیق شدند. پذیرش کامل فروش و مرورگر هنوز باز است. کد اجراشده `61f6bf5` روی branch `codex/sales-ticket-stage2` است. ثبت مجوز، hash، budget و launcher در این مأموریت تغییر نکردند؛ هیچ pending فعال نشد.

## علت و اصلاح

| شکست | علت احرازشده در کد/بازتولید | اصلاح محدود |
|---|---|---|
| فهرست مشتریان فعال | Account با ستون‌ها و OptionSet مجاز در snapshot بود، ولی schema تفسیر و سه gate معنایی آن را صرفاً dependency می‌دیدند | فهرست محدود مستقل Account با همان ستون‌ها، predicate وضعیت و compiler/validator موجود؛ سایر موجودیت‌ها و count مستقل Account معاف نشدند |
| آخرین تیکت | واژهٔ «آخرین» در payload ناشناخته بود؛ proposal مدل می‌توانست سؤال کامل و حد/ترتیب آن را جایگزین کند | latest token و حفظ قرارداد کامل parser؛ TOP 1، CreatedOn DESC و IncidentId DESC؛ پاسخ صریحاً در دامنهٔ مجاز است |
| نقش سپس نام کامل | نام خامِ پاسخ قبل از تکمیل pending وارد coordinator می‌شد؛ clarification عمومی pending را پاک می‌کرد | استخراج منطق مشترک `_semantic_continuation` و اجرای آن پیش از admission؛ همان درخواست شمارش، نام، نقش، TTL، نسخه و نشست حفظ می‌شوند |

گزینه‌های نام، در API وجود داشتند و در UI مصنوعی پس از SSE حفظ شدند؛ ناپدیدبودن دکمه در مرورگر گزارش‌شده جداگانه تأیید نشد. اکنون نام‌ها در متن نیز با سقف سه گزینه نمایش داده می‌شوند. جست‌وجوی گزینه فقط OwnerId/OwnerIdName تیکت‌های قابل دسترس را می‌خواند؛ نوع مالک کاربر/تیم حدس زده نمی‌شود و JOIN تازه‌ای ایجاد نشده است. انتخاب یا اصلاح نام، lookup دقیق و اثبات یکتایی ID را دوباره طی می‌کند؛ نام ناموجود یا چندتطبیقی به count دلخواه تبدیل نمی‌شود.

مدل همچنان وارد مسیر مشترک می‌شود. خروجی آن اجازهٔ SQL یا حذف شروطِ قرارداد قطعی نیست؛ خطای provider و خروجی نامعتبر پیش از SQL متوقف می‌شوند. UI، generation_failed/timeout/execution_failed را خطا می‌داند، نه موفقیت یا ابهام سؤال. diagnostics پالایش‌شدهٔ stage/code/reason/request ID در همان metrics.jsonl ثبت می‌شوند؛ نام، گزینه، SQL، رکورد و payload ذخیره نمی‌شوند.

## شاهد نسخه و مجوز

در شروع: HEAD=`4a38a82`، فقط scope-comparison با تفاوت پایان‌خط و scratch قبلی موجود بود؛ staged و عملیات ناتمام Git نبود. سرویس PID 5716 همان launcher مالک بود. نسبت آن به HEAD از زمان شروع/فایل‌ها استنباط شد؛ attestation داخل فرایند قدیمی وجود نداشت. trace موجود مربوط به ۳۰ اکتبر بود و شاهد سه خطای امروز محسوب نشد؛ خروجی پالایش‌شده پیش از تغییر و restart در `initial-status.json` محفوظ است. بازتولید آفلاین هر سه شکست ابتدا قرمز بود.

مجوز واقعی: **2026-11-02 09:51:07.471448 تا 13:51:07.471448 UTC**؛ تهران **۱۳:۲۱:۰۷ تا ۱۷:۲۱:۰۷ همان روز**. پیش از restart و پس از پذیرش، scope و review دقیقاً برابر مجوز بودند. تغییر صرف این کدها اعتبار مجوز را باطل نکرد؛ owner.bin، مکانیزم ENROLL، hash و ledger و deadline تغییر نکردند. سرویس قدیمی پس از احراز فرایند متوقف شد و launcher موجود، با همان grant و یک اتصال تازهٔ readonly، نسخهٔ جدید را بالا آورد. SQL reference و HTTP از همان client بودجه‌دار استفاده کردند؛ برای ورود عادی تازه، فقط HTTP app/session عوض شد و اتصال SQL حفظ شد.

## پذیرش واقعی

| سناریو | انتظار | مشاهدهٔ پالایش‌شده | مرجع | نتیجه |
|---|---|---|---|---|
| نام کوتاه → مالک → نام کامل | حفظ درخواست و گزینه، سپس count دقیق | SSE: نقش دقیق، یک گزینه در meta و متن، count موفق؛ normal با نام کامل همان count را داد | COUNT_BIG(*) با همان OwnerId ثبت‌شده؛ بدون JOIN | **PASS محدود**؛ زنجیرهٔ کامل normal فقط مصنوعی آزموده شد |
| آخرین تیکت | یک رکورد قابل دسترس با ترتیب قطعی | normal و SSE برابر؛ stream یک done داشت | SELECT TOP 1 مستقل، CreatedOn/IncidentId نزولی | **PASS** |
| مشتریان فعال | صفحهٔ محدود مشتری حقوقی با وضعیت معتبر | normal و SSE برابر؛ پاسخ سقف را مشخص کرد | SELECT TOP 10 مستقل Account با StateCode bindشده و ترتیب یکسان | **PASS** |
| کل فرصت/سرنخ و وضعیت‌های منتخب | count دقیق و مقایسه با گروه‌های مرجع | queryهای مرجع readonly اجرا شدند؛ نخستین سؤال محصول درباره فرصت، پیش از SQL با OPENAI_QUOTA متوقف شد | دو GROUP BY مستقل در scope یکسان | **FAIL پذیرش / BLOCKED ادامه**؛ Groq HTTP 429، محدودیت نرخ یا سهمیه |
| مشتری → فهرست → بازها → sort → row:2 → note | مرجع و current صحیح | در fixture normal/SSE سبز؛ این اجرای زنده انجام نشد | آزمون‌های state/SQL موجود | **BLOCKED بودجهٔ پذیرش کامل** |
| browser: ارسال/گزینه/پاسخ/پایان stream | مشاهدهٔ UI احرازهویت‌شده | launcher مرورگر مالک را باز کرد؛ ابزار فقط IAB و MCP Apps را می‌بیند، نه پروفایلِ دارای نشست مالک | تست ۲۱ مورد UI؛ جایگزین browser نیست | **NOT RUN** |

هشت پاسخ واقعی از Groq/openai/gpt-oss-120b دریافت شد؛ یک درخواست با HTTP 429 رد شد. کد OPENAI_QUOTA نام adapter است، نه تغییر provider به OpenAI. این شاهد، خرابی کلید یا پایان قطعی اعتبار مصرف را اثبات نمی‌کند؛ retry کورکورانه، تعویض provider/model یا bypass مدل انجام نشد. سه اصلاح اصلی پیش از آن با نتیجهٔ واقعی پذیرفته شدند؛ دریافت پاسخ مدل به‌تنهایی مبنای PASS نبود.

بودجهٔ شروع: ۱۵ خودکار، صفر مالک. برآورد اولیهٔ پذیرش ۳۲ بود؛ با افزودن تطبیق جاری StringMap به ۳۳ رسید. مشاهده: ۲۹ ارسال جدید و جمع **۴۴**؛ preflight=۲۶، lookup=۲، metadata=۱، product=۱۰، reference=۵، SQL ناموفق=۰. مجموع audit بومی با ledger برابر است. باقی‌مانده در `2026-11-02T10:58:13Z`: **۶ خودکار و ۱۰ محفوظ مالک**. خطای ۴۲۹ هیچ SQL نفرستاد. labels مربوط به Account StateCode، Opportunity StatusCode و Lead StateCode با StringMap همین سازمان و زبان ۱۰۶۵ تطبیق داده شدند. تمام SQLها، از جمله preflight و reference، از ledger و timeout حداکثر ۱۵ ثانیه عبور کردند.

## وضعیت منابع؛ شاهد schema از کاتالوگ موجود

پیوست نهاییِ قبلی ۱۸ مورد مستقل داشت؛ عدد ۱۶ در متن قبلی سه مورد آخر را در یک ردیف جمع کرده بود. این گزارش همان فهرست صریح ۱۸تایی را حفظ می‌کند و از پیوست ناقص فهرست تازه‌ای حدس نمی‌زند. «SELECT ستون مصوب» به معنی همهٔ ستون‌های شیء یا ACL عمومی Dynamics نیست. API coverage صرفاً موجودی metadata است؛ ستون شاهد runtime زیر جداست.

| موجودیت dbo | شاهد schema | دسترسی / کاتالوگ | عملیات و شاهد runtime | کمبود |
|---|---|---|---|---|
| Incident | VIEW، metadata ذخیره‌شده | ستون‌های مصوب، preflight موفق؛ منتخب | count مالک و latest در HTTP؛ context/note مصنوعی | ACL عمومی Dynamics ادعا نمی‌شود |
| OpportunityBase | USER_TABLE، metadata | ستون‌های مصوب؛ منتخب | count محدود در service مصنوعی؛ مرجع live | محصول live با ۴۲۹ مسدود |
| LeadBase | USER_TABLE، metadata | ستون‌های مصوب؛ منتخب | count محدود مصنوعی؛ مرجع live | ادامهٔ محصول live مسدود |
| Account | VIEW، metadata و State OptionSet | ستون‌های مصوب؛ منتخب | active-list و lookup در HTTP/SQL | فقط صفحهٔ محدود مشتری حقوقی |
| Contact | VIEW، metadata | ستون‌های مصوب؛ وابستگی | قرارداد/validator مصنوعی | عملیات مستقل در این اصلاح فعال نشد |
| AnnotationBase | USER_TABLE، PK/نوع/زمان metadata | ستون‌های مصوب؛ ابزار current | پنج ستون، tie/null/attachment مصنوعی | note زندهٔ این دور انجام نشد؛ DocumentBody ممنوع |
| ActivityPointerBase | USER_TABLE، metadata | audit ستون‌های پایه در preflight؛ خارج snapshot | query داده در owner غیرفعال | ضرورتی برای سه اصلاح اثبات نشد |
| SystemUser | VIEW، metadata | ستون‌های مصوب؛ وابستگی | validator؛ resolver جدید از Incident می‌خواند | نوع مالک از اسم یا ID حدس زده نمی‌شود |
| StringMapBase | USER_TABLE، metadata | ستون‌های مصوب؛ منتخب | query جاری entity/field/value/language | سایر نگاشت‌ها تازه بررسی نشدند |
| QuoteBase | USER_TABLE، metadata | pending؛ دسترسی جاری احرازنشده | metadata-only؛ query غیرفعال | این مأموریت probe/فعال‌سازی نکرد |
| QuoteDetailBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | همان محدودیت |
| SalesOrderBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | همان محدودیت |
| SalesOrderDetailBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | همان محدودیت |
| InvoiceBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | معیار مالی/ارز unknown / تصمیم مالک |
| InvoiceDetailBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | query/تجمیع اجرایی فعال نیست |
| OpportunityProductBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | JOIN اجرایی تازه نیست |
| ProductBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | فعال‌سازی یا GRANT فرض نشده |
| TransactionCurrencyBase | USER_TABLE، metadata | pending؛ احرازنشده | metadata-only | ارز پایه/تعریف مالی نامعلوم |

## تست، تحویل و باقی‌مانده

۱۰۶ تست بک‌اند مرتبط در ۱۰ فایل، ۲۱ تست UI و یک سناریوی پذیرش با ۲۰ خواندن مصنوعی سبزند؛ bootstrap موجود Python 3.12، SQL/network/provider واقعی و .env را در گیت مسدود کرد و denied={} بود. assertها شامل SQL، params، state، reference، گزینه، failure و isolation هستند. build معمول Vite موفق بود. مجموعهٔ موجود ۲۵ سؤال طلایی اجرا شد؛ تأیید کسب‌وکار آن‌ها همچنان pending_owner_approval است. تست کامل مخزن یا پایان هفتهٔ اول ادعا نمی‌شود.

RAG در این مسیر مالک فراخوانی نشد؛ factory retrieval مالک خارج از scope است. کنترل ACL رکوردی و sync حذف در RAG عمومی مخزن در این دور احراز نشد و موازی‌سازی یا حذف کنترل انجام نشد. سیاست محدودتر موجود، نام/ID/رکورد/history و repair خام را به مدل نمی‌فرستد؛ متن CRM دستور تلقی نمی‌شود. پاسخ‌های SQL واقعی و برداشت/توصیهٔ مدل یکی معرفی نمی‌شوند.

شواهد پالایش‌شده خارج Git: `C:\Lunatech\review_out\dynamics-panel-fixes-20261102` شامل `initial-status.json`، `pre-live.json`، `live-results.json`، `source-stamp.json`، `closeout.json` و `ui-tests.log`؛ گیت‌ها در `dynamics-mvp-20261102/panel-final-v3` و `panel-live-scenario-v4` هستند. SQL/params واقعی فقط به شکل پالایش‌شده ثبت شدند؛ هیچ نام، ID رکورد، متن یادداشت، token یا DSN واقعی ذخیره نشد.

در آخرین بررسی readiness واقعی **true** و URL برابر **http://127.0.0.1:18001** بود. روشن بودن UI بعد از اتمام quota/مهلت اجازهٔ SQL نیست. expiry/budget در مرز ارسال برقرارند؛ شاهد انقضا آزمون موجود است، نه مشاهدهٔ انقضای واقعی این پنجره.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| سه شکست اصلی، HTTP normal/SSE و مرجع مستقل | پذیرش زندهٔ فروش | Groq 429 | بررسی وضعیت نرخ/سهمیهٔ provider؛ بدون تعویض خودکار مدل یا کلید |
| UI مصنوعی و نمایش متنی گزینه | آزمون مرورگر احرازهویت‌شده | ابزار به پروفایل مالک متصل نیست | بررسی در همان مرورگر مالک؛ API به browser PASS تبدیل نشد |
| رگرسیون کامل برش Context/note | زنجیرهٔ اضافی زنده و تمام GQ | بودجهٔ محدود؛ تأیید کسب‌وکار باز | پذیرش بعدی در پنجره/بودجهٔ مجاز؛ بدون تمدید یا افزایش خودکار |
