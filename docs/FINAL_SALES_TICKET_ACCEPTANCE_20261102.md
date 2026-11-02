# پذیرش نهایی قابلیت‌های فعلی — checkpoint پیش از ENROLL مالک

**تکمیل جزئی؛ مرحله C2 منتظر صدور مجوز توسط خود مالک است.** پذیرش زنده، runtime جدید و مرورگر هنوز PASS نیستند. این سند با گزارش پس از اجرای زنده تکمیل خواهد شد؛ آماده‌شدن review، ثبت مجوز نیست.

## A — احراز فعلی و تغییر لازم

شروع فقط‌خواندنی: **2026-11-02T18:55:54Z / 22:25:54 Asia/Tehran**. branch برابر `codex/sales-ticket-stage2` و HEAD آغاز `ed49ac7` بود؛ اصلاح‌های `61f6bf5` و `5773278` حاضرند. diff اجرایی تازه، staged، lock یا عملیات ناتمام Git دیده نشد. تغییر قبلی `scope-comparison.json` پایان‌خطی است و `scratch/` ناشناس دست‌نخورده و خارج commit ماند؛ script ناشناس اجرا نشد.

چهار source mismatch قبلی فقط diagnostics ۴۲۹ هستند: provider و trace، جمع‌آوری headerهای مجاز؛ log، پالایش دوباره؛ `chat_service.py`، انتقال همان diagnostic به metrics خصوصی، بدون تغییر plan یا payload مدل. سه اصلاح Account list، latest و تکمیل pending حفظ شدند. ترتیب مسیر، policy و محدودیت شواهد در [گزارش قبلی](PANEL_REMAINING_ACCEPTANCE_20261102.md) آمده است؛ بازبینی فعلی تغییر دیگری در routing/compiler/validator/context نیافت.

در **18:58:36 UTC**، مجوز قبلی واقعاً `AUTHORIZATION_EXPIRED` بود: شروع 09:51:07.471448 و پایان 13:51:07.471448 UTC همان روز، برابر تهران 13:21:07 تا 17:21:07. ledger همان **۴۴ خودکار، صفر مالک، سقف ۵۰+۱۰** را داشت؛ preflight=۲۶، lookup=۲، metadata=۱، product=۱۰، reference=۵، failed=۰ (زیرمجموعه). scope، digest ثبت‌شده، pinهای DSN/profile/هویت Windows و ACL خصوصی مطابق بودند. این بررسی با audit منع نوشتن/شبکه/process و بدون SQL/provider انجام شد.

سرویس منقضی PID 13568 با CommandLine و زمان ایجاد همان wrapper قبلی احراز شد؛ نسخهٔ دقیق کد بارشده attestation نداشت. پس از گیت و commit اصلاح، فقط همان فرایند در **19:13:11 UTC** متوقف شد؛ پورت ۱۸۰۰۱ آزاد است. readiness تازه ادعا نمی‌شود. راه‌اندازی بعدی فقط از launcher رسمی خواهد بود. اثر توقف: نشست و Context فرایند قبلی دیگر قابل استفاده فرض نمی‌شوند.

## B — اصلاح محدود سیاست بودجه

commit مستقل محصول/تست: **`6140d3f5a6620e5d77ea8c82fe3538fa8dfdd517`**.

منشأ مانع در کد احراز شد: `SqlBudget.initialize/_checked/reserve` سقف ۵۰+۱۰/۶۰ را ثابت داشت؛ `owner_enrollment.review_document` همان سقف را اعلام می‌کرد. تغییر محدود:

- `sql_budget.approved_limits`: فقط دو envelope مشخص ۵۰+۱۰ و ۱۵۰+۵۰ مجازند؛ arbitrary یا بالاتر رد می‌شود. constructor بدون limits، برای سازگاری همان legacy را نگه می‌دارد.
- صدور رسمی، limits خودِ review را به `SqlBudget` می‌دهد. `registered_budget` نیز limits را از scope ثبت‌شدهٔ همان مجوز می‌خواند. ledger باید دقیقاً با آن برابر باشد؛ بازکردن ledger کوچک با انتظار بزرگ fail-closed است. schema ledger و counterهای موجود تغییر نکردند.
- guard جمع و سهم‌ها از همان limits صادرشده استفاده می‌کند؛ رزرو اتمیک پیش از native send، failure/retry، phase، expiry، ACL، fingerprint، pinها و timeout همان مسیر سابق‌اند. هیچ مجوز موجودی ارتقا نیافت.
- فقط متن quota در launcher و عدد remaining در metrics از limits صادرشده خوانده می‌شوند. تأیید شخصی ENROLL/OWNER RESERVE، ورودی ترمینال، preflight، cache و reuse تغییر نکردند. `test_stage2_security` فقط review مصنوعی را با فیلد limits واقعی صریح کرد؛ assertion حذف یا ضعیف نشد.

گیت نهایی با **Python 3.12.7** و bootstrap موجود `-I -S -B`: **۱۲۰ تست در ۱۵ فایل PASS**، همهٔ guardها `denied={}` و صفر failure/error/skip. bootstrap پیش از اجرا بازبینی شد: env پاک، dotenv خنثی، منع SQL/native connect، شبکه/provider، فایل حساس و process واقعی؛ فقط output مصنوعی قابل نوشتن است. source_hashهای گیت با فایل‌های commit برابرند. گیت کل مخزن ادعا نمی‌شود؛ build واقعی تازه اجرا نشد، اما orchestration اصلی launcher، readiness، auth و نشست با mock/ASGI آزموده شدند. build استاندارد UI جزو startup رسمی مالک است.

| suite واقعی | تعداد |
|---|---:|
| test_owner_acceptance_budget | ۹ |
| test_stage2_security | ۱۵ |
| test_stage2_http_quota | ۱ |
| test_owner_launcher_diagnostics | ۴ |
| test_stage2_fixture_launcher | ۶ |
| test_local_auth_experience | ۳ |
| test_sql_agent_local_owner_session | ۱۴ |
| test_stage2_auth | ۱ |
| test_mvp_catalog | ۵ |
| test_panel_response_repairs | ۷ |
| test_shared_conversational_agent | ۷ |
| test_owner_live_repairs | ۶ |
| test_stage2_owner_tools | ۱۱ |
| test_provider_rate_diagnostics | ۶ |
| test_golden_questions_contract | ۲۵ |

تست جدید ابتدا قرمز بود (عدم پشتیبانی constructor/صدور سقف جدید). اکنون صدور رسمی با preflight مصنوعی ۱۳تایی، builder واقعی review، بازشدن مجوز legacy، جلوگیری از افزایش سقف، مرز native در ۱۵۰ و ۲۰۰، failed attempt، expiry/scope، claim شخصی و orchestration launcher آزموده شده‌اند. هیچ fixture واقعی CRM یا کلید مدل استفاده نشد.

## C — review رسمی و برنامه مصرف

با فرمان موجود `launcher.bat --review-enrollment`، فایل **خارج Git** در `C:\Lunatech\review_out\dynamics-final-live-20261102\enrollment-review.json` تولید شد. ابزار رسمی نوشت: `No SQL submitted; no authorization registered.` سپس document کامل با builder رسمی مقایسه شد، درحالی‌که connect SQL و network/process صریحاً مسدود بودند. byteهای فایل مجوز و ledger قبل/بعد این اعتبارسنجی برابر بودند.

- `scope_hash`: **`f99cd2174ad464cfed12395be2ade2c76f92af5087e93eae34f6eb25ce2a7edd`**؛ همان دامنهٔ هشت‌منبعی، بدون ستون یا JOIN تازه.
- `review_hash`: **`116fc42a969ad8ca0fd74fed1a3938e49665fc9bcea21057c75b4654fa7e0e14`**؛ تغییر review به‌علت بودجهٔ رسمی ۱۵۰+۵۰ است، نه توسعهٔ داده.
- DB/account: LunaGroup_MSCRM / lunatech_local_reader؛ readonly؛ timeout حداکثر ۱۵ ثانیه؛ حداکثر چهار ساعت از پنجرهٔ رسمی. **مجوز تازه هنوز ثبت نشده؛ زمان آغاز/پایان تازه ساخته نشده است.**
- provider: api.groq.com / openai/gpt-oss-120b؛ policy محدودتر `existing_minimal_payload_no_crm` حفظ شده. تصمیم مالک در DECISIONS ثبت است؛ سند تازه‌ای برای قرارداد/اقامت دادهٔ سازمانی یافت/تأیید نشد و ادعای رعایت الزام بیرون از اسناد نمی‌شود. ACL reader مالک به همهٔ کاربران Dynamics تعمیم داده نمی‌شود.

### برآورد پذیرش، نه تضمین مصرف

`verify_execution_connection` برای **هر اتصال فیزیکی تازه** چهار بررسی هویت/سرور/دیتابیس/نقش و ۹ بررسی permission ستون دارد: ۱۳ ارسال. این هزینه مربوط به هر query نیست. reference از یک client مستقلِ رسمی readonly با همان مجوز/ledger و validator استفاده خواهد کرد؛ دسترسی ad hoc به client داخلی محصول یا تغییر reuse/preflight مجاز نیست. اگر احراز runtime مستلزم relaunch کنترل‌شدهٔ launcher باشد، هزینه‌اش نیز منظور شده است.

| بخش | خودکار SQL برآوردی | توضیح |
|---|---:|---|
| ENROLL و startup رسمی | ۱۳ | همان preflight client به build می‌رسد؛ unit orchestration آزموده شد |
| relaunch کنترل‌شده در صورت لزوم احراز runtime | ۱۳ | حذف کنترل یا reuse تازه‌ای طراحی نمی‌شود |
| اتصال مستقل مرجع | ۱۳ | همان ledger و actor خودکار؛ نه حساب دیگر |
| OptionSet و کشف محدود دادهٔ مناسب | ۵ | metadata=۱ و حداکثر چهار discovery/lookup؛ نبود نمونه، واکشی وسیع را مجاز نمی‌کند |
| چهار شمارش فروش normal و SSE | ۸ محصول + ۴ مرجع | مرجع گروهی مستقل، scope و زمان قابل مقایسه |
| رفع ابهام کامل normal و SSE | ۸ lookup/product + ۲ مرجع | حدود سه پیام برای هر مسیر؛ نه یک query |
| مشتری تا note در هر دو مسیر | ۱۸ lookup/product + ۸ مرجع | ترتیب، ID منتخب، current و timestamp/tie-breaker؛ تعداد برآوردی به داده بستگی دارد |
| Account فعال و latest در هر دو مسیر | ۴ محصول + ۴ مرجع | فهرست محدود و ترتیب قطعی |
| ذخیرهٔ احتیاطی برای تکرار مجاز/هزینه پیش‌بینی‌نشده | ۲۰ | افزایش خودکار سقف مجاز نیست |
| مجموع برنامه | **۱۲۰ از ۱۵۰** | ۳۰ headroom؛ کافی‌بودن تضمین نمی‌شود |

برآورد مدل حدود ۳۰ تا ۳۴ درخواست، حداکثر یک درخواست تکرارِ مجاز اضافه است؛ شمارندهٔ HTTP، provider و native SQL جدا خواهند بود. فاصله‌گذاری اولیه در نبود شاهد provider صرفاً احتیاط است، نه تضمین RPM/TPM. درایور پذیرش و احراز runtime مرحله D/E هنوز اجرا/پذیرفته نشده‌اند؛ جزئیات عملی آن‌ها پس از ثبت معتبر و پیش از هر SQL سناریو دوباره بررسی می‌شود.

اولین سؤال واقعی «تعداد کل فرصت‌ها» خودِ بررسی provider است؛ probe جدا ارسال نمی‌شود. در ۴۲۹، مراجع وابسته اجرا نمی‌شوند. retry محصول تغییر نمی‌کند؛ تکرار در driver فقط با header عددی معتبر حداکثر ۱۰ ثانیه، خاتمهٔ واقعی درخواست، اثبات ایمنی state/version/pending و بودجه/مهلت ممکن است. اگر این شواهد فراهم نشد، تکرار انجام نمی‌شود. سقف کل یک تکرار است؛ ۴۲۹ بعدی، header نامعتبر یا انتظار طولانی‌تر، مدل‌های بعدی را BLOCKED می‌کند. هر منطق retry تازهٔ driver پیش از استفاده مصنوعی آزموده خواهد شد.

### اولین اقدام مالک — تنها مرز ضروری فعلی

```powershell
& 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\launcher.bat' --enroll-review 'C:\Lunatech\review_out\dynamics-final-live-20261102\enrollment-review.json'
```

review را محلی بررسی و عبارت نمایش‌داده‌شده را شخصاً در همان ترمینال تایپ کنید؛ در چت ارسال نکنید. اثر فرمان: preflight readonly بودجه‌دار، سپس ثبت owner.bin/ledger جدید با حفاظت موجود، build معمول و راه‌اندازی loopback/ورود یک‌بارمصرف. این کار نوشتن در CRM نیست. خروجی غیرحساس مورد انتظار پس از موفقیت: پیام آماده‌شدن پنل؛ خطا باید با code مشخص گزارش شود. پس از بازشدن پنل، پیش از شروع سؤال‌های دستی نتیجهٔ startup را اعلام کنید تا ثبت واقعی و نسخه/بودجه دوباره احراز شوند. سهم محفوظ هنوز claim نشود؛ مرحله خودکار باید ابتدا تمام یا متوقف شود.

## H — مرز پوشش مصوب موجود

**کامل‌بودن پوشش تمام نیازمندی‌های مصوب احرازنشده است.** منبع تصمیم، درخواست‌های همین مأموریت و تصمیم‌های ثبت‌شدهٔ DECISIONS/کاتالوگ موجود است. ستون «مجوز» در جدول به سقف قابل بررسی/پیشین اشاره دارد؛ مجوز فعلی منقضی و همهٔ خواندن زنده تا ENROLL مسدود است. metadata، اجازهٔ SELECT، مسیر executable و پذیرش واقعی چهار سطح مستقل‌اند.

| نیاز / منبع تصمیم | جدول و فیلدهای واقعی منتخب از review | رابطه / تعریف و metadata | مجوز / مسیر اجرایی | شاهد زنده و شکاف |
|---|---|---|---|---|
| تیکت و رفع ابهام؛ سه اصلاح مالک | dbo.Incident: IncidentId, CustomerId, CustomerIdType, OwnerId, OwnerIdName, CreatedOn, StateCode, StatusCode, PriorityCode | incident_customer_account، many-to-one؛ scope typed؛ latest با CreatedOn/IncidentId؛ نام مالک از Incident و یکتایی ID، نه حدس user/team | ۱۵ ستون در سقف؛ coordinator→ابزار مشترک→validator→executor | آفلاین جدید PASS؛ live این نسخه NOT RUN |
| مشتری حقوقی فعال؛ اصلاح قبلی | dbo.Account: AccountId, Name, StateCode | رابطه از CustomerId+discriminator؛ Account list مستقل محدود با metadata فعال و ترتیب قطعی | ۱۲ ستون؛ فقط list/lookup فعلی، نه تمام سؤال‌های مشتری | قبلاً 61f6bf5 شاهد HTTP داشت؛ پذیرش تازه باز |
| مشتری حقیقی؛ مرجع ضروری | dbo.Contact: ContactId, FullName, ParentCustomerId, StateCode | metadata چندنوعی وجود دارد؛ JOIN Contact تازه فعال نیست | ۱۲ ستون سقف؛ شناخت dependency، نه مجوز سؤال عمومی مستقل | metadata-only برای قابلیت‌های خارج مسیر؛ تازه اجرا نشد |
| مرجع کاربر | dbo.SystemUser: SystemUserId, FullName, IsDisabled | type مالک از نام/ID حدس زده نمی‌شود؛ مسیر owner فعلی از تیکت می‌خواند | ۹ ستون سقف؛ حضور منبع به معنی عملیات عمومی روی کاربر نیست | نقش مستقل SystemUser live احراز نشده |
| معنی وضعیت همان سازمان | dbo.StringMapBase: ObjectTypeCode, AttributeName, AttributeValue, Value, LangId, StringMapId | کلید کامل entity/attribute/value/language؛ تطبیق fresh پیش از فیلتر زنده | ۶ ستون؛ metadata lookup مجاز در همان سهمیه | مقدار fixture، شاهد سازمان نیست؛ drift به تصمیم/توقف منتهی می‌شود |
| آخرین یادداشت current | dbo.AnnotationBase: ObjectId, ObjectTypeCode و پنج فیلد AnnotationId, Subject, NoteText, CreatedOn, IsDocument | قرارداد standalone_annotation؛ current معتبر؛ CreatedOn DESC, AnnotationId DESC؛ متن خالی و پیوست جدا؛ DocumentBody ممنوع | ۹ ستون سقف؛ محتوای note فقط همان پنج فیلد | نبود note با مسیر موفق متن یکی نیست؛ live تازه باز |
| شمارش فرصت | dbo.OpportunityBase: OpportunityId, StatusCode, CreatedOn | بدون JOIN؛ COUNT دقیق در scope reader؛ معنی برنده از metadata معتبر، نه fixture | ۹ ستون؛ bounded count فعلی و validator | تست‌های قرارداد/ASGI PASS؛ ۴۲۹ تاریخی علت دقیق نامعلوم؛ live تازه باز |
| شمارش سرنخ | dbo.LeadBase: LeadId, StateCode, StatusCode, CreatedOn | بدون JOIN؛ بازِ StateCode با جدیدِ StatusCode یکی نیست | ۱۱ ستون؛ count/فیلتر فعلی؛ رابطه فرضی مشتری/فرصت اضافه نشد | live این نسخه NOT RUN |
| منابع تکمیلی قبلی | Quote/QuoteDetail، SalesOrder/Detail، Invoice/Detail، OpportunityProduct، Product، TransactionCurrency | فقط metadata موجود؛ شاخص مالی/ارز و پرداخت unknown / تصمیم مالک | خارج هشت source این review؛ pendingها غیرفعال | نبود دسترسی فعلی را با نبود داده یا الزام قطعی GRANT یکی نمی‌کنیم |
| فعالیت‌ها | ActivityPointerBase | metadata خام؛ بررسی permission در preflight مجوز query فعالیت نیست | خارج scope دادهٔ owner؛ فعال نشد | عدم پشتیبانی اجرایی این پایلوت |

۲۵ قرارداد موجود دست‌نخورده و در گیت این دور ۲۵/۲۵ سبزند؛ صورت‌بندی ناقص سؤال‌ها، metadata/router test و قابلیت پذیرفته‌شده یکی نیستند. [پیوست موجود](PANEL_GQ_APPENDIX_20261102.md) با سطح شاهد تاریخی خود حفظ است؛ همهٔ تأییدهای کسب‌وکار همچنان pending_owner_approval هستند. RAG در owner runtime در این مسیر unavailable است؛ ACL رکوردی عمومی و sync حذف کامل احراز نشده‌اند. RAG یا برنامه سه‌هفته‌ای تغییر نکرد.

## وضعیت توقف C2

| سناریو | normal | SSE | مرجع | مرورگر | نتیجه فعلی |
|---|---|---|---|---|---|
| فروش، رفع ابهام کامل، مشتری تا note | NOT RUN زنده | NOT RUN زنده | NOT RUN زنده | NOT RUN | BLOCKED: مجوز تازه ثبت نشده |
| رگرسیون سه اصلاح، note و isolation | PASS مصنوعی | PASS مصنوعی | fixture مستقل | NOT RUN | پذیرش واقعی تازه نیست |
| provider ۴۲۹ | درخواست تازه صفر | درخواست تازه صفر | — | — | علت دقیق تاریخی احرازنشده؛ تکرار تازه صفر |

| انجام‌شده با شاهد | باقی‌مانده | مانع | قدم بعدی |
|---|---|---|---|
| اصلاح سقف، حفظ legacy، commit مستقل و ۱۲۰ تست | ثبت واقعی پنجره ۱۵۰+۵۰ | تأیید شخصی مالک از مسیر رسمی | اجرای تنها فرمان C2 |
| review رسمی/تطابق کامل، پورت آزاد، بودجه‌ریزی | startup و اثبات کد بارشده | هنوز اجرا نشده | پس از ENROLL، کنترل مجوز/نسخه و سپس D/E |
| مرز نیازمندی و ۲۵ قرارداد مشخص | پذیرش HTTP/SSE، مرجع و مالک | runtime/grant/provider/data هنوز باید در live احراز شوند | ادامهٔ مشروط؛ هیچ PASS پیشاپیش ثبت نشود |

برای مرحله مالک، `launcher --claim-owner-reserve` مسیر رسمی موجود و گذار **یک‌طرفه و انحصاری** automatic→owner است؛ بعد از آن actor خودکار مجاز نیست. اکنون claim اجرا نمی‌شود. ۵۰ محفوظ متعلق به خود مالک است؛ چک‌لیست تقریبی فروش+رفع ابهام+مشتری/یادداشت+دو رگرسیون حدود ۱۶ تا ۲۲ SQL و چندین پیام دارد، نه شش query. با نیاز به reconnect، ۱۳ preflight دیگر نیز باید از سهم مربوط حساب شود. دعوت مرورگر فقط بعد از runtime/readiness، زمان، وضعیت provider و بودجهٔ معتبر انجام خواهد شد.

شواهد خارج Git: `C:\Lunatech\review_out\dynamics-final-live-20261102`؛ شامل `progress.md`، گیت red/green/final، `precommit.json`، `enrollment-review.json`، `review-verification.json` و `port-preparation.json`. مصرف این مأموریت تا C2: **صفر SQL و صفر provider واقعی**. مجوز تازه، موفقیت runtime، driver retry، build واقعی و تست مرورگر ادعا نشده‌اند. هیچ push/merge/reset/clean یا تغییر دیتابیس انجام نشد.
