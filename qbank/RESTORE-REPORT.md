# restore-full-18004-20261111
تگ `demo-safe-20261111e` روی `2696ef3`؛ HEAD نهایی `07fd512`. 18004 روشن و آماده، PID `7012`، build `05f6da9ee130c426`، Gemini.
`eb91afe` استارت پایدار؛ `97d91df` مهلت و لغو؛ `61ebc52` عنوان؛ `1b1a576` اطلاعات شرکت؛ `6d48a48` گارد Contact؛ `15b8a11` نام‌یابی؛ `e232800` فرصت و ارز؛ `d678bdf` تاریخ و ترتیب؛ `5c4758d` انتخاب با نام؛ `7f31b42` مجموع فاکتور. آزمایش اصلاح فهم شرکت `69159a5` با `07fd512` برگردانده شد.
`launch_b.py` خارج از Git است و فایل پیش‌فرض کامیت‌شده را می‌خواند. فلگ‌ها true / true / false هستند. هر بار از `C:/Lunatech/Enterprise-AI-Platform-LunaTech/.env` می‌خواند؛ هر سه تنظیم EXTRA_LLM حاضر بودند و فایل تغییر نکرد.
`febe173c-b2e6-46d3-86f1-7d02264c165a`: یک فراخوانی فهم؛ ۵۹٫۸ ثانیه در مدل، ۶۰٫۰۲ ثانیه کل، بدون SQL. مهلت قدیم تمام شد؛ علت کندی بالادست از این رد معلوم نیست.
مسیر یکپارچه: سقف کل ابری ۹۰ ثانیه و یک تکرار برای خطای شبکه/سرویس؛ Ollama بدون سقف در چرخهٔ آنلاین و HTTP، heartbeat هر ۱۵ ثانیه. تغییر مدل توقف درخواست فعلی را صدا می‌زند. تست طولانی Ollama در فهرست اجرای زنده نبود.
| منبع | داخل scope و وضعیت کد | خارج scope |
|---|---|---|
| Incident | Title بازگردانده شد؛ Description در baseline هست و گارد SQL/ارسال همچنان آن را می‌بندد | تاریخ بسته‌شدن |
| Account | Telephone1، EMailAddress1، Address1_City، AccountNumber؛ در پاسخ تلفن پنج فیلد نمایش داده شد | Telephone2 |
| Opportunity | Name، CustomerId، OwnerId، StatusCode، EstimatedValue، CreatedOn؛ CustomerIdName نیز ثبت است | StateCode، ActualValue و TransactionCurrencyId |
| TransactionCurrency | CurrencyName و شناسه در baseline و اکنون در کاتالوگ فعالِ قابل‌اشتراک با scope | — |
نبود مجوز Reader برای ستون‌های بیرون از scope اثبات نشده و آن‌ها خوانده نشدند. «بسته» یعنی StateCode=1 (حل‌شده)؛ لغو‌شده کد ۲ و جداست.
عدد قدیمی ۳۵ در رد `69be42f6…` ثبت شده. نگاشت پایلوت «باز» = `StatusCode IN (1,2)`، یعنی در جریان یا موقتاً متوقف. SQL معادل `SELECT COUNT_BIG(OpportunityId) FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)` است؛ متن دقیق SQL آن درخواست در رد بازیابی نشد. مسیر فعلی از StatusCode به‌جای StateCode استفاده نمی‌کند.
درخواست رسمی مالک: بررسی ثبت Telephone2، فیلد واقعی تاریخ بستن Incident، Opportunity.StateCode/ActualValue/TransactionCurrencyId و مبنای زمان/ارز. review صرفاً scope رسمی موجود را بازبینی می‌کند و خودش ستونی اضافه نمی‌کند.
فرمان PowerShell مالک · `$env:LUNATECH_OWNER_STATE_DIR=(Get-Content -Raw 'C:/Lunatech/review_out/dynamics-sales-b-20261104/isolated-state.json' | ConvertFrom-Json).path; & 'C:/Lunatech/Enterprise-AI-Platform-LunaTech/backend/.venv/Scripts/python.exe' -B 'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/run_owner_pilot.py' --port 18004 --review-enrollment 'C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank/RESTORE-owner-review.json'`
پس از بازبینی رسمی، مالک همان فرمان را با `--no-browser --enroll-review` به‌جای `--review-enrollment` و همان فایل اجرا می‌کند؛ تأیید تعاملی لازم است و ثبت فعال می‌تواند آن را متوقف کند.
نشت مدیران صنعت `794589c6…`: مدل Contact/list بدون نام داد و گارد قبلی فقط تیکت/فاکتور را پوشش می‌داد؛ SELECT و COUNT بدون WHERE اجرا شدند. اکنون Contact/list بدون شناسه رد می‌شود؛ پاسخ کامل شرکت در بازآزمایی به دست نیامد.
۲۶ تست آفلاین؛ `git diff --check` و بررسی خطوط افزودهٔ diff بدون regex جدید. هیچ fallback مدل یا regex فعال نشد. مرجع مستقل در `RESTORE-SSMS.sql` آماده است؛ در SSMS اجرا نشد.
تست‌ها روی buildهای `5e6e8120e3aa0f83` و `03febc335a3e1889` انجام شدند. build نهایی پس از برگشت اصلاح ناموفق شرکت، با status آماده تأیید شد.
| مورد | نتیجه | مسیر | مدل | ثانیه | request id |
|---|---|---|---|---:|---|
| مدل‌ها | capabilities: HTTP 403؛ local-pilot: سه مدل EXTRA و Gemini | اطلاعات مالک | — | — | — |
| تعداد تیکت باز | 16 | pilot | Gemini 3.5 Flash Lite | 9.39 | 873975c89d464d7f94a55fe10375d5b4 |
| فهرست باز | 16 ردیف | pilot | Gemini 3.5 Flash Lite | 4.45 | b956f419ebe2458ea412f24d3c667c47 |
| ردیف سوم | 1 ردیف، عنوان موجود؛ شرح غایب | followup | Gemini 3.5 Flash Lite | 3.53 | c3646aa13dd84730b21b485ec22923ae |
| توضیح ردیف | پاسخ عمومی | general | Gemini 3.5 Flash Lite | 2.82 | 49e9c3d70fa6416cb50b8fee9def4cbc |
| راهنمای پاسخ | پاسخ عمومی | general | Gemini 3.5 Flash Lite | 2.95 | 706b21a07cf84ef99f9c2309fa614db2 |
| تلفن نیرو فراب | 1 ردیف | text2sql | Gemini 3.5 Flash Lite | 12.91 | dd153352e42146eeb02db46f4e782496 |
| اطلاعات مدیران صنعت | entity_name | understand | Gemini 3.5 Flash Lite | 8.17 | 78b3e6d4fd0a412a96b15c1a92f988b9 |
| مجموع فاکتور | provider_temporary | error | — | 15.95 | 5d589734bb9c4c28888f503a8d7e5d29 |
| تعداد بستهٔ ساتین | 2 | text2sql | Gemini 3.5 Flash Lite | 8.42 | a7d07d6410754327b07a8567b7508bfb |
| آخرین بستهٔ خراسانی | 3 گزینه | understand | Gemini 3.5 Flash Lite | 4.05 | 2ab2f95a11a5435b9d5d451cfbdb3787 |
| انتخاب با نام کامل | understanding_invalid | understand | Gemini 3.5 Flash Lite | 3.28 | 4d331d1c4a974921a13e8a7977e45a96 |
| ردیف چهارم، نشست تازه | 1 ردیف | pilot | Gemini 3.5 Flash Lite | 5.75 | 5d6f184a2aae4292940d3c145ecb09c5 |
| ۱ تا ۱۸ مهر | 28، فرض سال جاری | text2sql | Gemini 3.5 Flash Lite | 16.11 | d54ecab31b8e40fa992a6e02488b0b83 |
| تعداد فرصت باز | opportunity_state_unavailable | scope_refusal | Gemini 3.5 Flash Lite | 8.95 | a4d302c866704515b27d73d4242c5e80 |
| بزرگ‌ترین فرصت باز | opportunity_state_unavailable | scope_refusal | Gemini 3.5 Flash Lite | 3.20 | 0fc7fd43775d477690715287af467f9b |
| بازآزمایی مدیران صنعت | ambiguity | understand | Gemini 3.5 Flash Lite | 13.38 | 3dba8d3a22ae475c8b246940f0c383fa |
| بازآزمایی مجموع | 9,126,340,000 | text2sql | Gemini 3.5 Flash Lite | 12.82 | e4f378a02d9f44e4b207bcb4d760afad |
| بازآزمایی خراسانی | provider_temporary | error | — | 12.30 | 2928ae2f73af446aba77306358eb9310 |
| بازآزمایی انتخاب نام | company_context | understand | Gemini 3.5 Flash Lite | 2.84 | 65ccf468f3bc4a6aaa698abc643cf1d8 |

بازگشت خالص · `git revert --no-edit 7f31b42 5c4758d d678bdf e232800 15b8a11 6d48a48 1b1a576 61ebc52 97d91df eb91afe`، سپس `launch_b.py stop` و `launch_b.py start`. جفت آزمایشی 69159a5/07fd512 اثر خالص ندارد.
