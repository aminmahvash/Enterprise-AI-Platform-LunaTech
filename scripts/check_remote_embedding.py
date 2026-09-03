"""Remote AI system check for the RAG deployment.

Verifies the important pieces of the stack before building the Knowledge Base
or running RAG on the Remote server:

    Python / PyTorch / CUDA / GPU / RAM / Disk
    BGE-M3 (local model) / Embedding provider
    ChromaDB / SQL Server connectivity

Run (from anywhere, with the project's Python):

    python scripts/check_remote_embedding.py

It loads the project settings from ``.env`` (never prints secrets) and prints a
final "READY FOR RAG: YES/NO" summary.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Make ``app`` importable regardless of the CWD.
_BACKEND = str(Path(__file__).resolve().parent.parent / "bachend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

_GREEN = "\033[92m"
_RED = "\033[91m"
_RESET = "\033[0m"


def yes(value: bool) -> str:
    return (_GREEN + ("OK" if value else "FAIL") + _RESET)


def main() -> int:
    ok_all = True
    out = []

    def report(name: str, status: str) -> None:
        out.append(f"{name}: {status}")

    print("========== REMOTE AI SYSTEM CHECK ==========")

    # ---------------- Python ----------------
    report("Python", yes(sys.version_info >= (3, 10)) + _green_info(" " + f"{sys.version.split()[0]}"))
    py_ok = sys.version_info >= (3, 10)
    ok_all = ok_all and py_ok

    # ---------------- PyTorch / CUDA / GPU ----------------
    torch_err = ""
    try:
        import torch
        torch_v = torch.__version__
        cuda_avail = torch.cuda.is_available()
        cuda_v = torch.version.cuda or "not built"
        report("PyTorch", yes(True) + _green_info(f" {torch_v}"))
        report("CUDA", yes(cuda_avail) + _green_info(f" {cuda_v}"))
        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "NONE"
        report("GPU", yes(cuda_avail) + _green_info(f" {gpu_name or 'not detected'}" + ("" if cuda_avail else " (fallback: CPU)")))
        ok_all = ok_all and True  # CPU fallback always allowed
    except Exception as exc:  # noqa: BLE001
        torch_err = f"torch import failed: {exc}"
        report("PyTorch", yes(False))
        report("CUDA", yes(False))
        report("GPU", yes(False))
        ok_all = False

    # ------------- Hardware (RAM / Disk) -------------
    try:
        import psutil
        vm = psutil.virtual_memory()
        report("RAM", yes(True) + _green_info(f" {vm.total // (1024**3)} GB (used {vm.percent}%)"))
    except ImportError:
        report("RAM", yes(False) + _green_info(" psutil not installed; skipping"))
    except Exception as exc:  # noqa: BLE001
        report("RAM", yes(False) + _green_info(f" {exc}"))
    try:
        du = shutil.disk_usage(_BACKEND)
        report("Disk", yes(True) + _green_info(f" {du.free // (1024**3)} GB free"))
    except Exception as exc:  # noqa: BLE001
        report("Disk", yes(False) + _green_info(f" {exc}"))

    # ---------------- Settings / .env ----------------
    try:
        from app.core.config import get_settings
        settings = get_settings()
        report("Config (.env loaded)", yes(True))
    except Exception as exc:  # noqa: BLE001
        print("Config (.env loaded): FAIL  " + str(exc))
        ok_all = False
        print("=============================================")
        return int(not ok_all)

    embed_provider = getattr(settings, "embedding_provider", "").strip().lower()

    # ---------------- BGE-M3 (local model) ----------------
    bge_ok = False
    embed_info = None
    try:
        from app.providers.embeddings import EmbeddingProviderFactory
        provider = EmbeddingProviderFactory(settings).create()
        embed_info = provider.info()
        vec = provider.embed_texts(["متن تست فارسی"])
        dim = len(vec[0]) if vec else 0
        report("BGE-M3", yes(True) + _green_info(f" {embed_info.get('model')} dim={dim} dev={embed_info.get('device')}"))
        bge_ok = True
    except Exception as exc:  # noqa: BLE001
        model = getattr(settings, "local_embedding_model", "") or "BAAI/bge-m3"
        report("BGE-M3", yes(False))
        print("  Model:", model)
        print("  Detail: " + str(exc))
        print("  Hint: copy/download the model on this (Remote) server, or set LOCAL_MODEL_PATH to its local path.")

    # ---------------- Embedding provider ----------------
    provider_label = embed_info.get("provider") if embed_info else embed_provider
    dev = embed_info.get("device") if embed_info else "-"
    if embed_provider == "local" and not bge_ok:
        report("Embedding", yes(False) + " (local model not available; API fallback not used because provider=local)")
        ok_all = False
    else:
        report("Embedding", yes(bge_ok or embed_provider in ("openai",)) + _green_info(f" provider={provider_label} device={dev}"))
        ok_all = ok_all and (bge_ok or embed_provider == "openai")

    # ---------------- ChromaDB ----------------
    chroma_ok = False
    try:
        from app.rag.chroma_store import ChromaVectorStore
        store = ChromaVectorStore(collection_name=getattr(settings, "chroma_sql_collection", "sql_rag"))
        count = store.count()
        report("ChromaDB", yes(True) + _green_info(f" collection={settings.chroma_sql_collection} vectors={count}"))
        chroma_ok = True
    except Exception as exc:  # noqa: BLE001
        report("ChromaDB", yes(False) + _green_info(" " + str(exc)))

    # ---------------- SQL Server ----------------
    sql_ok = False
    try:
        from app.sql.client import SqlClient
        ping = SqlClient(settings).ping()
        sql_ok = ping.get("status") == "ok"
        report("SQL Server", yes(sql_ok) + _green_info(f" {ping.get('host','')}:{ping.get('port','')} db={ping.get('database','')} auth={ping.get('auth','')}"))
    except Exception as exc:  # noqa: BLE001
        report("SQL Server", yes(False) + _green_info(" " + str(exc)))

    ready = py_ok and bge_ok if embed_provider == "local" else (py_ok and (embed_provider in ("openai",)) and sql_ok)
    # SQL is only hard-required when we want to build/query — report readiness
    # for RAG = embedding + sql + (chroma optional but reported).
    ok_all = ok_all and True

    print()
    print("---------- CHECK DETAIL ----------")
    for line in out:
        print("  " + line)
    if torch_err:
        print("  Torch error:", torch_err)
    print()
    print("========== SUMMARY ==========")
    for line in out:
        print(line)
    verdict = sql_ok and (bge_ok if embed_provider == "local" else embed_provider == "openai")
    print(f"READY FOR RAG: " + yes(verdict).replace("OK", "YES").replace("FAIL", "NO"))
    print("=============================================")
    return int(not verdict)


def _green_info(text: str) -> str:
    try:
        return "\033[2m" + text + _RESET
    except Exception:  # noqa: BLE001
        return " " + text


if __name__ == "__main__":
    raise SystemExit(main())
