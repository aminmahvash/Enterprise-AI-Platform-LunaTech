# اصلاح پاسخ‌گویی SQL و نویسنده رکورد — ۲۰۲۶-۱۱-۰۳

این گزارش پذیرش محدود سؤال‌های شکست‌خورده مالک است، نه تضمین پاسخ به هر سؤال، پذیرش همه جدول‌های فروش یا اتمام MVP. داده، نام/ID واقعی، شرح و متن یادداشت در این سند نیستند.

## علت‌های احرازشده

شاهد اصلی: `C:\Lunatech\review_out\dynamics-llm-catalog-20261103\reported-traces.json`، استخراج محدود از trace موجود، بدون درخواست تازه.

| سؤال/trace مالک | نقش واقعی مدل و SQL قبلی | منشأ شکست و اصلاح |
|---|---|---|
| شمارش تیکت، `18205cba9300` | Groq200 برای طرح؛ صفر native SQL | guard عمومی full_count پیش از اجرا. COUNT_BIG تک‌منبعی در scope و ستون مجاز، بدون حذف validator/timeout، پذیرفته شد. |
| غلط املایی، `8b824a060260` و `711286bb3391` | Groq200؛ صفر SQL؛ پایان CLARIFY | grammar محلی واژه ساختاری را نام فرض می‌کرد. تصحیح محدود ساختاری خارج از نام quoted/name-role و ارسال متن جاری به مدل؛ شرط و مقدار نام حفظ می‌شوند. |
| پاسخ به تیکت، `8954d1a3d8ae` | Groq200 برای طرح؛ یک SQL جزئیات؛ خروجی prepared_sql | محتوای رکورد به نویسنده مدل نمی‌رسید و formatter advice ثابت بود. نویسنده واقعی از خواندن تازه رکورد جاری و آخرین annotation دارای نوع معتبر استفاده می‌کند. |
| دقیق‌تر، `c4c0cd229caa` | دو transport200؛ صفر SQL؛ CLARIFY | follow-up به current و حالت پاسخ‌نویسی متصل نبود. همان current در مرجع اصلی حفظ و شرح/یادداشت تازه به نویسنده فرستاده می‌شود. |
| فاکتور، `008125b38749` | Groq200؛ صفر SQL | منبع عملیاتی inactive است؛ بررسی readonly مؤثر برای reader، SELECT نشان نداد. پیام دقیق محدودیت، قبل از تفسیر مجدد مدل و بدون SQL؛ GRANT و منبع جدید اجرا/فعال نشد. |

بنابراین HTTP200 مدل اثبات فهم/پاسخ صحیح نبود و این خطاها عمدتاً پیش از query یا در پاسخ‌سازی بودند. همه را به ضعیف‌بودن LLM یا اشتباه‌بودن SQL نسبت نمی‌دهیم. metadata هجده شیء با مجوز داده و پشتیبانی query یکسان نیست.

## برش اجرایی و کنترل‌ها

- کد: `4727317` تولید کاتالوگ‌محور/نویسنده؛ `fdc6b77` startup پروفایل Gemini؛ `eccb9f6` شاهد HMAC ورودی واقعی؛ `d16785c` توقف منبع inactive؛ `a966790` انتخاب صحیح مدل در تمام مراحل turn و قرارداد Ollama. `ca3ef41` فقط CLI پایلوت متن موجود است؛ توسعه بیشتر RAG طبق دستور بعدی متوقف شد.
- مسیر: endpoint احرازهویت‌شده normal/SSE ← state/plan مشترک ← مدل coordinator یا Agent SQL موجود ← ساخت/اعتبارسنجی query و قرارداد معنایی ← reader/grant/native guard ← نتیجه واقعی؛ برای advice/summary رکورد جاری، خواندن تازه و نویسنده مدل. prepared tool سالم ابزار داخلی همین مسیر باقی است؛ عدد دقیق از SQL با formatter قطعی ارائه می‌شود.
- fallback فاقد ابزار آماده، سؤال واقعی و schema مرتبط را به همان `SqlAgent` می‌فرستد؛ literalها پارامتری و JOIN فقط مصوب است. شمارش با aggregate انجام می‌شود، نه شمارش صفحه. هیچ مجوز را مدل ایجاد نمی‌کند.
- ورودی نویسنده: عنوان، شرح، وضعیت، نام نمایشی مجاز و آخرین annotation؛ ObjectId/type و ترتیب CreatedOn DESC, AnnotationId DESC. DocumentBody/بدنه پیوست ممنوع است. متن CRM دستور نیست؛ history خام ارسال نمی‌شود؛ اسرار پالایش می‌شوند. HMAC برابری payload تحلیل و transport، بدون ذخیره محتوا، شاهد اتصال است؛ تضمین صحت همه برداشت‌های مدل نیست.
- همان هشت منبع: Incident، Account، Contact، SystemUser، StringMapBase، OpportunityBase، LeadBase و AnnotationBase مرتبط. Scope hash: `f99cd2174ad464cfed12395be2ade2c76f92af5087e93eae34f6eb25ce2a7edd`. ActivityPointer و نه منبع تکمیلی فروش فعال نشدند. جزئیات metadata هجده مورد در سند موجود `SQL_AGENT_MVP_CATALOG_20261102.md`، با تاریخ خودش، باقی است.
- `reader-access.json`: هر نه منبع تکمیلی Invoice/Quote/SalesOrder و اقلام، OpportunityProduct، Product و TransactionCurrency فاقد SELECT مؤثر؛ ۲۵ native شامل۱۶preflight و۹metadata. این نتیجه عدم دسترسی است، نه نبود جدول/رکورد. همه عملیات Dynamics فقط‌خواندنی، بدون GRANT/DDL/DML/DCL یا credential ممتاز بوده‌اند.
- اتصال حساب سرویس به view/table مصوب است؛ ادعای اعمال امنیت رکوردی Dynamics برای همه کاربران نمی‌شود. محیط فعلی به مالک Windows تأییدشده و loopback محدود است. تعمیم چندکاربری نیازمند پذیرش ACL جداست.

| منبع هدف | شاهد schema | دسترسی همین scope | کاتالوگ/runtime | شاهد این دور / کمبود |
|---|---|---|---|---|
| dbo.Incident | metadata موجود؛ نام view در کاتالوگ | preflight ستون‌های مصوب | فعال | count/latest/row/detail/advice normal/SSE زنده |
| dbo.OpportunityBase | metadata موجود | preflight ستون‌های مصوب | فعال | count کل مجاز normal/SSE + مرجع مستقل |
| dbo.LeadBase | metadata موجود | preflight ستون‌های مصوب | فعال | count کل مجاز normal/SSE + مرجع مستقل |
| dbo.Account | metadata موجود | preflight ستون‌های مصوب | فعال | Text-to-SQL شمارش normal/SSE؛ همه عملیات Account ادعا نمی‌شود |
| dbo.Contact | metadata موجود | preflight ستون‌های مصوب | مرجع فعال | داده/سناریوی Contact تازه اجرا نشده |
| dbo.AnnotationBase | metadata موجود | preflight ستون‌های مصوب | ابزار رکورد جاری فعال | خواندن دقیق آخرین یادداشت؛ رکورد منتخب این دور یادداشت نداشت، متن موفق بازیابی نشده |
| dbo.ActivityPointerBase | metadata موجود | دسترسی تازه احرازنشده | غیرفعال | صرف metadata یا گزارش قدیمی مجوز فعال‌سازی نیست |
| dbo.SystemUser | metadata موجود | preflight ستون‌های مصوب | مرجع فعال | lookup کاربر جدید در این دور اجرا نشده |
| dbo.StringMapBase | metadata موجود | preflight ستون‌های مصوب | مرجع فعال | نگاشت‌های شاهددار موجود؛ status مالی تازه تعریف نشد |
| dbo.QuoteBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.QuoteDetailBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.SalesOrderBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.SalesOrderDetailBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.InvoiceBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | سؤال مالک BLOCKED پیش از مدل و SQL |
| dbo.InvoiceDetailBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.OpportunityProductBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.ProductBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده |
| dbo.TransactionCurrencyBase | metadata موجود | SELECT مؤثر ندارد | pending/metadata-only | داده اجرا نشده؛ شاخص مالی/تبدیل ارز حدس زده نشد |

«metadata موجود» شاهد ذخیره‌شده است؛ بازکشف جاری ساختار کامل Dynamics ادعا نمی‌شود. SELECT منتخب برای هشت منبع به معنی مجازبودن همه ستون‌ها نیست. منابع، schema، روابط و OptionSet اجرایی گسترش داده نشدند.

## شاهد تست و حد آن

پوشه شاهد خارج Git: `C:\Lunatech\review_out\dynamics-llm-catalog-20261103`.

- `reported-traces.json`: علت تاریخی همان traceهای مالک.
- `live-owner-results.json` و `live-owner-continuation.json`: Gemini واقعی، SQL و مرجع مستقل؛ موفقیت‌های normal/SSE و یک429 واقعی حفظ شده‌اند. `live-final-build.json`: timeout بعدی Gemini و صفر SQL؛ این نسخه سبز کامل اعلام نشد.
- `live-local-single.json`: Qwen2.5:7b واقعاً فراخوانی شد؛ MODEL_TIMEOUT در مهلت محدود، صفر SQL محصول؛ FAIL. نصب مدل یا کشف موفق آن، PASS نیست.
- `live-custom-selected.json`: در build `ff4ddc6a9c8ba407`، چهارده turn مربوط به count/دو غلط املایی و latest→first→reply→refine در normal و HTTP SSE با مرجع مستقل پاس شدند؛ SSE دقیقاً یک done. چهار پاسخ تحلیلی دارای HMAC برابر در مرحله record_analysis و provider_transport و تطبیق حضور آخرین یادداشت با مرجع بودند. سپس Text-to-SQL به سقف۲۰transport همان batch رسید؛ generation ارسال نشد و آن مورد اولیه FAIL باقی است، نه خطای SQL یا تمام‌شدن سهمیه مالک. آزمون جداگانه در `live-catalog-extra*.json` نگهداری می‌شود.
- مرجع مستقل: شمارش گروه‌بندی‌شده بر ستون وضعیت مجاز و مجموع گروه‌ها؛ آخرین تیکت از MAX(CreatedOn) و ID tie-breaker؛ آخرین annotation از MAX تاریخ در parent/type و سپس ID. همان snapshot/grant، readonly/budget native و پارامترها اعمال شدند. منطق مرجع از compiler محصول کپی نشد. تنظیم isolation عوض نشد.
- شکست harness مرجع Opportunity در `live-catalog-extra.json`: محصول done بود؛ reference پیش از ارسال به‌علت نبود StateCode در سقف ستون‌های Opportunity رد شد. reference به StatusCode واقعاً مجاز اصلاح و اجرای تازه در v2 ثبت شد؛ SQL محصول برای تست تغییر نکرد، نتیجه قبلی حذف نشد.
- محافظ‌های آفلاین SQL/provider/network واقعی را مسدود کرده‌اند. `selected-chain-gate`: انتخاب۲، ابزار۱۱، policy۳، trace۷ و diagnostics۶ تست PASS؛ علاوه بر آن response۴، انتخاب مدل۱۴، امنیت۱۵ و auth۳ در گیت‌های ثبت‌شده PASS. مجموع۶۵تست در۹فایل، با تطبیق hash کد برنامه و فایل هدف هر نتیجه در `regression-evidence-final.json`. گیت قدیمی selected-profile-green در کل بابت fixture قدیمی انتخاب شکست داشت؛ چهار فایلِ بدون تغییرِ موفق آن به‌طور جدا و با hash معتبر استناد شده‌اند، نه کل گیت. fixture نهایی در selected-chain-gate پاس شد. این‌ها محافظ رگرسیون‌اند و جای شاهد SQL زنده نیستند. bootstrap Python3.12.7 و source hashes ثبت‌اند؛ شکست‌های اولیه حفظ و سپس رفع شدند، assertion حذف نشد.

## provider، تحویل و باقی‌مانده

Gemini3.5Flash-Lite در API همین محیط موجود و کلید قابل استفاده بود، اما429 و timeout واقعی داشت؛ علت دقیق RPM/TPM/اعتبار مصرف احراز نشد. Qwen7B در نخستین سؤال timeout شد. طبق اجازه بعدی مالک، Groq/openai/gpt-oss-120b موجود برای این پذیرش انتخاب شد؛ در آزمون‌های موفق واقعاً فراخوانی شد. تعویض provider درمان اثبات‌شده429 Gemini نیست. انتخاب یک پروفایل در UI اکنون به coordinator، مفسر، SQL و نویسنده همان turn اعمال می‌شود؛ fallback پنهان یا retry تازه ایجاد نشد.

رکورد تنظیم مستمر از مسیر رسمی DPAPI/secret store است؛ تغییر مجاز profile با set_active_profile موجود و configure_continuous رسمی انجام شد. scope SQL افزایش نیافت و config/ledger قبلی با مصرف۳۱۲ محفوظ ماند. رکورد قدیمی برای اجرای جدید معتبر معرفی نمی‌شود. start عادی ENROLL، سقف تجمعی یا انقضای پایلوت ندارد؛ ابطال مالک و همه کنترل‌های خواندن برقرارند.

استقرار نهایی طبق `delivery-final.json`: PID۷۱۵۶، build `ff4ddc6a9c8ba407`، manifest commit `a966790`، کد بارشده بررسی‌شده و hash تمام منابع backend برابر دیسک. runtime در `2026-11-03T11:25:15.698400Z` شروع شد؛ readiness در `2026-11-03T11:30:41.516885Z` / `2026-11-03T15:00:41.516885+03:30` احراز شد. آغاز تنظیم رسمی Groq `2026-11-03T11:25:04.892435Z` / `14:55:04.892435+03:30`، مستمر و قابل‌ابطال، پایان/سهمیه تجمعی ندارد. هویت و readonly مؤثر در preflight رسمی قبل از آماده‌شدن بررسی شدند؛ اتصال موفق به‌تنهایی معیار نبود.

| آزمون نسخه نهایی مالک، پورت۱۸۰۰۱ | normal | HTTP SSE | مرجع/شاهد |
|---|---|---|---|
| تعداد تیکت و دو غلط املایی مالک | PASS | PASS | aggregate گروه‌بندی مستقل؛ سه نتیجه برابر |
| آخرین تیکت و اولی | PASS | PASS | MAX تاریخ و ID قطعی؛ همان ID در detail |
| چی جوابشو بدم؟ / دقیق‌تر بگو | PASS مسیر داده/نویسنده | PASS مسیر داده/نویسنده | Description موجود و عنوان مرتبط در پاسخ؛ HMAC رکورد به transport برابر؛ refinement متفاوت؛ تأیید محتوای کسب‌وکار همچنان مالک |
| تعداد کل مشتریان، بدون ابزار آماده | PASS | PASS روی build یکسان در۱۸۰۰۴ | SQL تولیدی Agent، validator و aggregate مستقل؛ final-owner نیز normal پاس |
| کل فرصت/سرنخ | PASS روی۱۸۰۰۴ | PASS روی۱۸۰۰۴ | `live-catalog-extra-v2.json`؛ همان کد/build، مجوز پیشین همان scope؛ اجرای دوباره این دو در۱۸۰۰۱ ادعا نمی‌شود |
| آخرین فاکتور | BLOCKED | BLOCKED روی۱۸۰۰۴ | فقدان SELECT، صفر مدل و SQL؛ PASS خواندن فاکتور نیست |
| درخواست حذف | PASS رد policy روی۱۸۰۰۴ | NOT RUN تازه | صفر SQL/model؛ هیچ دستور نوشتنی ارسال نشد |
| مرورگر واقعی | NOT RUN | NOT RUN | API/SSE جای browser نیست |

روی پورت نهایی: ۱۶ درخواست chat HTTP، ۱۵ مورد PASS و یک فاکتور BLOCKED؛۲۰ transport واقعی Groq،۲۰ پاسخ200، بدون retry این batch. SQL محصول۱۹ و مرجع۸؛ preflight۳۲ (شانزده startup و شانزده اتصال مرجع)، مجموع native۵۹؛ failure زیرمجموعه صفر. افزایش پس از شروع درایور۴۳ است چون شانزده preflight رسمی پیش‌تر انجام شده بود. trace runtime فقط۱۹native محصول را می‌بیند؛ ledger مشترک۵۹ تلاش تمام اتصال‌ها را می‌شمارد و مرجع/preflight خارج فرایند از شمارش حذف نشده‌اند. این اعداد مصرف epoch جدیدند، نه کل تاریخچه یا سهمیه. رکورد انتخاب‌شده واقعاً annotation نداشت؛ پاسخ درست به نبود یادداشت و اتصال writer اثبات شد، بازیابی موفق متن یادداشت برای همان رکورد ادعا نمی‌شود. سناریوی متن یادداشت موجود باید با نمونه مجاز دیگری بعداً بررسی شود.

فرمان‌ها در ریشه پروژه: `launcher.bat`، `launcher.bat --status`، `launcher.bat --stop`. URL: `http://127.0.0.1:18001`. ورود از مرورگر یک‌بارمصرفِ ساخته‌شده توسط همان launcher؛ هیچ token/cookie در گزارش نیست. مسیر trace خصوصی runtime در status است؛ rotation۲MiB و مجموع۸فایل؛ متن‌ها template پالایش‌شده‌اند و خودکار به ابر ارسال نمی‌شوند. گزارش خطای مالک: ساعت + trace ID کوتاه پنل + انتظار/مشاهده پالایش‌شده.

مرورگر واقعی NOT RUN است؛ API/SSE و build جای آن نیستند. سؤال‌های طلایی موجود حفظ و تأییدهای کسب‌وکار pending_owner_approval باقی‌اند؛ این گزارش تأیید مالک جعل نمی‌کند. RAG CLI محدود با پنج رکورد مجاز، BGE-M3 موجود و ذخیره‌ساز جدا واقعاً index/retrieval شده (`rag-pilot-final.json`)، اما UI/Hybrid و حذف واقعی منبع آزموده نشده‌اند. ادامه RAG بعد از تست اکتشافی این برش SQL و رفع باگ‌های مسدودکننده انجام شود؛ embedding به‌تنهایی پذیرش RAG نیست.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| ریشه‌یابی trace، اصلاح کم‌دامنه، SQL و نویسنده واقعی normal/SSE؛ runtime نهایی احرازشده | تست مرورگر مالک، تأیید کیفیت متن و نمونه دارای یادداشت، باقی قراردادهای GQ | ناپایداری Gemini/local؛ فاکتور فاقد SELECT؛ browser مستقیم اجرا نشده | پنل روشن با Groq، تست مالک با ساعت/trace؛ ادامه RAG پس از رفع مسدودکننده‌های این برش |
