# phase1-schema-narrative-20261113 · ۲۴ آبان ۱۴۰۵
- بخش خواندنی و مدیریت اسکیما تحویل شد. دو تطبیق زندهٔ متن با جدول ناموفق بود و کامیت توضیح روان برگشت.
- 18004 روشن · PID `7700`، build `1daafa56d6312256`، نسخهٔ فعال `v0` پس از rollback.
- Account در کشف شیء فهرست نشد. برچسب و رابطهٔ Dynamics به علت دسترسی منبع خالی ماند.
- امین صبح تب مدیریت اسکیما و زنجیرهٔ «لیست کن ← سومی» را در مرورگر و [مرجع Reader](ssms-phase1.sql) را در SSMS بررسی کند.
- برگشت کامل از همین worktree · `git revert --no-edit e171e8c 7f971d1 ac77b3a be3fbfa`، سپس `$env:SCHEMA_BUILDER_ENABLED='false'; $env:FLUENT_ANSWER_ENABLED='false'` و `launch_b.py stop` / `start` در همان PowerShell.

## دسترسی Reader
| شیء | HAS_PERMS_BY_NAME | SELECT TOP 1 |
|---|---:|---|
| sys.tables، sys.views، sys.columns | ۱ برای هرکدام | یک ردیف |
| dbo.StringMap، dbo.StringMapBase | ۰ برای هرکدام | رد 42000؛ 1065 و 1033 نامعلوم |
| MetadataSchema.Entity، Attribute، Relationship، LocalizedLabel | ۰ برای هرکدام | رد 42000 |
| dbo.ActivityPointer، SystemUser، Account، Contact، Quote | ۰ برای هرکدام | رد 42000 |
| dbo.Opportunity، Incident، Invoice، Lead | ۱ برای هرکدام | یک ردیف |
اتصال اپ مجوز ستونی Account را برای تلفن دارد. کشف اسکیما به مجوز SELECT سطح شیء محدود است. متن رکورد یا تلفن در خروجی آزمون ثبت نشد.

## نسخه و اجرا
- تگ `demo-safe-20261113-prephase1` → `397c9d038e4ad91e1f540b5ef88d564081e3a8c8`. پیش از تغییر PID `19348`، build `1d353531c439875d`. کامیت fluent-answer-20261113 پیدا نشد.
- `be3fbfa9cf1aa12b4acadcb754043cba8bb51140` · backend: core/config.py، services/chat_service.py، sql_agent/{owner_provider,owner_session}.py، text2sql/{fluent_answer,live,service,understood_engine}.py، owner_18004_defaults.py، test_fluent_answer.py · frontend/src: components/{ChatPanel,FluentAnswer}.jsx، services/api.js.
- `ac77b3a414a8c6ffd46b8589ab40a9da1c36351f` · backend: core/config.py، sql_agent/{owner_provider,owner_session}.py، text2sql/{live,understood_engine,schema_manager,schema_metadata,schema_routes}.py، owner_18004_defaults.py.
- `7f971d19adc32934051a673dd87bff3e7bc84a4f` · frontend/src: components/{AppSidebar,ChatPage,SchemaBuilderPanel}.jsx، services/api.js، styles/demo.css. مسیر ماژول‌های پایتون بالا زیر `backend/app` است.
- `e171e8c11414e57bad98a4c6769b9a51a2a6c3a1` · برگشت همهٔ فایل‌های کامیت اول با حفظ فراخوانی معنایی مشترک و مسیر اسکیما. `git status` تمیز.
- محیط نهایی · GEMINI_KEY_FROM_ENV، TEXT2SQL_ENABLED، UNIFIED_CHAT_ENABLED و SCHEMA_BUILDER_ENABLED=true، OFFLINE_RULES_ENABLED=false. FLUENT_ANSWER_ENABLED=true ارسال شد و با برگشت کد اثر ندارد.
- همان PID و build · `provider_transport_completed=200` برای `gemini-3.5-flash-lite`، ۰۰:۴۱:۳۸ تهران، trace `84a19755e126`.

## آزمون زنده · زمان تهران
| سناریو | ساعت | request id چت / توضیح یا درخواست اسکیما | نتیجه و گارد |
|---|---|---|---|
| کشف Incident | ۰۰:۲۵:۲۰ | `f07ff90b690849239df6c4d24f07f3b2` | Incident یافت شد |
| کشف Account | ۰۰:۲۵:۲۱ | `a33bd4b8ebd14f5cb266fef382f8a61a` | فهرست خالی |
| درخواست بی‌نشست | ۰۰:۲۵:۲۱ | trace `1f901bea87db` | 403 |
| ستون‌های Incident | ۰۰:۲۵:۲۳ | `28c31f072cd14c9fadba87d884323644` | ۱۴۶ ستون |
| پیش‌نویس | ۰۰:۲۵:۳۱ | `9a0461c8b7de40d98ad3f7be97dd68da` | سه سؤال، صفر رد؛ Gemini پس از 503 پاسخ 200 داد |
| فعال‌سازی و بارگذاری پس از restart | ۰۰:۲۵:۳۳ / ۰۰:۲۶:۳۹ | `1469e66c801c4efe97ab9d573da55b13` / `9d197f59182c452aa17957978dfdaa73` | v1 |
| v1 چت با توضیح · شمارش، لیست، سومی | ۰۰:۲۶:۴۴–۰۰:۲۶:۵۹ | `d9ba473d56124027a6a28b48452a1fe4` / `fbd7f9808daf42ccaaf10fe49f74162f` / `178b2b6656c544ab91f7f7a43ebc9ef3` | ۱۲، ۱۲ ردیف، جزئیات سوم؛ هر سه گارد پذیرفت |
| v1 پنج مشتری، فرصت، تلفن | ۰۰:۲۷:۱۰–۰۰:۲۷:۲۸ | `0248ad8d04474552b4425cfe7e291b7f` / `ace691dabb73406fb0fe2ca580d56e85` / `22d4970ee6c64759a1b0be0c07b0e5cf` | ۵ ردیف، ۳۵، یک ردیف؛ گارد پذیرفت |
| v0 rollback، شمارش، لیست، سومی | ۰۰:۲۷:۳۱–۰۰:۲۷:۴۹ | `8e49066cd57a4cab8e40934755bff949` / `e2f29457388d4adb8afdf80a82b94687` / `4c8fda63315441359ffa4ea6f6f5788a` / `9317a0923d184837b60c46ebbdcc74c9` | v0، ۱۲، ۱۲ ردیف، جزئیات سوم؛ گارد پذیرفت |
| v0 پنج مشتری و فرصت | ۰۰:۲۷:۵۸ / ۰۰:۲۸:۰۵ | `25ce85c0755c4e3aa6bdbe2f59a4b81a` / `a61f8b39dfd24e73bfd35980e988de94` | ۵ ردیف و ۳۵؛ گارد پذیرفت |
| v0 تلفن و تکرار | ۰۰:۲۸:۱۷ / ۰۰:۳۳:۲۵ | `1a3c366c5f36417ebe0f65e3cabe24f8` / `d8fc2ac4e25740af8edd4686f94e6493` | 429 بدون گارد؛ پس از ۵ دقیقه یک ردیف و گارد پذیرفت |
| Edge پیش از revert | ۰۰:۳۵:۴۷ | `c96ed073-daa0-4d39-924e-4d40de1ef2a5` / `08b76283466544c98f933822c2cce180` | SSE، جدول و کپی SQL پیش از توضیح؛ گارد پذیرفت |
| تطبیق پنج مشتری، دو بار | ۰۰:۳۸:۲۵ / ۰۰:۳۹:۲۴ | `f8abb359b4b94e3a9ff2591d0f957a02` / `b55e1f205482477081ddcdcc7d0fdfdb` | جدول برابر Reader؛ گارد پذیرفت ولی اعداد متن با جدول برابر نبود |
| تطبیق فرصت، دو بار | ۰۰:۳۸:۴۱ / ۰۰:۳۹:۱۴ | `158463b87dd844fbbbe3e2a57ab4efc3` / `8af65f089ba144a7b0e9dab84e5e6d1f` | جدول برابر Reader؛ گارد پذیرفت ولی متن اعداد توزیع خام را هم آورد |

### build نهایی پس از برگشت توضیح · گارد توضیح اجرا نمی‌شود
| سناریو | ساعت تهران | request id | نتیجه |
|---|---|---|---|
| شروع، ستون‌ها، پیش‌نویس، فعال‌سازی | ۰۰:۴۱:۳۱–۰۰:۴۱:۴۰ | `aa273f8fc54d4f54a842b0ba76556243` / `6aa76ead5c0e4a8d9e4c068a448d3acf` / `4469445e409c4a2f91b2911140f3d28e` / `a3b1f3206f644c6eb4691a4308d7c155` | ۱۴۶ ستون، سه سؤال، صفر رد، v2 |
| v2 شمارش، لیست، سومی | ۰۰:۴۱:۴۶–۰۰:۴۱:۵۴ | `68d2105a56c9469f91893a29f2894ab7` / `4b9365d0e7a64a61bde6702d74678640` / `ce0a7e7365f24b828abc7814353751bc` | ۱۲، ۱۲ ردیف، جزئیات سوم |
| v2 پنج مشتری، فرصت، تلفن | ۰۰:۴۲:۰۴–۰۰:۴۲:۱۷ | `a8cfc1d81d6d4be8a32df5e972045471` / `e6910e12fd2e4641b0b7d48b7c175b4e` / `67031ed640fa409ca5a9a6745a93560f` | ۵ ردیف، ۳۵، یک ردیف |
| rollback و تکرار پنج مشتری، فرصت و تلفن | ۰۰:۴۲:۱۷–۰۰:۴۲:۴۱ | `0cd2c86ae0e0490fbae2483169861d3f` / `95bb764c38ac4aefa0418afcefe64005` / `ebd55d455d7c4950bf7ec9d7ad17076d` / `13d9e5c91fd84c61a38c8ee312c629e7` | v0، ۵ ردیف، ۳۵، یک ردیف |
| v0 شمارش، لیست، سومی | ۰۰:۴۴:۱۳–۰۰:۴۴:۲۱ | `e90d24f71fce46abbbd3da1fab505e68` / `774a8ac557a54561be67e0d6466a2779` / `26efb17b276e4991ae1ddaa89a7be9f2` | ۱۲، ۱۲ ردیف، جزئیات سوم |

## تصمیم‌های من و موارد باز
- نسخه‌ها در `worktree/data/schema_v{N}.json` هستند. فقط واژگان تأییدشدهٔ منابع موجود به فهم مدل می‌رسند. گارد اجرا، قواعد مالک و سایر جدول‌ها از نسخهٔ پایه حفظ شدند. دستور برگشت کامل در کپی موقت آزموده شد و اختلاف با تگ صفر بود.
- برای برگشت توضیح، شناسه‌های خام و کدهای توزیع را در متن مشاهده کردم. پیش از برگشت، ۱۸ تست هدفمند و build رابط اجرا شدند. پس از برگشت، ۱۶ تست هدفمند اجرا شدند. سه شکست آزمون‌های قدیمی provider/catalog روی تگ پایه هم بازتولید شد.
- Edge روی build نهایی تب اسکیما، ستون Incident و نتیجهٔ خالی Account را نشان داد · traceهای `6c25f4ad1bba`، `89f125891033` و `4791c924e344`. بدنهٔ دو batch مرجع با Reader اجرا شد. پذیرش دستی SSMS و مرورگر با امین است.
