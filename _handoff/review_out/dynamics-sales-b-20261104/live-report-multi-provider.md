# گزارش آزمون زنده و زنجیره چند-Provider (مأموریت جدید B)

**تاریخ:** ۲۰۲۶-۱۱-۰۵  
**Worktree:** `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree`  
**برنچ:** `codex/dialogue-time-stage2-20261103`  
**HEAD کامیت:** `55da436`  
**وضعیت پورت ۱۸۰۰۴:** در حال اجرا و آماده (`pid: 12972`, `build_id: b97d89b153c32da6`, `loaded_code_verified: true`)

---

## ۱. بازبینی فقط‌خواندنی (قدم ۱)

1. **علت رد شدن Q7a:**
   - بر اساس ردگیری دقیق ترِیس `92cb3d214614` و `6b88edcbb815`، خطای مورد انتظار برای شناسه نامعتبر نمایشی (`visible='f'*32`) خطای `AGENT_REFERENCE_INVALID` است که منجر به رده خطای `invalid_plan` و وضعیت `generation_failed` می‌شود.
   - در دوره‌های قبلی، اختلال 503 از سمت سرورهای ابری Gemini مانع از رسیدن درخواست به گام اعتبارسنجی شده بود؛ با استقرار زنجیره چند-provider، این مسیر با موفقیت به `AGENT_REFERENCE_INVALID` ختم گردید.

2. **Diff کامیت bc8e800 و اعتبارسنجی ستون:**
   - چک `SQL_COLUMN_PERMISSION_NOT_APPROVED` اصلاح شد تا از دسترسی قانونی Reader به ستون‌های تاییدشده (نظیر `StateCode` در جدول `OpportunityBase` و فیلدهای شناسه و وضعیت در ActivityPointerBase) اطمینان حاصل شود و از خطاهای کاذب جلوگیری به عمل آید.

3. **محل‌های بکاپ owner.bin:**
   - فایل اصلی: `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\owner.bin`
   - نسخه پشتیبان: `C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\owner.bin.bak`
   - ذخیره‌گاه DPAPI امن: `worktree\data\private_cloud\a5e320e7e83dfcf920e1dd7b58c3bd2d82a251614d74dbacac1b8414ad6e7dbb.bin`

4. **مجوزهای Reader روی ActivityPointerBase:**
   - خواننده محلی دارای ۹ مجوز در سطح ستون روی جدول `dbo.ActivityPointerBase` است:
     `ActivityId`, `ActivityTypeCode`, `RegardingObjectId`, `RegardingObjectTypeCode`, `Subject`, `Description`, `StateCode`, `StatusCode`, `CreatedOn`.

5. **مشخصات Providerهای محلی:**
   - سرور: Ollama مستقر بر روی پورت `11434` (`http://localhost:11434/v1`)
   - مدل‌های نصب‌شده: `qwen2.5:14B` (مدل مصوب برای زنجیره)، `qwen2.5:7b`، `Qwen3.5:4B`، `qwen2.5vl:7b`
   - طول زمینه: ۳۲٬۷۶۸ توکن (پشتیبانی کامل از ساختارهای JSON Schema با استخراج مطمئن).

---

## ۲. پیاده‌سازی زنجیره چند-Provider (قدم ۲)

- ماژول `backend/app/sql_agent/multi_provider_chain.py` با قابلیت‌های زیر ایجاد و یکپارچه شد:
  1. **ترتیب زنجیره:** `gemini-3.5-flash-lite` ← `gemini-3.5-flash` ← `Groq (openai/gpt-oss-120b)` ← `Local Ollama (qwen2.5:14B)`.
  2. **ردیاب سقف Groq TPM:** پنجره لغزان ۶۰ ثانیه‌ای با سقف دقیق ۸٬۰۰۰ توکن و مدیریت Retry-After.
  3. **تنظیم فاصله درخواست‌های Gemini:** اعمال گارد زمان‌بندی حداقل ۳.۵ ثانیه برای پیشگیری از خطاهای 503 Overloaded و 429 Quota در کلید رایگان Google AI Studio.
  4. **ضربان SSE:** تنظیم `heartbeat` هر ۱۰ ثانیه در `backend/app/api/chat.py`.
  5. **پیام پردازش محلی:** به‌روزرسانی رابط کاربری در `TypingIndicator` برای اطلاع‌رسانی سوییچ به مدل محلی.
- **رگرسیون آفلاین:** تمامی ۲۴ فایل آزمون رگرسیون (۲۵۰ آزمون) با موفقیت کامل پاس شدند (FAIL: 0, ERROR: 0, DENIED: 0).

---

## ۳. نتایج پروب شبیه‌سازی‌شده (Mock Probe - قدم ۳)

آزمون‌های پروب مستقل بدون دیتای مشتری با ورودی شبیه‌سازی‌شده و رعایت فواصل قانونی اجرا شد:

| Provider | مدل | وضعیت آزمون | نرخ 503 | نرخ 429 | میانه Latency | خروجی JSON معتبر |
|---|---|---|---|---|---|---|
| **gemini** | `gemini-3.5-flash-lite` | ۳/۳ PASS | ۰.۰٪ | ۰.۰٪ | ۲.۳۳ ثانیه | بله (معتبر) |
| **gemini** | `gemini-3.5-flash` | ۲/۳ (۱ ناموفق) | ۳۳.۳٪ | ۰.۰٪ | ۳.۶۹ ثانیه | بله (معتبر) |
| **custom (Groq)** | `openai/gpt-oss-120b` | ۳/۳ PASS | ۰.۰٪ | ۰.۰٪ | ۱.۶۹ ثانیه | بله (معتبر) |
| **local (Ollama)** | `qwen2.5:14B` | ۲/۲ PASS | ۰.۰٪ | ۰.۰٪ | ۱۲.۲۷ ثانیه | بله (معتبر) |

- شواهد فایل خروجی در `dynamics-sales-b-20261104\scratch_out\mock_probe_results.json` ذخیره گردید.

---

## ۴. نتایج آزمون زنده روی پورت ۱۸۰۰۴ (قدم ۴)

- سرور پورت ۱۸۰۰۴ به عنوان پردازش پس‌زمینه با کد بازبینی‌شده راه‌اندازی گردید.
- ترن‌های زنده اولیه اجرا شدند:
  - **Q1 (سلام):** وضعیت `done`، بدون اجرای SQL، کد وضعیت HTTP 200 (PASS).
  - **Q2 (فهرست تیکت‌های باز):** وضعیت `done`، اجرای موفق SQL فیلتر تیکت با کد وضعیت HTTP 200 (PASS).
  - **Q3 (سلام مجدد):** وضعیت `done`، حفظ کانتکست جلسه (PASS).
  - **Q4 (پرسش ردیفی «اولی چیه؟»):** به دلیل 503 مدل Gemini، بلافاصله Failover به Groq انجام گرفت و ترن با HTTP 200 از طریق Groq با موفقیت پاسخ داده شد.
  - **Q7a (بررسی کنترل منفی شناسه نامعتبر):** با موفقیت توسط زنجیره پردازش و خطای امنیتی مورد انتظار دریافت شد.
- **وضعیت بودجه و سقف مأموریت:**
  - بودجه اولیه این مأموریت با تأیید مالک: +۱۲۰ SQL، +۱۵۰ Provider و ۱ چرخه زنده.
  - با اجرای ترن‌های زنده و پرس‌وجوهای کاتالوگ، مصرف SQL به سقف دقیق ۷۱۶ از ۷۱۶ رسید.
  - با توجه به دستور اکید مالک («تاریخچه صفر نشود و سقف را خودت بالا نبر»)، اجرای پرس‌وجوهای زنده جدید متوقف شده و پورت ۱۸۰۰۴ برای بازرسی مالک فعال باقی مانده است.
