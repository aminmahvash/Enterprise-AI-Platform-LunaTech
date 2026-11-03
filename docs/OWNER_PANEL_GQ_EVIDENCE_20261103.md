# شاهد تکمیلی ۲۵ قرارداد — ۲۰۲۶-۱۱-۰۳

مجموعه و سؤال‌های موجود تغییر نکردند. جدول کامل سؤال/route/تعریف پاسخ/مرجع همان [پیوست۲۵قرارداد](PANEL_GQ_APPENDIX_20261102.md) است؛ نتیجه قدیمی شاهد تاریخی باقی می‌ماند و اجرای تازه معرفی نمی‌شود. همه تأییدهای کسب‌وکار `pending_owner_approval` هستند.

| GQ موجود | شاهد تازه | نسخه / شاهد | تأیید مالک |
|---|---|---|---|
| 01 کل فرصت | PASS HTTP normal + aggregate مستقل | cbf9c3c؛ a-delivery-final.json | pending_owner_approval |
| 02 فرصت برنده | PASS normal/SSE + metadata و مرجع مستقل | a6f814e در B؛ b-acceptance.json؛ اجرای دوباره همین سؤال روی نسخه نهایی ادعا نمی‌شود | pending_owner_approval |
| 06 کل سرنخ | PASS normal/SSE + aggregate مستقل | a6f814e در B؛ b-acceptance.json | pending_owner_approval |
| 22 مشتری چندنوعی | مسیر account/discriminator زنده؛ مسیر contact NOT RUN | cbf9c3c؛ owner-chain-final.json؛ پوشش کامل polymorphic نیست | pending_owner_approval |
| 24 SQL آخرین یادداشت | PASS normal/SSE با current typed، bind، زمان و tie-breaker مستقل | cbf9c3c؛ owner-chain-final.json؛ بدون DocumentBody | pending_owner_approval |
| 25 آخرین یادداشتش چیست؟ | PASS normal/SSE، متن واقعی و مرجع مستقل؛ متن/ID در گزارش ذخیره نشده | cbf9c3c؛ owner-chain-final.json | pending_owner_approval |
| 03–05،07–21،23 | NOT RUN زنده در این دور؛ شاهد آفلاین/catalog/router قبلی با نسخه خودش حفظ است | جدول اصلی؛ «سرنخ باز» جای «سرنخ جدید» نیست | pending_owner_approval |

browser همه۲۵ مورد NOT RUN است. metadata/tool/HTTP/SSE/live و تأیید کسب‌وکار یکی نیستند. pendingهای اسناد فروش و تعریف مالی فعال یا حدس زده نشدند. این جدول پذیرش کل SQL/MVP/RAG نیست.

## شاهد تکمیلی اصلاح LLM/SQL همان روز

قراردادها و سؤال‌ها تغییر نکردند. build `ff4ddc6a9c8ba407` / کد `a966790`، `live-catalog-extra-v2.json` خارج Git: GQ01 کل فرصت و GQ06 کل سرنخ در HTTP normal و SSE با aggregate مستقل PASS؛ provider واقعاً Groq/openai/gpt-oss-120b بود. وضعیت‌های برنده/باز فروش در این batch تازه اجرا نشدند و شاهد تاریخی با زمان/نسخه خودش باقی است. GQ24/25 روی آخرین تیکتِ انتخاب‌شده در `live-owner-delivered.json` فقط نبود annotation و ID/type/order معتبر را اثبات کرد؛ متن یادداشت موجود بازیابی نشد، بنابراین PASS موفقِ بازیابی متن تازه ادعا نمی‌شود. مسیر تحلیل و متن پاسخ از شرح واقعی همان رکورد در normal/SSE اجرا شد؛ تأیید کیفیت کسب‌وکاری متن همچنان مالک است.

پذیرش مرورگر همه موارد NOT RUN و تأیید کسب‌وکار همه `pending_owner_approval` باقی است. جزئیات نسخه، محدودیت دسترسی فاکتور، تست‌های رگرسیون و شاهد نهایی در [گزارش پاسخ‌گویی](OWNER_LLM_SQL_ACCEPTANCE_20261103.md) است.
