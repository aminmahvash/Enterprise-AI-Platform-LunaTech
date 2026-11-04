# مرحله دوم مکالمه و زمان — فقط نمونه ایزوله

وضعیت نهایی: **تکمیل جزئی؛ انتقال به سرویس مالک انجام نشد**. این گزارش، پذیرش کل MVP یا RAG نیست. اعداد و نتیجه‌های نسخه‌های قبلی در پایین با build خودشان آمده‌اند؛ اجرای تازه فرض نمی‌شوند.

آخرین ادامه در ۲۰۲۶-۱۱-۰۴ در انتهای سند و `resume-final-20261104.md` ثبت است؛ بخش‌های قبلی شاهد تاریخی همان buildها هستند.

## نسخه و مرز اجرا

- worktree: `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree`، branch `codex/dialogue-time-stage2-20261103`، مبنا `98c18a3`.
- نسخه جاری برنامه تستی: product `ecec1a5`، fixture `799b4a1`، build `095b2f233dede962`، پورت `18004`، PID `15068`، شروع `2026-11-03T18:20:10.692681Z`، loaded_code_verified مثبت. frontend hash ثابت است.
- نسخه قبلی تستی `4a38502`، build `b17c2db98c27fde0`؛ فرایند نخست PID `1972`، شروع `2026-11-03T17:34:16.436995Z`؛ ادامه پس از قطع فرایند در PID `11288` از `2026-11-03T17:44:34.861205Z` با همان build بود. این داده، PID فعلی نیست.
- manifest رسمی: کد بارگذاری‌شده توابع حیاتی مثبت؛ hash همه sourceهای backend روی دیسک برابر manifest شروع. این شاهد attestation کتابخانه native یا همه globals نیست.
- مالک در مشاهده `17:34Z`: `18001`، PID `7156`، build `ff4ddc6a9c8ba407`، manifest شروع روی `a966790`. HEAD فعلی canonical برابر `98c18a3`، تفاوت تا آن HEAD اجرایی نیست و sourceهای backend با manifest runtime تطبیق داشتند. این سرویس توسط ایجنت تغییر، متوقف یا restart نشده است. در مشاهده تازه حوالی `17:42Z` هیچ listener یا فرایند Python برای18001/18004 باقی نبود؛ علت توقف احراز نشده و OS reboot نشده بود. مالک18001 راه‌اندازی نشد؛ فقط نمونه18004 بازیابی شد.
- هویت/مقصد همان reader و `LunaGroup_MSCRM`، تنظیم مستمر قابل لغو، cloud policy برابر `catalog_llm_record_v1`، provider مؤثر Groq / `openai/gpt-oss-120b`؛ scope hash `f99cd2174ad464cfed12395be2ade2c76f92af5087e93eae34f6eb25ce2a7edd` ثابت است.
- ledger، authorization، source/column ceiling، رابطه اجرایی، preflight، retry و منابع pending تغییر نکرده‌اند. دسترسی، دسترسی حساب سرویس مالک محلی است؛ ACL هر کاربر Dynamics ادعا نمی‌شود.

## علت‌ها و اصلاح محدود

| شکست گزارش‌شده | شاهد مرحله اول | اصلاح مشترک | محدودیت باقی |
|---|---|---|---|
| امروز/تاریخ | گارد پیش از SQL و بدون مدل | دوره کامل محلی، مرز نیمه‌باز، تبدیل named-zone و نمایش مشروط | بدون شاهد UTC همان منبع، گارد حفظ است |
| پاسخ به «بهش» | GENERAL_CHAT با current معتبر؛ writer اجرا نشده بود | ارجاع سروری جاری/ترتیبی به هماهنگ‌کننده و خواندن تازه رکورد/یادداشت | خروجی مدل هنوز نیازمند ارزیابی محتوای کسب‌وکار است |
| مالک/پاسخ تیکت اولی | role_ambiguous پس از پاسخ200 مفسر | mode فیلدی/تحلیل در قرارداد typed، ID فقط از فهرست سرور | شرط نام‌دار و فیلتر ناشناخته حذف نمی‌شود |
| آخرین سرنخ از کیست | role_ambiguous | فهم درخواست مرکب نام/شرکت و مالک؛ توقف دقیق به‌جای حدس JOIN | ستون/رابطه نام مالک Lead در سقف فعلی نیست |
| مفهوم فرصت برنده | role_ambiguous | پاسخ از OptionSet همان موجودیت، بدون SQL داده‌ای | برچسب وضعیت تعریف مالی/وصول وجه نیست |
| دکمه مشتری | AGENT_PLAN_UNAVAILABLE؛ pending موجود | schema سازگار با مرجع، تکمیل pending پیش از تفسیر؛ بازیابی روشن برای خالی/منقضی | علت exception تاریخی در trace قدیمی ثبت نشده بود |
| باز و برنده | Groq400؛ خروجی typed امکان union نداشت | enum union فقط از metadata همان موجودیت؛ predicate پارامتری با ابزار موجود | علت دقیق body خطای تاریخی400 معلوم نیست |
| قابلیت‌ها | language_ambiguous پس از مدل200 | پاسخ پویا از snapshot اجرایی، جداسازی metadata-only و پشتیبانی سؤال | SELECT منابع pending از این پاسخ استنباط نمی‌شود |
| تغییر موضوع | تست جدید قرمز: pending روی CAPABILITIES باقی می‌ماند | پاک‌کردن pending همان نشست، حفظ نشست دیگر | state معتبر جاری با ACL/TTL دوباره خوانده می‌شود |
| نویسنده رکورد در نمونه جدید | Groq200، پایان length، 1800توکن | تشخیص امن پایان/شمار توکن، سقف3200 و prompt کوتاه‌تر؛ نقص خروجی هنوز خطاست | بدون retry یا تعویض provider |
| اعلام نبود یادداشت | آزمون متن آزاد این الزام را پاس نکرد؛ fixture معتبر نیز omission را بازتولید کرد | واقعیت حاصل از SQL در پاسخ تضمین می‌شود؛ تحلیل همچنان از مدل | متن واقعی آن تلاش ذخیره نشده؛ تفاوت عبارت مترادف تاریخی قابل بازیابی نیست |
| غلط تایپی مفهوم | trace تازه با agent_proposal=SQL/list، سپس role_ambiguous و صفرSQL | اصلاح یک‌ویرایشی عملگر در جایگاه دستوری، نه فهرست جمله/غلط‌های ثابت؛ حفاظت نام‌های quoted/role/count | hint صحیح به‌تنهایی در live کافی نبود؛ شکست حفظ شده است |
| قابلیت‌ها پس از تعریف | trace تازه CONCEPT/incident و concept_definition_missing، صفرSQL | schema جدید سؤال سراسری را به entity قبلی مجبور نمی‌کند؛ تعریف routeها با schema هم‌خوان شد | metadata global به SQL بدون entity مجوز نمی‌دهد |

مسیرهای متأثر: `conversational_agent.prepare/admit/resolve`، `language_interpreter`، `ChatService._personal_sql_answer/_personal_sql_answer_impl`، `catalog_answers`، `incident_natural`، `record_analysis.analyze_current`، `record_notes.read_current_note`، `timefilter.text_range`، `temporal_contract` و formatter/value_labels موجود. SQL آزاد بدون validator یا دسترسی مدل اجرا نمی‌شود.

## مبنای زمان؛ تصمیم مالک جدا از شاهد فنی

| منبع واقعی | نوع شیء/ستون | UTC و DateTimeBehavior | نتیجه |
|---|---|---|---|
| dbo.Incident | VIEW / CreatedOn datetime nullable | تطبیق ساعت رکورد کنترل پس از یک تبدیل مثبت؛ raw-view lineage و DateTimeBehavior احراز نشده | گارد زمانی حفظ |
| dbo.Account | VIEW / CreatedOn datetime nullable | lineage خام و DateTimeBehavior احراز نشده | گارد زمانی حفظ |
| dbo.Contact | VIEW / CreatedOn datetime nullable | lineage خام و DateTimeBehavior احراز نشده | گارد زمانی حفظ |
| dbo.OpportunityBase | USER_TABLE / CreatedOn datetime nullable | منبع Base احراز؛ شاهد کامل مبنای زمان همان منبع موجود نیست | UTC فرض نشده |
| dbo.LeadBase | USER_TABLE / CreatedOn datetime nullable | منبع Base احراز؛ شاهد کامل مبنای زمان همان منبع موجود نیست | UTC فرض نشده |
| dbo.AnnotationBase | USER_TABLE / CreatedOn datetime nullable | منبع Base احراز؛ شاهد کامل مبنای زمان همان منبع موجود نیست | UTC فرض نشده |

metadata نتیجه‌ستون با `sys.dm_exec_describe_first_result_set` برای نما نام خود نما را برگرداند؛ is_computed_column=false اثبات تعریف خام یا UTC نیست. reader به IncidentBase و تعریف نما دسترسی لازم را ندارد. نبود DateTimeBehavior به‌تنهایی علت انسداد نیست؛ معیار کامل مالک هنوز برای مسیر Incident اثبات نشده است. تغییر مجوز SQL برای این کار انجام نشده است. ModifiedOn مستقل و احرازنشده باقی است.

## شواهد آفلاین و زنده

ریشه شواهد پالایش‌شده خارج Git: `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103`.

- `final-composed-gate/evidence.json`:146روش تست در15فایل، PASS؛ Python3.12.7، bootstrap موجود با منع .env/SQL/provider/network واقعی؛ hash همه sourceهای برنامه و هر فایل تست منتخب با نسخه جاری برابر است.14فایلِ بدون تغییر از full gate و فایل دوباره‌اجراشده selected-provider پس از اصلاح fixture ترکیب شده‌اند؛ فرمان و hash هر بخش حفظ است. source و assertion محصول برای mock تغییر نکردند. شمار روش‌ها، شمار قابلیت پذیرفته‌شده نیست.
- `ui-regression.log`: 23 تست UI و build رسمی Vite، frontend hash `9f3ce0238843f811331fc6b422c0a712e4d87d45dd61a9c86aec4fee44db3a83`؛ پس از این آزمون source رابط تغییر نکرده است.
- red/greenهای بازتولید، حذف نمی‌شوند؛ خطای fixture نخستِ تست نبود یادداشت جدا حفظ شده و `annotation-fact-valid-red` شکست صحیح omission را نشان می‌دهد.
- `live-smoke-writer-fixed.json`:15درخواست واقعی normal/SSE روی build قبلی تستی `b1687ae482beebf6` پاس شد؛ هرSSE یک done. شاهد این نسخه به‌عنوان اجرای نسخه نهایی معرفی نمی‌شود.
- `live-matrix.json`: ماتریس قبلی پس از9PASS و1FAIL متوقف شد؛ شرط اعلام نبود یادداشت پاس نشد؛ داده/نویسنده به رکورد درست متصل بودند.
- `live-matrix-final.json`:12درخواست کامل،12PASS و18transport/18پاسخ200، سپس قطع فرایند؛ فاقد نتیجه نهایی و پذیرش ناقص است. ledger346 حفظ شده و هیچ request_started بدون request_completed در trace آن runtime نبود.
- `live-matrix-resumed.json`: ادامه همان build با نشست/seed تازه، سپس توقف روی typo مفهوم؛ نتیجه کامل این فایل موفق نیست. state قبلی restore یا دستی ساخته نشد.
- `live-matrix-candidate.json`: اصلاح hint به‌تنهایی، typo مفهوم را در live درست نکرد؛ agent_proposal=SQL/list بود. `live-matrix-grammar.json`: typo مفهوم پاس شد، سپس قابلیت‌ها به CONCEPT منحرف شد. این شکست‌ها پنهان یا PASS اعلام نمی‌شوند.
- `live-matrix-global-catalog.json`: روی build جاری،3صورت‌بندی مفهوم و3صورت‌بندی قابلیت‌ها پس از context، normal PASS با صفرSQL داده‌ای؛ سپس Groq429 باعث توقف شد. ادامه مستقل در فایل‌های Gemini ثبت است.
- `final-attestation.json`: scope و hash نسخه تست‌شده و runtime؛ صفر SQL/provider از خود attestation.
- تاریخ واقعی به‌علت گارد منبع تأییدنشده عددسازی نمی‌شود. مرزهای نیمه‌شب/شنبه/ماه شمسی، inclusive/exclusive و DST تاریخی در fixture جدا آزموده شده‌اند؛ این آزمون‌ها شاهد UTC دیتابیس واقعی نیستند.

مرجع SQL مستقل از compiler محصول، با همان source/مجوز/فیلتر/ترتیب و اتصال reader بودجه‌دار است. سؤال و پاسخ خصوصی، ID واقعی، متن یادداشت، DSN و token در این شواهد/Git نگهداری نمی‌شوند؛ شکل SQL، نوع پارامتر، تعداد، نتیجه تطبیق و trace مستعار ثبت می‌شوند. شمار native و provider مجزا هستند؛ failed زیرمجموعه native است و دوباره جمع نمی‌شود.

مرورگر: در انتظار آزمون مالک؛ HTTP واقعی و SSE واقعی جای آن نیستند. RAG موجود تغییر نکرده؛ مسیر مالک همچنان به handlerهای SQL محافظت‌شده می‌رود و تأیید ACL/همگام‌سازی حذف عمومی RAG از این آزمون نتیجه نمی‌شود.

## تحویل و توقف استقرار

تا باقی‌بودن BLOCKED یا FAIL ضروری، انتقال به18001 انجام نمی‌شود. نسخه روی دیسک مالک تغییر نکرده است؛ فرایند قبلی در قطع ناشناخته از دست رفت و دوباره شروع نشد. پس از رفع شاهد فنی/دامنه لازم و تکمیل پذیرش ایزوله، نقطه تعویض باید جدا هماهنگ شود؛ برنامه بازگشت حفظ نسخه اصلی و manifest آن است، نه reset یا حذف کار مالک.

18001 اکنون listener ندارد؛ خاموشی مشاهده‌شده، راه‌اندازی یا استقرار نسخه تازه توسط ایجنت نیست.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| اصلاح در worktree جدا، گیت146تست، build، SQL/Groq/HTTP واقعی با مرجع؛ scope ثابت | پایان ماتریس، مرورگر مالک و انتقال هماهنگ | مبنای UTC Incident و مسیر مالک Lead احراز نشده | ثبت نتیجه نهایی ماتریس؛18001 restart نشود تا شروط انتقال احراز شوند |


## جمع‌بندی نهایی مشاهده‌شده

- گیت نهایی146روش/15فایل و23تستUI/build پاس؛ source برنامه و فایل تست متناظر هر شاهد با نسخه فعلی برابر است.
- core همین build:64turnPASS ویکGEMINI_TIMEOUT؛ normal30PASS ویکtimeout، SSE34PASS. تاریخ/مالکLead و باقی countهایSSE پذیرفته نشده‌اند.
- Gemini3.5Flash-Lite از پروفایل consented موجود به‌ازای turn انتخاب شد؛ primary/profile/owner.bin/ledger دستی تغییر نکرد. Groq429 با Retry-After287s ودوtimeoutGemini در فایل‌های شاهد محفوظ‌اند؛ کلید خراب نتیجه‌گیری نشد. local آماده در انتخاب‌های runtime نبود؛ مدل/daemon جدید نصب یا دانلود نشد.
- یادداشت متنی واقعیِ ردیف دومِ مشتری در normal/SSE با ID/time/tie وپنج فیلد مجاز مرجع تطبیق داشت؛ DocumentBody خوانده نشد. تحلیل‌های رکورد جاری12مورد باID/HMAC/notes_state پاس شدند؛ کیفیت کامل متن وbrowser هنوز مالک.
- کل این مرحله: native611، generation transports179، chatHTTP152؛ failed native0. تفکیک دسته‌ها: `{"lookup": 14, "metadata": 6, "preflight": 336, "product": 137, "reference": 118}`. همینbuild native242 /model105/chat93.
- metadata موجود Lead: OwnerId فیزیکی است؛ OwnerIdName با TableColumnName=null، نام نمایشی منطقی است. owner_leads به owner اشاره دارد؛ owning_user/team روابط logical هستند. این metadata دسترسی ستون/رابطه اجرایی ایجاد نمی‌کند و JOINحدسی بهSystemUser انجام نشد.
- source/date وLead-owner BLOCKED؛ آخرین تیکت normal بهproviderTimeout متوقف وSSEآنNOT RUN. countهایفروش normal باSQL مستقل پاس، SSEآن‌هابعدازtimeoutNOT RUN. منبع/معنایزمانUTC فقط با شاهدRawView تکمیل می‌شود؛ guard باقی است.
- پورت18001 listenerنداشت و ایجنت آن را شروع/متوقف/restartنکرد. نمونه18004/PID15068/build095b2f233dede962 درآخرینstatusready بود؛ loaded-code وhashمنبع مثبت است. «آماده تست نهایی» یا «پذیرش کامل» اعلام نمی‌شود.
- ماتریس سؤال×صورت‌بندی×normal/SSE، traceها، مرجع‌ها و rawنتیجه در `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\live-results.md`؛ خلاصه ماشینی `final-summary.json`؛ checkpoint `progress.md`.

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| اصلاحات وگیت146، داده واقعی/count/Context/note/writer درنمونه جدا | UTC، مالکLead، latest/countهایSSE، مرورگر و انتقال | شاهدRawView/سقفستون و ناپایداریprovider | نخست شاهدفنیUTC، سپس scopeمالکLead؛ ادامه تست‌های مسدود درپنجرهproviderپایدار وپسازگیتکامل، تعویضهماهنگ |

### نتیجه قابلیت‌ها روی build جاری

| سناریو | normal | HTTP SSE | مرجع/حد شاهد |
|---|---|---|---|
| مفهوم، قابلیت‌ها و اجتماع وضعیت؛ هرکدام3صورت‌بندی | PASS | PASS | snapshot مجاز؛ predicate واقعی و ترتیب مجاز ابزار با SQL مستقل |
| پاسخ/ضمیر، مالک اولی و پیشنهاد صریح؛ هرکدام3صورت‌بندی | PASS | PASS | ID سروری، خواندن تازه، HMAC ورودی نویسنده/transport و notes_state؛ تأیید کیفیت متن هنوز مالک |
| نام مبهم → مشتری → count؛3صورت‌بندی | PASS | PASS | lookup یکتا، CustomerId/type و aggregate مستقل؛ options در API حاضر بود |
| مشتری → فهرست → بازها → اولویت → ردیف2 → آخرین یادداشت | PASS | PASS | ترتیب/ID ثابت، متن واقعی note با پنج فیلد مجاز؛ DocumentBody خوانده نشد |
| کل/برنده فرصت و کل/باز سرنخ | PASS | NOT RUN | count مستقل در همان source و نگاشت خود موجودیت |
| تعداد کل تیکت | PASS | NOT RUN | aggregate مستقل؛ عدد تاریخی مالک ثابت فرض نشد |
| آخرین تیکت | BLOCKED: Gemini timeout، صفرSQL | NOT RUN | پذیرش نسخه قبلی به نسخه جاری تعمیم داده نشد |
| امروز؛3صورت‌بندی | BLOCKED منبع، صفرSQL واقعی | BLOCKED منبع؛ live NOT RUN | مرزها فقط در fixture آزموده شدند؛ UTC واقعی این نما احراز نشد |
| آخرین سرنخ با نام/شرکت و مالک | BLOCKED سقف ستون + یک timeout واقعی | BLOCKED؛ live NOT RUN | OwnerIdName منطقی است؛ owner/user/team حدس زده نشد |
| مرورگر مالک | NOT RUN | NOT RUN | API و unit/build جای مشاهده مرورگر نیستند |

### حدود شمارنده و معیار مرجع

سقف240native و130generation، guard فرایند تستی runtime است؛ reference client جدا را به‌تنهایی محدود نمی‌کند. درایور برای هر batch از ledger مشترک، سقف220native شامل preflight/reference و125generation و96chat دارد؛ core159native/77generation/65chat بود. افزایش242native برای کل عمر همین build، مجموع چند batch و startup است و به معنی نقض سقف یک batch نیست. شمارنده693 ماندگار است؛ سهمیه تجمعی مالک یا claim تازه‌ای ساخته یا تغییر داده نشد.

مرجع قدیمی union، CreatedOn DESC را بدون درخواست صریح و بدون default_sort کاتالوگ فروش فرض کرده بود. شکست حفظ شد؛ SQL محصول عوض نشد. مرجع جدید فقط دو ترتیب قطعیِ ابزارهای موجود را اعتبارسنجی می‌کند و SQL مستقل خود را با همان ترتیب می‌نویسد. برای latest، ID-only همچنان با assertion رد می‌شود. این PASS، یکسان‌بودن ترتیب پیش‌فرض تمام ابزارها را ادعا نمی‌کند.

هیچ درخواست مدل پس از timeout تکراری نهایی ارسال نشد. خطاها نقص کلید یا نامعتبرشدن مجوز SQL را ثابت نمی‌کنند. شمار179، تلاش transport تولید مدل است؛ model discovery/status HTTP در آن ادغام نشده و هزینه/توکن کل اندازه‌گیری نشده است.


## ادامه مشاهده‌شده ۲۰۲۶-۱۱-۰۴

محصول `2a11234`، build `944ddf458443000b`، PID `14016`، scope بدون تغییر. گیت تازه148روش/15فایل با منع SQL/provider/network واقعی پاس و hash منبع برابر است؛ صرفاً از گیت قدیمی استفاده نشد. استقرار فقط18004 است.

نقص جدید در status خواندن با شماره و انتقال current، با trace و تست قرمز بازتولید و در همان هماهنگ‌کننده/ذخیره نشست اصلاح شد. فقط نتیجه مجاز و یکتا current می‌سازد؛ duplicate، ID مدل، افزودن scope و SQL دلخواه مجاز نشدند. SQL و provider پیش‌فرض/مجوز تغییر نکردند.

نتیجه همین build: `{"PASS": 35, "FAIL": 0, "BLOCKED": 12}` در47chat؛ provider transports51، native154. normal/SSE، مرجع مستقل، یادداشت واقعی، HMAC نویسنده و دقیق‌تر SSE بررسی شدند. هرSSE یکdone؛ browser مالکNOT RUN. جزئیات وtraceها در `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\resume-final-20261104.md`.

Incident VIEWDEFINITION=0 وIncidentBase SELECT=0؛ LeadBase.OwnerId/OwnerIdType columnSELECT=0، از بررسی readonly واقعی. DateTimeBehavior در شاهد قابل دسترس احراز نشد؛ نبود آن به‌تنهایی دلیل انسداد نیست. تاریخ/مالکLead با صفر dataSQL BLOCKED ماندند؛ برای سبزکردن تست، guard یا مجوز تغییر نکرد. محدودیت توضیح مستقیم تیکت با شماره، جدا و حل‌نشده ثبت است.

مصرف این ادامه: native248، model-transports74، chat69، HTTP retry0؛ failed native0 زیرمجموعه است. ledger693→941؛ دسته‌ها `{"lookup": 8, "metadata": 6, "preflight": 128, "product": 47, "reference": 59}`. تاریخچه قبلی حفظ شد. پنل18001 همچنان بدون انتقال است؛ تکمیل کامل مرحله یا MVP اعلام نمی‌شود.

`transport-and-context-witness-20261104.json` شاهد پالایش‌شده قبل/بعد است: current قبل از هر دو نویسنده جدید حاضر، چهار transport واقعی Gemini با پاسخ200، SQL مقید و پارامترهای نوعی، و HMAC ورودی ثبت شدند. مدل دقیق در پاسخ API با پروفایل انتخابی Gemini3.5 برابر بود؛ sink عمومی نام مدل جایگزین را `other` ثبت می‌کند و از آن به‌تنهایی مدل دقیق استنباط نشد. متن/ردیف/ID واقعی در شاهد ذخیره نشده است.
