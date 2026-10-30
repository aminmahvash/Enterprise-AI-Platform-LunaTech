# SQL Agent: تداوم گفتگو و کشف زنجیره فروش — ۲۰۲۶-۱۰-۳۰

اصلاح Context و ورود مشترک LLM در کد انجام شده است؛ استخراج رسمی metadata به کاتالوگ موجود اضافه شد. **فعال‌سازی شش موجودیت فروش و پذیرش واقعی فروش انجام نشده‌اند**: نگاشت محیط، مجوز معتبر همان منابع و اتصال رسمی metadata هنوز احراز نشده‌اند. این گزارش تکمیل کل مأموریت یا پذیرش پنل را اعلام نمی‌کند. نتایج تاریخی اسناد دیگر، شاهد اجرای این نسخه نیستند.

| اولویت | وضعیت | خروجی |
|---|---|---|
| ۱ | پیاده‌سازی و آزمون مصنوعی | حفظ فهرست/رکورد در پیام عمومی و خطا، ارجاع و مرتب‌سازی پیگیری، Agent مشترک در runtime مالک |
| ۲ | پیاده‌سازی و آزمون مصنوعی؛ اتصال محیط مسدود | کشف رسمی metadata، پیش‌نویس همان Store، تفکیک مجوز metadata از داده، حفظ معنای سازمانی هنگام refresh |
| ۳ | BLOCKED-security / unverified | فعال‌سازی و آزمون واقعی quote/quotedetail/salesorder/salesorderdetail/invoice/invoicedetail |
| ۴ | تهیه‌شده، بدون فعال‌سازی | فهرست محدود و اولویت‌دار تصمیم مدیرعامل در سند پیوست |

## مبنا، اختیار و کار هم‌زمان

- BASE_COMMIT=`2197dab`، شاخه `feature/crm-user-panel`، index ابتدا خالی بود. موجودی چت‌ها فقط همین چت را active و چت دیگر همین checkout را idle نشان داد؛ این snapshot تضمین نبود نویسنده بیرونی نیست.
- `agent.md`، قواعد ریشه `AGENT_HANDOFF.md`، checkpoint انتهای `docs/AGENT_HANDOFF.md` و گزارش‌های Context/کاتالوگ خوانده شدند. `AGENTS.md` در ریشه و مسیرهای والد و فایل‌های backend بررسی‌شده پیدا نشد.
- تغییرات قبلی `NOTES_phase3.md`، `resolve_output.txt` و `routing_output.txt` و فایل untracked `docs/AGENT_HANDOFF.md` متعلق به این دور نیستند و stage نمی‌شوند. baseline hash و فهرست untracked در `artifacts/sql-agent-sales-20261030/baseline.json` محلی است.
- اجازه فعال‌سازی ۲۰ تا ۳۰ جدول لغو است. فقط شش هسته فروش و وابستگی ضروری، پس از احراز وجود/نگاشت/مجوز قابل بررسی برای فعال‌سازی‌اند. دامنه جدید، زمان یا منابعِ grant قبلی را خودکار تغییر نمی‌دهد.
- آخرین checkpoint قبلی پایان SQL را `2026-10-30T18:58:24.480324Z` ثبت کرده بود. شروع این بررسی پس از آن بود؛ تنظیم امن و credential باز یا تمدید نشدند. **مجوز جاری از محیط دوباره احراز نشده است**؛ SQL/CRM و provider واقعی این دور NOT RUN هستند.
- هیچ سرویس جاری restart نشد؛ نسخه این commitها به فرایند از قبل روشن نسبت داده نمی‌شود. RAG و UI تغییر نکردند.

## احراز محیط و مرز قطعیت

| موضوع | شاهد قابل بررسی | نتیجه و محدودیت |
|---|---|---|
| نوع استقرار | `agent.md` و مستندات استقرار موجود | Dynamics 365 CE On-Premises طبق مستندات؛ شماره build/نسخه جاری زنده احراز نشده |
| connector/dialect | `app/sql/client.py`، `sql_agent/executor.py` و validator | اتصال مستقیم ODBC به SQL Server، parser با `tsql`؛ Web API metadata جایگزین connector داده نیست |
| منابع پایه | `app/schema_catalog.json`، `catalog.get_active_sources` | ۹ منبع با metadata SQL ثبت‌شده؛ JSON پایه بدون تغییر |
| سطح فعال مکالمه | `SemanticCatalogStore.apply` | Incident؛ وابستگی‌های موجود account/contact/systemuser/stringmap، طبق سقف مجوز؛ base-enabled معادل chat-enabled نیست |
| روابط | گراف پایه و `with_approved_contracts` | روابط پایه به‌طور پیش‌فرض pilot-disabled؛ قراردادهای زمان‌دار قبلی می‌توانند یال محدود را فعال کنند؛ هیچ رابطه فروش تازه تأیید نشد |
| normal/SSE | `ChatService._personal_sql_answer` و `_personal_sql_answer_impl` | همان plan، tools، state و ثبت نتیجه؛ stream عمومی adapter قبلی حفظ شده |
| هویت | `SessionStore.check_ownership`، `owner_session` | جداسازی org/user/conversation و cookie محلی؛ این هویت، delegation یا ACL رکوردی Dynamics نیست |
| payload | `OwnerProviderFactory`، `conversational_agent` و `language_interpreter` | پیام داده: token معنایی/خلاصه بدون مقدار و schema مجاز؛ عمومی: پنجره عمومی دارای منشأ؛ نه history مختلط، نتیجه، نام، GUID یا خطای خام |

## علت Context و اصلاح کد

`SessionStore.commit_owner_turn` قبلاً با `source=general_chat` فهرست و رکورد جاری را پاک می‌کرد. همچنین `plan_turn` دامنه داده را به `status/sql_ref` آخرین نوبت وابسته کرده بود؛ خطا می‌توانست مرجع موفق را غیرقابل استفاده کند. حد چهار نوبت روی مرجع فهرست نیز پس از چند سؤال عمومی ارجاع را قطع می‌کرد.

اکنون آخرین دامنه موفق مستقل از نتیجه نوبت ناموفق باقی می‌ماند. پیام عمومی، شمارش موفق، تغییر قالب یا نمایش جزئیات فهرست را حذف نمی‌کند. فهرست موفق تازه مرجع تازه می‌سازد؛ نتیجه خالی نیز مرجع با `row_ids=[]` می‌سازد. نتیجه list جدیدی که شناسه قابل اثبات ندارد، اجازه رجوع به فهرست قدیمی نمی‌دهد. جزئیات `current_record` را روی همان result_id نگه می‌دارد.

ارجاع‌های «این»، «خلاصه‌اش»، «جوابش» و «حلش» به رکورد جاری متصل‌اند. راهنمای حل و متن پاسخ، عمومی و صریحاً فاقد تشخیص علت اختصاصی است؛ شرح CRM برای تولید توصیه به مدل خارجی ارسال نمی‌شود. پاسخ اختصاصیِ مبتنی بر محتوای حساس، خارج از payload تأییدشده فعلی است.

مرجع فهرست با پیام عمومی بعد از چهار نوبت حذف نمی‌شود؛ **TTL مطلق ۹۰۰ ثانیه، نسخه کاتالوگ، شناسه یکتا و بازخوانی مقید به ID همچنان برقرارند**. دامنه query موفق نیز timestamp/limit/order/truncation/pagination موجود را نگه می‌دارد؛ این تغییر pagination تازه‌ای پیاده نمی‌کند. pending قبلی و پنجره عمومی همچنان TTL و کنترل منشأ خود را دارند. CAS نوبت مانع commit پاسخ دیررس است؛ تغییر نوبت در مدت تفسیر مدل پیش از ابزار نیز متوقف می‌شود.

## مسیر Agent مشترک و حدود آن

در `owner_runtime.create`، `OwnerProviderFactory(..., conversational=True)` ثابت است و ورودی client نمی‌تواند آن را خاموش کند. `_personal_sql_answer` برای نوبت‌های داده/ارجاع/توضیح محلی/clarify ابتدا `conversational_agent.prepare/admit` را فراخوانی می‌کند. مدل فقط ابزار پیشنهادی محلی را می‌پذیرد یا clarify می‌خواهد؛ نمی‌تواند SQL، منبع، ID، فیلتر یا مجوز تازه بسازد. ابزارهای prepared و formatter در همین مسیر باقی‌اند. نوبت عمومی از همان ورودی مشترک به provider عمومی موجود می‌رود و تماس تفسیر اضافه لازم ندارد.

رد احراز هویت، مالکیت نشست، انقضای مجوز، عملیات نوشتنی و secrets همچنان می‌تواند پیش از هر تماس مدل متوقف شود. این‌ها کنترل دسترسی‌اند. failure طرح مدل، SQL اجرا نمی‌کند و `generation_failed` است؛ به نتیجه خالی یا موفقیت تبدیل نمی‌شود. generation/repair موجود با همان validator و budget قبلی باقی است. snapshot پیش از تفسیر تا اجرای ابزار حمل می‌شود؛ تغییر نسخه کاتالوگ، مجوز یا نوبت نمی‌تواند مجوز query تازه ایجاد کند.

سازنده عمومی Factory برای سازگاری ابزارهای قدیمی پیش‌فرض `conversational=False` دارد؛ **runtime نصب‌شده مالک صریحاً True می‌فرستد**. تست‌های قدیمی ابزارها را ایزوله می‌سنجند و شاهد مسیر تازه نیستند؛ `test_shared_conversational_agent.py` با True، خود مسیر مشترک را در HTTP normal/SSE می‌سنجد. ورودی‌های legacy خارج از runtime مالک و استقرار چندکاربره عمومی در این دور یکپارچه‌سازی جامع نشده‌اند.

## استخراج رسمی metadata در همان محصول

`dynamics_metadata.DynamicsMetadataReader` برای Web API رسمی پشتیبانی‌شده CE/Dataverse، با URL نسخه‌دار صریح و HTTP client از قبل احرازشده ساخته می‌شود. مسیرهای `EntityDefinitions`، `Attributes`، castهای lookup/options/date/money، سه مجموعه روابط و `RetrieveVersion()` تنها مسیرهای GET مجاز آن هستند. نسخه‌های قدیمی بدون Web API سازگار، نیازمند adapter رسمی Organization Service هستند؛ چنین adapterی این دور نوشته یا آزمایش نشده است.

کشف inventory مجوز جداگانه `allow_inventory` می‌خواهد. جزئیات فقط برای `MetadataScope.entities` خوانده می‌شود. زمان مجوز قبل و بعد از HTTP، origin و مسیر pagination، عدم تغییر collection، چرخه/قطع صفحه، تعداد، حجم و deadline بررسی می‌شود. سقف هر عملیات ۳۰ ثانیه/۱۰۰ درخواست، هر صفحه حداکثر ۴MB و پیش‌فرض ۳۰ صفحه/۱۵۰۰۰ آیتم است؛ پاسخ ناقص منتشر نمی‌شود. transport، redirect را دنبال نمی‌کند و فقط GET دارد. خطای خام/credential چاپ نمی‌شود.

کاتالوگ پیش‌نویس شامل نام منطقی/SchemaName/EntitySetName، labels زبان‌ها، PK/display، نوع/readability، lookup targets، گزینه‌ها، رفتار تاریخ، precision و مبنای پول، SourceType محاسباتی/rollup، حساسیت و منشأ/version/time است. مواردی مانند nullable SQL، قابلیت فیلتر/تجمیع، ارز و فیلد متناظر فیزیکی بدون شاهد مستقل `unconfirmed` یا خالی می‌مانند. IsValidForRead به معنی مجوز رکوردی یا ستونی اتصال SQL نیست.

`sql_bindings` باید از شاهد connector مجاز بیاید؛ حتی `quote → quotes` فقط endpoint API است و نگاشت `dbo.Quote` اثبات نمی‌کند. روابط برنامه با MetadataId ثبت می‌شوند؛ وضعیت SQL JOIN مستقل و تا احراز نگاشت/قید نوع `unconfirmed` است. نبود FK رابطه برنامه را حذف نمی‌کند. چندنوعی، واسط N:N، fanout و قاعده distinct/EXISTS جدا ثبت می‌شوند. هیچ JOIN بر اساس شباهت نام ساخته نمی‌شود.

پیش‌نویس‌ها با `SemanticCatalogStore.extract_application_metadata` در **همان Store/CAS/فایل نسخه‌دار** ذخیره می‌شوند. منبع مسدود، مانع استخراج مستقل بقیه انتخاب‌ها نیست. `review_application_semantics` تعاریف متنی با منشأ را در `organizational_semantics` جدا نگه می‌دارد؛ refresh آن را حفظ و تغییر/حذف ستون و رابطه را گزارش می‌کند. انتشار پیش‌نویس application_metadata عمداً مسدود است: استخراج نه grant می‌سازد، نه allowlist را گسترش می‌دهد. انتشار/disable/rollback منابع اجرایی قبلی در همان Store حفظ شده است.

**فاصله باقی‌مانده محصول:** اتصال reader در bootstrap فعلی تنظیم نشده؛ تبدیل پیش‌نویس رسمی فروش به منابع اجرایی، انتشار چندموجودیتی و اعتبارسنجی قواعد مالی زنجیره فروش هنوز تکمیل نشده است. API این وضعیت را با خطای کنترل‌شده گزارش می‌کند. صرف وجود adapter و تست مصنوعی، تحویل کامل کشف تا انتشار فروش نیست.

### استفاده برای مشتری بعدی

۱. نوع/build محیط، Web API رسمی سازگار و هویت metadata معتبر را بدون تغییر grant احراز کنید. برای SQL مستقیم، نگاشت جدول/view و ستون‌ها باید جدا تأیید شود.

۲. در composition همان مشتری، HTTP client احرازشده را به `MetadataHttpTransport` و scope شامل tenant، هویت، expiry و entityهای مجاز را به reader بدهید؛ reader را در `container.catalog_application_reader` قرار دهید. credential وارد درخواست مرورگر، docs یا Git نشود. tenant باید با org نشست ادمین برابر باشد. این اتصال در launcher فعلی خودکار ساخته نمی‌شود.

۳. ادمین همان نشست از `GET /api/catalog/metadata/entities` فهرست را می‌گیرد و با `POST /api/catalog/metadata/extract` و بدنه `{entities: [...], generation: ...}` حداکثر شش موجودیت را انتخاب می‌کند. cookie/Host/Origin/CSRF و نقش سرور حفظ‌اند؛ generation باید از `/api/catalog/state` جاری گرفته شود.

۴. `POST /api/catalog/metadata/semantics` با `draft_id/revision/definitions` فقط تعریفِ دارای `definition/source` را ثبت می‌کند. تعریف فروش، پرداخت و تاریخ حدس زده نمی‌شود. refresh دوباره تغییرات را مشخص می‌کند.

۵. پس از احراز واقعی SQL mapping/روابط/مجوز، تکمیل انتشار اجرایی فروش و fixture مالی زیر لازم است؛ publish فعلی application_metadata را فعال نمی‌کند. rollback فعلی صرفاً نسخه اجرایی موجود را بازمی‌گرداند؛ rollback فروش تحویل‌شده معرفی نشود.

مبنای API: [Query metadata](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/query-metadata-web-api)، [EntityMetadata](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/reference/entitymetadata)، [روابط metadata در CE On-Premises](https://learn.microsoft.com/en-us/dynamics365/customerengagement/on-premises/developer/introduction-entities?view=op-9-1). سازگاری مستندات عمومی با build واقعی هنوز آزموده نشده است.

## موجودیت‌ها، روابط و پرداخت

منابع پایه قبلی: `incident → dbo.Incident`، `account → dbo.Account`، `contact → dbo.Contact`، `stringmap → dbo.StringMapBase`، `systemuser → dbo.SystemUser`، `annotation → dbo.AnnotationBase`، `activitypointer → dbo.ActivityPointerBase`، `opportunity → dbo.OpportunityBase`، `lead → dbo.LeadBase`. این‌ها وضعیت repository هستند، نه احراز تازه مجوز همه کاربران.

| منبع توسعه | وجود/نگاشت/مجوز جاری | فعال‌سازی این دور |
|---|---|---|
| quote، quotedetail | تأیید نشده | انجام نشد |
| salesorder، salesorderdetail | تأیید نشده | انجام نشد |
| invoice، invoicedetail | تأیید نشده | انجام نشد |
| lead، opportunity | در کاتالوگ پایه موجود؛ استفاده مکالمه‌ای مستقل تابع policy قبلی | افزوده نشد |
| opportunityproduct | metadata محیط تأیید نشده | انجام نشد |
| account، contact، systemuser | وابستگی موجود، بدون فعال‌سازی مستقل تازه | حفظ قبلی |
| product، pricelevel، productpricelevel، uom، uomschedule، transactioncurrency، team | وجود/نگاشت/نیاز JOIN تأیید نشده | انجام نشد |
| discounttype، discount، quoteclose، orderclose، opportunityclose | فقط بررسی نیاز واقعی پس از کشف | انجام نشد |

CSV محلی `docs/crm_metadata_LunaGroup_MSCRM_paged.csv` فقط خانواده‌های منابع قبلی و viewهای Filtered آن‌ها را پوشش می‌دهد؛ شاهد فقدان منابع فروش در کل محیط نیست. نام فیلد حاوی payment/invoice در این CSV، منبع رسید مستقل یا رابطه پرداخت را اثبات نمی‌کند. `payment_candidates` در inventory رسمی صرفاً نامزد را با وضعیت candidate_only جدا می‌کند.

**منبع رسید/پرداخت در اتصال فعلی شناسایی یا تأیید نشده است.** رابطه فاکتور با رسید، معنی مبلغ و پرداخت‌شده و مانده واقعی نامعلوم‌اند. وضعیت فاکتور به مبلغ پرداخت تبدیل نشده و جدول/JOIN تازه‌ای ساخته نشده است. مسیر تبدیل سرنخ تا فاکتور و رابطه مستقیم همه مراحل نیز تأیید نشده‌اند.

## آزمون، رگرسیون و موارد باز

تست‌ها با runner موجود، قبل از import برنامه، بدون خواندن `.env` و با guard شبکه/process و فایل خصوصی اجرا شدند؛ fixtureها و importهای زیر بررسی شدند. هیچ SQL/CRM یا LLM واقعی اجرا نشد. مدل فقط در مرز HTTP adapter و SQL فقط در executor با fixture جایگزین شد؛ منطق router/Agent/state/validator واقعی است. SQLite صرفاً مرجع و اجرای fixture است و شاهد سازگاری runtime SQL Server نیست.

| شاهد | دامنه و نتیجه |
|---|---|
| `sales-context-package-20261030` | ۳ فایل، ۳۷ method، ۴ subtest، صفر failure/error/skip؛ exit0 |
| `shared-agent-package-20261030` | ۷ تست Agent مشترک + ۱۰ تست metadata آن نسخه، exit0؛ تست metadata نهایی بعداً ۱۱ شد |
| `sales-metadata-verified-20261030` | ۳ فایل، ۴۰ method، ۵ subtest، صفر failure/error/skip؛ exit0 |
| `sales-stream-final-20261030` | چهار تست stream واقعی با transport مصنوعی؛ exit0 |
| رگرسیون پس از کد `9a8b92d` | ۶۵ فایل معتبر در batch + فایل stream اصلاح‌شده مستقل = ۶۶ فایل، ۵۹۶ unittest و ۱۱۰۱ subtest؛ صفر failure/error/skip در اجراهای معتبر |

دستورها از ریشه checkout، با `C:/Python314/python.exe -I -S -B artifacts/sql-agent-sales-20261030/run_checks.py <phase> [test_files...]` هستند. wrapper فقط فهرست runner guardدار قبلی را گسترش می‌دهد؛ خروجی هر فرمان در `artifacts/sql-agent-stabilization-20261027/<phase>/` محلی است. در تست زنجیره، جزئیات یک SQL مقید به ID و یک تماس تفسیر دارد؛ فهرست ممکن است علاوه بر SQL اصلی، lookup محدود StringMap داشته باشد. تست تعداد واقعی executor را با `data_reads` تطبیق و عبور از validator را assert می‌کند؛ validation صرفاً از HTTP200 استنباط نشده است. مرتب‌سازی با SELECT مرجع مستقل fixture، همان status/order/limit تطبیق دارد.

شاهد قرمزها حذف نشده: import نخست تست جدید به‌علت bootstrap وابستگی، خطای harness بود؛ سه failure بعدی شامل دو اجرای انتظار قدیمی حذف مرجع و یک نارسایی punctuation مرتب‌سازی بودند. انتظار قدیمی مطابق دستور تازه مالک با assertion همان ID و دقیقاً یک SQL جایگزین شد. تست امنیت تغییر دسترسی، عبارت «زیاد کن» را در policy پوشش داد. یک انتظار شمارنده SQL=۱ با lookup واقعی fixture ناسازگار بود و به تطبیق شمار واقعی executor تبدیل شد. مسیر metadata نخست در middleware allowlist ثبت نبود و 403 می‌داد؛ مسیرهای دقیق اضافه شدند، نقش/CSRF حذف نشد.

تفکیک نتیجه رگرسیون: فرمان batch `sales-final-regression-20261030`، **exit1** داشت: ۶۵ فرمان exit0 و یک نام فایل اشتباه `test_owner_public_stream.py` با صفر تست. در همان executable، نام درست `test_owner_public_streaming.py` جدا با فرمان `.../run_checks.py sales-stream-final-20261030 test_owner_public_streaming.py`، چهار تست/exit0 داشت. بنابراین batch اولیه به‌تنهایی PASS نیست؛ جمع پوشش اصلاح‌شده ۶۶ فایل معتبر/۵۹۶ تست است، نه ۶۶ exit0 در batch اولیه. همه guardها گزارش شدند؛ کد اجرایی پس از این رگرسیون تغییر نکرد. frontend/build اجرا نشد چون تغییری نداشت؛ پنل و SQL واقعی همچنان NOT RUN هستند.

ماتریس پذیرش فروش هنوز **NOT RUN** است: پیش‌فاکتور مشتری/وضعیت؛ اقلام سند دوم؛ سفارش در بازه؛ جمع فاکتور با مبنای ارز؛ شمارش سند بدون fanout؛ اسناد فرصت با یال تأییدشده؛ write-in؛ لغوشده/بدون مرحله قبلی؛ پرداخت معتبر یا محدودیت دقیق. fixture دو ارز/چند قلم/account+contact/null و query مرجع مستقل فروش هنوز ایجاد نشده است؛ در نبود metadata واقعی، فیلد و وضعیت حدسی برای سبزکردن تست نساخته‌ایم.

قواعد مالیِ لازم برای بسته بعدی: مبلغ ثبت‌شده header و line تفکیک شود؛ مالیات/تخفیف/حمل از فیلد احرازشده بیاید؛ ارز تراکنش و پایه قاطی نشوند؛ مبلغ header پس از JOIN اقلام جمع نشود؛ سند با DISTINCT/EXISTS متناسب شمارش شود؛ تاریخ و timezone و وضعیت با metadata همان محیط باشد؛ polymorphic customer/owner و write-in و null با قید معتبر و JOIN مناسب حفظ شوند. «فروش این ماه» تا ثبت تعریف، به سؤال کوتاه «سفارش، فاکتور یا معیار دیگری؟» نیاز دارد. این‌ها معیار پذیرش باقی‌مانده‌اند، نه ادعای پیاده‌سازی و تست فروش.

## commitها و ادامه دقیق

- `a2b8b29`: حفظ نتیجه موفق و ارجاع Context؛ تست زنجیره و اصلاح انتظار تاریخی.
- `8b06ea0`: Agent مشترک runtime مالک، payload بدون مقدار، حفاظت نوبت و ارجاع‌های جاری؛ هفت تست مسیر مشترک.
- `9a8b92d`: metadata رسمی، transport محدود، پیش‌نویس و تعاریف مستند در Store موجود، API ادمین و کنترل tenant.

ادامه زنجیره فروش به endpoint/build رسمی، مجوز زمان‌دار metadata، نگاشت connector و مجوز مشخص داده همین منابع نیاز دارد. پس از تهیه این شاهد، قرارداد انتشار چندموجودیتی و fixture مالی باید با همان metadata تکمیل و با مرجع مستقل آزموده شود. این موارد از اتصال SQL قبلی استنتاج یا تمدید نمی‌شوند. اصلاح Context برای آن‌ها متوقف نماند.

کنترل نهایی: hash سه فایل تغییرکرده قبلی مالک، `docs/AGENT_HANDOFF.md` و کاتالوگ پایه با baseline یکسان است؛ تمام مسیرهای untracked اولیه همچنان موجود و untracked هستند (برابری byte همه آن‌ها ادعا نمی‌شود). خلاصه غیرحساس محلی `artifacts/sql-agent-sales-20261030/final-summary.json`، HEAD کد آزموده، شمارها و این کنترل‌ها را ثبت می‌کند. مستندات در commit مستقل stage می‌شوند؛ فایل‌های مالک، metadata CSV قبلی و artifactهای محلی وارد commit نشدند.
