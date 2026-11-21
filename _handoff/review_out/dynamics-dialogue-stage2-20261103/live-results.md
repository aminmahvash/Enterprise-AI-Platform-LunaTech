# ماتریس واقعی سؤال‌ها — مرحله دوم ایزوله

Build: `095b2f233dede962`؛ product `ecec1a5` و fixture `799b4a1`. نتیجه کل: **تکمیل جزئی؛ بدون انتقال۱۸۰۰۱**.

هر ردیف شاهد واقعی همان اجرای درج‌شده است؛ تکرارهای قبلی حذف یا به PASS تبدیل نشده‌اند. خطای provider، پذیرش قابلیت را BLOCKED می‌کند؛ raw_result واقعی نیز نمایش داده شده است. سؤال‌های مشتری به placeholder تبدیل شده‌اند.

| شاهد | سؤال/قالب | variant | مسیر | provider/model انتخاب‌شده | status/code | raw result | مرجع | trace |
|---|---|---|---|---|---|---|---|---|
| live-matrix-global-catalog.json | فهرست تیکت های باز | — | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `1f7566bff1ed` |
| live-matrix-global-catalog.json | تیکت اولی را توضیح بده | — | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `3d46cdbfb318` |
| live-matrix-global-catalog.json | فرصت برنده یعنی چی | 1 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `30ba02e2a8c7` |
| live-matrix-global-catalog.json | منظور از فرصت برنده چیست؟ | 2 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `198436007d7c` |
| live-matrix-global-catalog.json | فرصت برنده یعین چی؟ | 3 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `1a7013744ed3` |
| live-matrix-global-catalog.json | از چه جدول هایی میتونم سوال بپرسم؟ | 1 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `aeb53ff53f6b` |
| live-matrix-global-catalog.json | چه اطلاعاتی را پشتیبانی می‌کنی؟ | 2 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `9944c3993a7a` |
| live-matrix-global-catalog.json | از چه جدول هایی میتونم سوال بپرسمم؟ | 3 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `465f76bdbbc7` |
| live-matrix-global-catalog.json | فرصت های باز و برنده را لیست کن | 1 | HTTP_Normal | custom/openai/gpt-oss-120b | done  | PASS | تطبیق مستقل | `6c7ee796ed29` |
| live-matrix-global-catalog.json | فهرست فرصت‌های برنده یا باز را نشان بده | — | HTTP_Normal | custom/openai/gpt-oss-120b | generation_failed OPENAI_QUOTA | FAIL | SQL ندارد | `f381c46ca40a` |
| live-matrix-gemini.json | فهرست تیکت های باز | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `d89e2be85b1e` |
| live-matrix-gemini.json | تیکت اولی را توضیح بده | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `136cd6e9a30a` |
| live-matrix-gemini.json | فرصت برنده یعنی چی | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `c569691155be` |
| live-matrix-gemini.json | منظور از فرصت برنده چیست؟ | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `f2088827f8cb` |
| live-matrix-gemini.json | فرصت برنده یعین چی؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2d8b2e8c90b1` |
| live-matrix-gemini.json | از چه جدول هایی میتونم سوال بپرسم؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `3b72d7671f15` |
| live-matrix-gemini.json | چه اطلاعاتی را پشتیبانی می‌کنی؟ | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `3297988f67ba` |
| live-matrix-gemini.json | از چه جدول هایی میتونم سوال بپرسمم؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `d289a2b8ec16` |
| live-matrix-gemini.json | فرصت های باز و برنده را لیست کن | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `8f8790f60cec` |
| live-matrix-gemini.json | فهرست فرصت‌های برنده یا باز را نشان بده | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | FAIL | تطبیق نشد/پایان نیافت | `dda21bf7f2f5` |
| live-matrix-gemini-reference.json | فهرست تیکت های باز | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `93854dc1c63a` |
| live-matrix-gemini-reference.json | تیکت اولی را توضیح بده | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `9f66d32bc647` |
| live-matrix-gemini-reference.json | فهرست فرصت‌های برنده یا باز را نشان بده | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `989bc12f1e67` |
| live-matrix-gemini-reference.json | فرصت های باز و برنده را لیستت کن | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `85fb694347c9` |
| live-matrix-gemini-reference.json | امروز چند تیکت ثبت شده؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify date_configuration_unverified | BLOCKED | SQL ندارد | `f0973dfa7ffe` |
| live-matrix-gemini-reference.json | تعداد تیکت های امروز | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify date_configuration_unverified | BLOCKED | SQL ندارد | `38a31fc84fa2` |
| live-matrix-gemini-reference.json | امروز چند تیکت ثتب شده؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify date_configuration_unverified | BLOCKED | SQL ندارد | `aa5c4ccc3981` |
| live-matrix-gemini-reference.json | اخرین سرنخ از کیست؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | generation_failed GEMINI_TIMEOUT | FAIL | SQL ندارد | `c42c43c13645` |
| live-matrix-core.json | تعداد کل فرصت های فروش | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `4974c653f279` |
| live-matrix-core.json | فهرست تیکت های باز | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `7326275db9bf` |
| live-matrix-core.json | تیکت اولی را توضیح بده | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `4cdf71a34a54` |
| live-matrix-core.json | فهرست تیکت های باز | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `a4df3ea08435` |
| live-matrix-core.json | تیکت اولی را توضیح بده | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `b25813c982bb` |
| live-matrix-core.json | چه جوابی بهش بدم؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `8fcedd8310ae` |
| live-matrix-core.json | چه پاسخی به این تیکت بدهم؟ | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `014a2d04f8f4` |
| live-matrix-core.json | چه جوابی به تکیت اولی بدهم؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `53fd5c3acddd` |
| live-matrix-core.json | مالک تیکت اولی کیست؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `bfd30ad10677` |
| live-matrix-core.json | مسئول اولین تیکت چه کسی است؟ | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `6fed609c2a3e` |
| live-matrix-core.json | مالک تکیت اولی کیه؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2f1f98cc61dd` |
| live-matrix-core.json | چه جوابی به تیکت اولی بدهم؟ | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `64a8144b3bc4` |
| live-matrix-core.json | برای اولین تیکت پاسخ پیشنهاد کن | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `0fa54623d9a5` |
| live-matrix-core.json | چه پاسخی به تکیت اولی بدهم؟ | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `143dec5ef8b4` |
| live-matrix-core.json | فهرست تیکت های باز | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `9d9997b0f006` |
| live-matrix-core.json | تیکت اولی را توضیح بده | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `67a2859b0724` |
| live-matrix-core.json | فرصت برنده یعنی چی | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `12df1b8e196a` |
| live-matrix-core.json | منظور از فرصت برنده چیست؟ | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `1279b575c490` |
| live-matrix-core.json | فرصت برنده یعین چی؟ | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `25fa18ccc857` |
| live-matrix-core.json | از چه جدول هایی میتونم سوال بپرسم؟ | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `8f30dc2029a4` |
| live-matrix-core.json | چه اطلاعاتی را پشتیبانی می‌کنی؟ | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `592ff043822a` |
| live-matrix-core.json | از چه جدول هایی میتونم سوال بپرسمم؟ | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `4e55b8cf440f` |
| live-matrix-core.json | فرصت های باز و برنده را لیست کن | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `8f7fb09ed670` |
| live-matrix-core.json | فهرست فرصت‌های برنده یا باز را نشان بده | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `1fc6ac798016` |
| live-matrix-core.json | فرصت های باز و برنده را لیستت کن | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `6ac1dd6373b0` |
| live-matrix-core.json | فهرست تیکت های باز | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `b7045d5b3d09` |
| live-matrix-core.json | تیکت اولی را توضیح بده | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `d26a04dd9477` |
| live-matrix-core.json | چه جوابی بهش بدم؟ | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `8fdf39dc7cb5` |
| live-matrix-core.json | چه پاسخی به این تیکت بدهم؟ | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `a8acc4ce7519` |
| live-matrix-core.json | چه جوابی به تکیت اولی بدهم؟ | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2dea16597c29` |
| live-matrix-core.json | مالک تیکت اولی کیست؟ | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `a42f3c9e71cd` |
| live-matrix-core.json | مسئول اولین تیکت چه کسی است؟ | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `71e90c650568` |
| live-matrix-core.json | مالک تکیت اولی کیه؟ | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `9859be676438` |
| live-matrix-core.json | چه جوابی به تیکت اولی بدهم؟ | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `bebfb93d7262` |
| live-matrix-core.json | برای اولین تیکت پاسخ پیشنهاد کن | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `96c082ed0eb5` |
| live-matrix-core.json | چه پاسخی به تکیت اولی بدهم؟ | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2b0b34a8ca5b` |
| live-matrix-core.json | تعداد تیکتهای {customer} | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `4fa4c99871d9` |
| live-matrix-core.json | مشتری | 1 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `43f06a7dc83a` |
| live-matrix-core.json | چند تیکت {customer} داریم؟ | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `d28558701583` |
| live-matrix-core.json | مشتری | 2 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `e3dc47cd25e3` |
| live-matrix-core.json | تعداد تکیتهای {customer} | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `3e6c37263d1e` |
| live-matrix-core.json | مشتری | 3 | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `76d3f890c416` |
| live-matrix-core.json | تعداد تیکت های شرکت «{customer}» | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `6d2cf2df4d9e` |
| live-matrix-core.json | فهرست تیکت های شرکت «{customer}» | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2489d3dbb502` |
| live-matrix-core.json | فقط بازها | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `1e52c68e035c` |
| live-matrix-core.json | بر اساس اولویت مرتب کن | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `fe0492a9077e` |
| live-matrix-core.json | ردیف دوم | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `6d8846df38e6` |
| live-matrix-core.json | آخرین یادداشتش چیست؟ | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done annotation_text | PASS | تطبیق مستقل | `dd66b381afe3` |
| live-matrix-core.json | تعداد تیکتهای {customer} | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `f1bbbfb6cd50` |
| live-matrix-core.json | مشتری | 1 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `f90dfb81a486` |
| live-matrix-core.json | چند تیکت {customer} داریم؟ | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `7b8bd59fa1bd` |
| live-matrix-core.json | مشتری | 2 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `1d38d86244f4` |
| live-matrix-core.json | تعداد تکیتهای {customer} | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | clarify role_ambiguous | PASS | تطبیق مستقل | `50edfd6a306d` |
| live-matrix-core.json | مشتری | 3 | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `6a600b7c1915` |
| live-matrix-core.json | تعداد تیکت های شرکت «{customer}» | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `bb637c685964` |
| live-matrix-core.json | فهرست تیکت های شرکت «{customer}» | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `66046c1a0d55` |
| live-matrix-core.json | فقط بازها | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `2bf87188f9cb` |
| live-matrix-core.json | بر اساس اولویت مرتب کن | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `70ee95dc9986` |
| live-matrix-core.json | ردیف دوم | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `b08a8c00e7b6` |
| live-matrix-core.json | آخرین یادداشتش چیست؟ | — | HTTP_SSE | gemini/gemini-3.5-flash-lite | done annotation_text | PASS | تطبیق مستقل | `b88ff58adde8` |
| live-matrix-core.json | چند فرصت فروش برنده داریم؟ | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `72053e9d4686` |
| live-matrix-core.json | تعداد کل سرنخ ها | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `9cc0b56fc5c3` |
| live-matrix-core.json | چند سرنخ باز داریم؟ | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `c3465c25f451` |
| live-matrix-core.json | تعداد تیکت ها چند تاست؟ | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | done  | PASS | تطبیق مستقل | `e603f0fe53a8` |
| live-matrix-core.json | آخرین تیکت | — | HTTP_Normal | gemini/gemini-3.5-flash-lite | generation_failed GEMINI_TIMEOUT | FAIL | SQL ندارد | `84b9db0bc41f` |

## موارد مسدود و اجرا نشده

- سه صورت زمانی normal واقعاً به date_configuration_unverified و صفرSQL رسیدند؛ شمارش زمانی پذیرفته نشده است. SSE زمانی در batch نهایی اجرا نشد.
- آخرین سرنخ/مالک: یک تلاش واقعی Gemini timeout شد؛ ستون/مسیر مالک در سقف فعلی هم نیست. سایر صورت‌بندی‌های live مسدود و تفسیر واقعی آن‌ها NOT RUN است؛ fixture جای آن نیست.
- شمارش‌های فروش SSE و آخرین تیکت SSE پس از timeout نهایی NOT RUN؛ آخرین تیکت normal همین build BLOCKED(provider timeout)، نه صفر داده.
- پاسخ‌های تحلیلی: اثبات ID/خواندن تازه/حضور یا نبود یادداشت و HMAC ورودی به transport؛ تأیید کیفیت کامل متن کسب‌وکار همچنان مالک.
- متن واقعی یادداشت در زنجیره مشتری در هر دو مسیر بازیابی و با پنج فیلد مجاز مرجع تطبیق داشت. نوشتن تحلیل LLM روی همین نمونه دارای یادداشت، جداگانه اجرا نشده است.
- مرورگر مالک NOT RUN؛ API/SSE/build جای آن نیستند.

## تصحیح مرجع ترتیب

در ورودیِ فاقد ترتیب صریح، کاتالوگ فروش default_sort تعریف نکرده و دو ابزار موجود، ID DESC یا CreatedOn DESC/ID DESC دارند. مرجع قبلی فقط ترتیب زمانی را فرض کرده بود. SQL محصول عوض نشد. مرجع تازه فقط ترتیب موجود و مجاز را از شکل پالایش‌شده تأیید و از دو ثابت بسته انتخاب می‌کند؛ فیلتر/پارامترها/SELECT مرجع مستقل‌اند. آزمون latest همچنان ID-only را رد می‌کند؛ چهار تست oracle پاس شدند. ورودی‌های اصلی حفظ و شکست قدیمی هم در جدول باقی است.

## مصرف

کل آزمایش‌های این مرحله: native=611، generation transports=179، chat HTTP=152؛ failed native زیرمجموعه=0.
همین build: native=242، generation=105، chat HTTP=93.
batch core: 64 PASS از65turn، یک timeout؛ native159 (preflight16، lookup14، product66، reference63)، generation77.

موجودی ledger مشاهده‌شده693؛ شروع بازسازی‌شده82. شمارش cumulative برای مشاهده مصرف است و سهمیه مالک نیست. discover/status HTTP بیرون از generation/chat تعریف شده‌اند و جمع همه HTTPهای شبکه ادعا نمی‌شود.
