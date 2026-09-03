"""System health check for the AI platform deployment.

Checks: Python, Python packages, SQL Server, BGE-M3, GPU/CUDA, Embedding,
ChromaDB, the running backend process, and the live /api/health endpoint.

No secrets are ever printed. On any failure a clear ``FAIL`` is shown with the
component-specific detail so you know exactly where the problem is.

Usage (from anywhere, with the project's venv Python):

    backend\\.venv\\Scripts\\python.exe scripts\\health_check.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

# Make ``app`` importable regardless of the CWD (mirrors check_remote_embedding.py).
_BACKEND = str(Path(__file__).resolve().parent.parent / "bachend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

RESULTS: list[tuple[str, bool, str]] = []


def _mark(name: str, fn) -> tuple[str, bool, str]:
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001 - we want every component to report
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    RESULTS.append((name, ok, detail))
    return ok


def main() -> int:
    # ---------------- Python ----------------
    def python_check():
        return sys.version_info >= (3, 10), sys.version.split()[0]

    _mark("Python", python_check)

    # ---------------- Python packages ----------------
    def packages_check():
        need = ["fastapi", "uvicorn", "chromadb", "sentence_transformers", "pyodbc", "torch"]
        missing = [mod for mod in need if not _importable(mod)]
        if missing:
            return False, "missing: " + ", ".join(missing)
        return True, "required packages installed"

    _mark("Python packages", packages_check)

    # ---------------- SQL Server ----------------
    def sql_check():
        from app.core.config import get_settings
        from app.sql.client import SqlClient

        s = get_settings()
        if not s.sql_host:
            return True, "not configured (SQL_HOST empty); skipping"
        ping = SqlClient(s).ping()
        if ping.get("status") == "ok":
            return True, f"{ping.get('host')} db={ping.get('database')} auth={ping.get('auth')}"
        return False, str(ping.get("message") or ping.get("detail") or "ping failed")

    _mark("SQL Server", sql_check)

    # ---------------- BGE-M3 ----------------
    def bge_check():
        from app.core.config import get_settings
        from app.providers.embeddings import EmbeddingProviderFactory

        s = get_settings()
        if (s.embedding_provider or "").strip().lower() != "local":
            return True, f"provider is '{s.embedding_provider}' (not local); skipped"
        prov = EmbeddingProviderFactory(s).create()
        info = prov.info()
        if info.get("status") != "ok":
            return False, str(info.get("detail") or "model not available locally")
        return True, f"{info.get('model')} device={info.get('device')} dim={info.get('dimension')}"

    _mark("BGE-M3", bge_check)

    # ---------------- GPU / CUDA ----------------
    def gpu_check():
        import torch

        if torch.cuda.is_available():
            return True, torch.cuda.get_device_name(0)
        return True, "none (CPU fallback)"

    _mark("GPU/CUDA", gpu_check)

    # ---------------- Embedding ----------------
    def embedding_check():
        from app.core.config import get_settings
        from app.providers.embeddings import EmbeddingProviderFactory

        s = get_settings()
        prov = EmbeddingProviderFactory(s).create()
        vec = prov.embed_texts(["متن تست فارسی"])
        if not vec or not vec[0]:
            return False, "embedding returned an empty vector"
        return True, f"provider={prov.info().get('provider')} dim={len(vec[0])}"

    _mark("Embedding", embedding_check)

    # ---------------- ChromaDB ----------------
    def chroma_check():
        from app.core.config import get_settings
        from app.rag.chroma_store import ChromaVectorStore

        s = get_settings()
        store = ChromaVectorStore(collection_name=s.chroma_sql_collection)
        count = store.count()
        return True, f"collection={s.chroma_sql_collection} vectors={count}"

    _mark("ChromaDB", chroma_check)

    # ---------------- Backend ----------------
    def backend_check():
        url = "http://127.0.0.1:8000/api/health"
        try:
            urllib.request.urlopen(url, timeout=5)
            return True, "listening on 127.0.0.1:8000"
        except Exception as exc:  # noqa: BLE001
            return False, f"not reachable: {exc}. Start with start_backend.bat first."

    _mark("Backend", backend_check)

    # ---------------- API health ----------------
    def api_check():
        url = "http://127.0.0.1:8000/api/health"
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8", "replace"))
            return True, f"status={body.get('status') or body}"
        except Exception as exc:  # noqa: BLE001
            return False, f"not reachable: {exc}"

    _mark("API", api_check)

    # ---------------- Report ----------------
    print("========== SYSTEM HEALTH ==========")
    print()
    for name, ok, detail in RESULTS:
        print(f"{name}: {'PASS' if ok else 'FAIL'}")
        if detail:
            print(f"    -> {detail}")
    print()
    ready = all(ok for _, ok, _ in RESULTS)
    print("SYSTEM READY: " + ("YES" if ready else "NO"))
    print("===================================")
    return 0 if ready else 1


def _importable(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    raise SystemExit(main())
