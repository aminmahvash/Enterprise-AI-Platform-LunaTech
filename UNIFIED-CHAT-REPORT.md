# چت یکپارچهٔ 18004

gpt-oss در ردهای موجود برای `e123b393`، `6cf05783` و `c7cd9df5` پیدا نشد و منشأ آن سه اجرا نامشخص است. زنجیرهٔ خودکار در کد 18004 غیرفعال شد و پروفایل قابل انتخاب باقی ماند.
`COMPANY-REPORT.md` در دسترس نبود. مبنای واقعی `f21f045` با worktree پاک بود.
کامیت‌ها `e0889e2` انتخاب مدل، `172f973` resolver، `388d12f` نوبت معلق، `a517388` مسیر یکپارچه، `fa23c16` پیشوند، `32e5c93` تکرار پس از خطای مدل.

<details><summary>git diff --stat f21f045 HEAD</summary>

backend/app/core/config.py                    |  1 +<br>backend/app/services/chat_service.py          | 99 ++++++++++++++++++++++++---<br>backend/app/sql_agent/company_resolution.py   | 59 ++++++++++++++++<br>backend/app/sql_agent/conversational_agent.py |  2 +<br>backend/app/sql_agent/executor.py             | 30 ++++++++<br>backend/app/sql_agent/owner_provider.py       | 12 +++-<br>backend/app/sql_agent/owner_runtime.py        |  4 +-<br>backend/app/sql_agent/owner_session.py        |  4 +-<br>backend/app/sql_agent/pending_company.py      | 55 +++++++++++++++<br>backend/app/sql_agent/sales_documents.py      | 41 +++++++++--<br>backend/app/sql_agent/unified_chat.py         | 74 ++++++++++++++++++++<br>backend/app/text2sql/fixture.py               | 10 ++-<br>backend/app/text2sql/live.py                  |  4 +-<br>backend/app/text2sql/reader.py                | 23 ++-----<br>backend/app/text2sql/service.py               | 55 +++++++++++----<br>backend/test_owner_selected_provider.py       | 19 +++++<br>backend/test_text2sql_18006.py                | 65 +++++++++++++++++-<br>backend/test_unified_owner_chat.py            | 69 +++++++++++++++++++<br>frontend/src/components/ChatPanel.jsx         | 11 ++-<br>19 files changed, 580 insertions(+), 57 deletions(-)

</details>

آفلاین در فرایندهای جدا ۶۴ تست SQL و مسیریابی، ۲ تست Provider و ۲ تست UI دکمه گذشت. اجرای Python در یک فرایند به‌علت جایگزینی سراسری ماژول ODBC در fixture سازگار نبود.
مسیر آزمایش `POST /api/chat` با انتخاب صریح Gemini بود. مرجع‌های عددی Reader در همان دقیقه اجرا شدند. شمارش فرصت به علت نبود StateCode در scope مرجع Reader ندارد.

| ورودی | مسیر | مدل | نتیجه | مرجع | وضعیت | request id |
|---|---|---|---|---|---|---|
| ۱٫۱ جمع فاکتورهای ثبت‌شده نیرو فراب | آماده | gemini-3.5-flash-lite | ۱۹۳٬۵۰۰٬۰۰۰ | ۱۹۳٬۵۰۰٬۰۰۰ | برابر | `ac6426e2f562` |
| ۱٫۲ جمع فاکتورهای ثبت‌شده نیرو فراب | آماده | gemini-3.5-flash-lite | ۱۹۳٬۵۰۰٬۰۰۰ | ۱۹۳٬۵۰۰٬۰۰۰ | برابر | `dfb3a94eddcb` |
| ۲٫۱ جمع فاکتورهای نیرو فراب پسارگاد | آماده | gemini-3.5-flash-lite | ۱۹۳٬۵۰۰٬۰۰۰ | ۱۹۳٬۵۰۰٬۰۰۰ | برابر | `6524607ffe9a` |
| ۲٫۲ جمع فاکتورهای نیرو فراب پسارگاد | آماده | gemini-3.5-flash-lite | ۱۹۳٬۵۰۰٬۰۰۰ | ۱۹۳٬۵۰۰٬۰۰۰ | برابر | `801ceb1b0d92` |
| ۳٫۱ جمع فاکتورهای این شرکت | آماده | gemini-3.5-flash-lite | درخواست نام شرکت | درخواست نام، بدون مرجع عددی | روشن‌سازی | `5aca337ef70f` |
| ۳٫۲ شرکت نیرو فراب پاسارگاد | آماده | gemini-3.5-flash-lite (503) | HTTP 503 از Gemini | ۱۹۳٬۵۰۰٬۰۰۰ | خطای سرویس | `18d5fee5058d` |
| ۳٫۲ شرکت نیرو فراب پاسارگاد · تکرار | آماده | gemini-3.5-flash-lite | مشخصات حساب، بدون مبلغ | ۱۹۳٬۵۰۰٬۰۰۰ | نابرابر | `745f53066163` |
| ۴ تیکت باز هر مالک | SQL آزاد | gemini-3.5-flash-lite | ۵، ۳، ۲، ۱، ۱ | ۵، ۳، ۲، ۱، ۱ | برابر | `6ba5a1e92cfc` |
| ۵ پنج مشتری برتر با نام | SQL آزاد | gemini-3.5-flash-lite | ۵۱۷، ۱۶۵، ۱۴۳، ۱۳۵، ۱۱۶ | ۵۱۷، ۱۶۵، ۱۴۳، ۱۳۵، ۱۱۶ | برابر | `9c6be6d56824` |
| ۶٫۱ تعداد تیکت باز | آماده | gemini-3.5-flash-lite | ۱۲ | ۱۲ | برابر | `2f4921c69ad2` |
| ۶٫۲ فهرست تیکت باز | آماده | gemini-3.5-flash-lite | ۱۲ ردیف | ۱۲ ردیف | برابر | `56bba88f6e75` |
| ۶٫۳ تعداد تیکت‌های نیرو فراب | آماده | gemini-3.5-flash-lite | ۵۱۷ | ۵۱۷ | برابر | `f4db9d2df4fd` |
| ۶٫۴ بیشترین مبلغ فاکتور | آماده | gemini-3.5-flash-lite | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | ۷٬۹۷۰٬۰۰۰٬۰۰۰ | برابر | `0a45beb56630` |
| ۷ تعداد فرصت‌های فروش باز | آماده | — | رد پیش از SQL | StateCode خارج از scope | رد امن | `74e40d325c43` |
| ۳٫۱ جمع فاکتورهای این شرکت · بازآزمایی | آماده | gemini-3.5-flash-lite (503) | HTTP 503 از Gemini | درخواست نام، بدون مرجع عددی | خطای سرویس | `86d2ae85123d` |
| ۳٫۱ جمع فاکتورهای این شرکت · بازآزمایی | آماده | gemini-3.5-flash-lite | درخواست نام شرکت | درخواست نام، بدون مرجع عددی | روشن‌سازی | `ea8a02f7270a` |
| ۳٫۲ شرکت نیرو فراب پاسارگاد · بازآزمایی | آماده | gemini-3.5-flash-lite | ۱۹۳٬۵۰۰٬۰۰۰ | ۱۹۳٬۵۰۰٬۰۰۰ | برابر | `415fd273c8f8` |

پس از خطای 503 در نوبت دوم اجرای اولیه، تلاش بعدی کارت حساب نشان داد و مبلغی نداد. پس از اصلاح، زنجیرهٔ کامل با مرجع برابر شد.
18004 آماده است. PID `16108`، build `b9b64ce5d35ef638`، `TEXT2SQL_ENABLED=true`، `UNIFIED_CHAT_ENABLED=true`.
برگشت در worktree 18004 با `git revert 32e5c93 fa23c16 a517388 388d12f 172f973 e0889e2` و ریستارت رسمی با `UNIFIED_CHAT_ENABLED=false` و `TEXT2SQL_ENABLED=true`.
بودجهٔ پذیرش پیش و پس از مأموریت SQL ‏۱۹۳۲ به ۱٬۹۹۱ از ۲۱۵۸۴، Provider ‏۱۳۴۷ به ۱٬۳۴۹ از ۱۱۲۲۵، چرخه ۱۳ از ۱۵. native SQL تجمعی ‏۴۸۹۷ به ۵٬۰۵۶. دفتر Provider فقط ۲ رزرو ثبت کرد؛ ترافیک معمول نشست مالک جداگانه در trace ثبت می‌شود.
مرجع و SQL محصول سناریوهای ۱ تا ۵ در [UNIFIED-SSMS.sql](UNIFIED-SSMS.sql) است.
