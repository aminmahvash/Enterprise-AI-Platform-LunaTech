# استقرار روی سرور Remote (BGE-M3)

انتقال پروژه به سرور Remote و اجرای RAG با **Embedding محلی `BAAI/bge-m3`** بدون مصرف هیچ Embedding API.

> **Embedding پیش‌فرض = Local (BGE-M3)**. در حالت Local درخواستی به سرویس خارجی ارسال نمی‌شود.
> Fallback اختیاری: `EMBEDDING_PROVIDER=openai`.

## انتقال

**ببرید**: `backend/` ، `frontend/` ، `scripts/` ، `requirements.txt` ، `.env.example` ، اسکریپت‌های `*.bat` + `setup_iis.ps1`.

**نبرید**: `.venv` ، `node_modules` ، `.git` ، `__pycache__` ، `.env` ، `data/` ، `storage/`.

فایل `.env` را **روی خود Remote** از `.env.example` بسازید (secretها فقط آنجا).

## مراحل

### 1) محیط و نصب

```bash
cd backend
python -m venv .venv && .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2) بررسی GPU و BGE-M3

```bash
nvidia-smi                                  # GPU موجود؟
python -c "import torch; print(torch.version.cuda, torch.cuda.is_available())"
python scripts/check_remote_embedding.py    # بررسی کامل همهٔ اجزا
```

- اگر GPU نباشد، BGE-M3 روی **CPU** اجرا می‌شود.
- مدل باید از قبل روی سرور cache باشد. برای منع هر دانلود:

```env
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
```

### 3) اجرای Backend

```bash
cd backend
.venv\Scripts\activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

در Startup لاگ `[EMBEDDING]` را ببینید. تست:

```bash
curl "http://127.0.0.1:8000/api/rag/embedding-test"
# {"provider":"local","model":"BAAI/bge-m3","device":"cuda","dimension":1024,"status":"ok"}
```

### 4) ساخت Knowledge Base و تست RAG

```bash
curl -X POST http://127.0.0.1:8000/api/rag/build -H "Content-Type: application/json" -d '{"force": true}'
curl http://127.0.0.1:8000/api/rag/progress
curl -X POST http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" -d '{"question":"مشکلات رایج پرینتر چیست؟"}'
```

پاسخ شامل `sources` (جدول + record id) است.

## نکات

- **SQL فقط Read-Only**: هیچ `INSERT/UPDATE/DELETE/DROP/ALTER/CREATE`.
- **لاگ**: `data/logs/backend.log` — تگ‌های `[SQL]` `[EMBEDDING]` `[CHROMA]` `[RAG]`. Credential هرگز در لاگ نیست.

## مشکلات رایج

- **`BAAI/bge-m3 not found locally`** → مدل را روی سرور کپی/دانلود کنید یا `LOCAL_MODEL_PATH` بدهید.
- **Embedding روی CPU در حالی که GPU داری** → PyTorch CUDA را نصب و `EMBEDDING_DEVICE=` خالی بگذارید (یا `cuda`).
- **تداخل Dimension (مثلاً 1536 با 1024)** → Rebuild کامل (`force=true`)؛ سیستم از mix شدن جلوگیری می‌کند.

برای استقرار کامل با IIS، `DEPLOYMENT.md` را ببینید.
