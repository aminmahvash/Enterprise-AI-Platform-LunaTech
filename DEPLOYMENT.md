# استقرار روی Windows Server + IIS

معماری نهایی:

```
Browser → IIS :80 → Frontend (C:\ai-platform\frontend\dist)
                        ↓ /api/*
                   FastAPI 127.0.0.1:8000
                        ↓ SQL (Read-Only) ↓ BGE-M3 ↓ ChromaDB ↓ LLM
```

> هیچ Secret/API Key در هیچ Script یا فایل گذاشته نمی‌شود؛ فقط در `.env` روی خود Server.

## الزامات Remote

| جزء | نکته |
|-----|-------|
| Python 3.10+ | با Add to PATH |
| Node.js 18+ | فقط برای build فرانت‌اند |
| IIS + URL Rewrite + ARR | جهت Host و Reverse Proxy |
| ODBC Driver 17/18 | برای read از SQL Server |
| PyTorch+CUDA | فقط اگر GPU هست (وگرنه CPU) |
| مدل `BAAI/bge-m3` | دانلود شده روی Server |

## چه چیزهایی را انتقال دهیم؟

**ببرید**: `backend/` ، `frontend/` ، `scripts/` ، `requirements.txt` ، `.env.example` ، و اسکریپت‌های `*.bat` و `setup_iis.ps1`.

**نبرید**: `backend\.venv` ، `frontend\node_modules` ، `frontend\dist` ، `.git` ، `__pycache__` ، `.env` ، `data/` ، `storage/` و فایل‌های موقت.

پوشه‌های runtime (`data\logs` ، `data\vectorstore` ، `storage\uploads`) به‌صورت خودکار روی سرور ساخته می‌شوند.

## ترتیب استقرار (به همین ترتیب)

```text
1. کپی پروژه به C:\ai-platform
2. ساخت .env            (deploy_backend.bat خودش از .env.example می‌سازد)
3. deploy_backend.bat    → .venv + نصب Dependencies + ساخت پوشه‌ها
4. ویرایش .env           → SQL_HOST / SQL_USERNAME / SQL_PASSWORD / کلیدها
5. health_check.bat      → بررسی همهٔ اجزا (Python/SQL/BGE/Embedding/Chroma/Backend/API)
6. build_frontend.bat    → frontend\dist
7. start_backend.bat     → Backend روی 127.0.0.1:8000
8. setup_iis.ps1         → Site :80 + App Pool + Reverse Proxy
9. مرورگر → http://<server> → تست /api/health → ساخت KB (/api/rag/build) → RAG Chat
```

دستورها:

```bat
cd C:\ai-platform
deploy_backend.bat
health_check.bat
build_frontend.bat
start_backend.bat          REM باز بماند
powershell -ExecutionPolicy Bypass -File setup_iis.ps1
```

## نکات IIS

- App Pool با **No Managed Code**؛ Physical Path = `C:\ai-platform\frontend\dist`.
- فایل `public\web.config` پس از Build به `dist\web.config` کپی می‌شود: `/api/*` را به `:8000` پروکسی و مسیرهای SPA را به `index.html` برمی‌گرداند.
- برای استریم زندهٔ SSE، **ARR cache را OFF** کنید.
- پورت ۸۰ در Firewall باز شود. پورت ۸۰۰۰ فقط Loopback است و هرگز مستقیم در اینترنت باز نشود.

## اجرای دائمی پس از Restart Server

Backend را با [NSSM](https://nssm.cc) به‌عنوان سرویس نصب کنید:

```bat
nssm install AIPlatformBackend "C:\ai-platform\backend\.venv\Scripts\python.exe" "C:\ai-platform\backend\run_production.py"
nssm set AIPlatformBackend AppDirectory "C:\ai-platform\backend"
nssm set AIPlatformBackend AppStdout "C:\ai-platform\data\logs\backend.log"
nssm start AIPlatformBackend
```

IIS خودکار بالا می‌آید؛ بنابراین کل سیستم پس از Restart قابل راه‌اندازی مجدد است.

## تنظیمات کلیدی (.env)

| متغیر | پیش‌فرض | توضیح |
|-------|--------|-------|
| `EMBEDDING_PROVIDER` | `local` | Local همیشه پیش‌فرض؛ OpenAI فقط Fallback |
| `LOCAL_EMBEDDING_MODEL` | `BAAI/bge-m3` | BGE-M3 (بعد 1024) |
| `EMBEDDING_DEVICE` | (خالی) | خودکار: cuda → cpu |
| `BACKEND_HOST` | `127.0.0.1` | فقط Loopback |
| `SQL_DATABASE`/`SQL_HOST` | — | مثلاً `LunaGroup_MSCRM` |
| `SQL_DEFAULT_TABLE` | `incident` | فقط تست؛ معماری Generic است |
| `CHROMA_SQL_COLLECTION` | `sql_rag` | |

## Logging

لاگ‌ها در `data/logs/backend.log` (Rotating). تگ‌ها: `[SQL]` `[EMBEDDING]` `[CHROMA]` `[RAG]` `[LLM]` `[API]`. هر خطا شامل Timestamp + Component + Message است و Credential در آن نوشته نمی‌شود.

## عیب‌یابی سریع

| مشکل | اقدام |
|------|-------|
| Python FAIL | نصب نیست یا زیر 3.10 |
| SQL Server FAIL | ODBC Driver / `SQL_HOST` / دسترسی |
| BGE-M3 FAIL | مدل روی Server نیست؛ یا `LOCAL_MODEL_PATH` |
| Backend/API FAIL | ابتدا `start_backend.bat` باید اجرا باشد |
| SSE استریم نمی‌کند | ARR cache را OFF کنید |

جزئیات بیشتر: `REMOTE_DEPLOYMENT.md`.
