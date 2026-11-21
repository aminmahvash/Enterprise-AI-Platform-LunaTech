"""Server-side diagnostic: find WHERE a /api/chat request fails on the server.

Run on the production machine with the project virtualenv:
    backend\\.venv\\Scripts\\python.exe backend\\diagnose.py            # connectivity only
    backend\\.venv\\Scripts\\python.exe backend\\diagnose.py --stream   # also try a real stream

It never prints secrets - only whether a value is SET or MISSING.
It isolates the hops:

   A) Frontend -> Backend            (probe /api/health + /api/chat/models on 127.0.0.1:8000)
   B) Backend  -> Ollama             (GET /api/tags; report qwen2.5:14b presence)
   C) Backend  -> Cloud API          (reachability of OPENAI_BASE_URL + key presence)
   D) Backend streaming              (SSE via /api/chat/stream, without the browser)
   E) IIS/ARR streaming              (only testable from a browser; see note)

If exactly A/C/D FAIL while Ollama is fine, the issue is upstream (IIS/ARR buffering).
If B or the provider itself FAILS, the issue is Backend->Provider, not IIS.
"""

import argparse
import json
import sys
import time

sys.path.insert(0, __file__ and "")
sys.path.insert(0, ".")

from app.core.config import get_settings
from app.core.logging_setup import short_presence, setup_logging

setup_logging()


def log_pass(section, ok, note=""):
    tag = "PASS" if ok else "FAIL"
    print(f"[{tag}] {section} {note}".rstrip())


def check_versions():
    import httpx
    import fastapi
    import uvicorn

    print("== VERSIONS ==")
    print(f"  python  : {sys.version.split()[0]}")
    print(f"  fastapi : {fastapi.__version__}")
    print(f"  uvicorn : {uvicorn.__version__}")
    print(f"  httpx   : {httpx.__version__}")


def check_config(settings):
    print("== CONFIG PRESENCE ==")
    print(f"  OLLAMA_BASE_URL = {settings.ollama_base_url}")
    print(f"  OLLAMA_MODEL    = {settings.ollama_model}")
    print(f"  OLLAMA_API_KEY  = {short_presence(getattr(settings, 'ollama_api_key', ''))}")
    print(f"  OPENAI_BASE_URL = {settings.openai_base_url}")
    print(f"  OPENAI_API_KEY  = {short_presence(settings.openai_api_key)}")
    print(f"  DEFAULT_PROVIDER= {settings.default_provider}")
    print(f"  EMBEDDING       = {settings.embedding_provider}")


def check_frontend_backend():
    import httpx

    print("== A) Frontend -> Backend ==")
    base = "http://127.0.0.1:8000"
    try:
        r = httpx.get(f"{base}/api/health", timeout=5)
        log_pass("health", r.status_code == 200, f"(status={r.status_code})")
    except Exception as exc:
        log_pass("health", False, f"({type(exc).__name__}: {exc})")
        print("   Backend may not be running. Start it first (start_backend.bat).")
        return False
    try:
        r = httpx.get(f"{base}/api/chat/models", timeout=8)
        models = r.json().get("models", [])
        log_pass("models endpoint", r.status_code == 200, f"(count={len(models)})")
    except Exception as exc:
        log_pass("models endpoint", False, f"({type(exc).__name__}: {exc})")
    return True


def check_ollama(settings, want_model):
    import httpx

    print("== B) Backend -> Ollama ==")
    url = f"{settings.ollama_base_url.rstrip('/')}/api/tags"
    try:
        r = httpx.get(url, timeout=8)
    except Exception as exc:
        log_pass("ollama reachable", False, f"({type(exc).__name__}: {exc})")
        return False, []
    log_pass("ollama reachable", r.status_code == 200, f"(status={r.status_code})")
    if r.status_code != 200:
        return False, []
    names = [m.get("name") or m.get("model") for m in r.json().get("models", [])]
    print(f"  installed: {names}")
    present = any((n or "").lower() == want_model.lower() for n in names)
    log_pass(f"model {want_model} installed", present)
    return True, names


def check_cloud(settings):
    import httpx

    print("== C) Backend -> Cloud API ==")
    log_pass("cloud key set", bool(settings.openai_api_key))
    log_pass("cloud base set", bool(settings.openai_base_url))
    try:
        r = httpx.get(settings.openai_base_url, timeout=8)
        # Any HTTP status (incl. 404/401) proves the host answered, so DNS/TLS/
        # firewall are fine; a real Cloud call is then testable with --stream.
        log_pass("cloud endpoint reachable", True, f"(host answered, status={r.status_code})")
    except Exception as exc:
        log_pass("cloud endpoint reachable", False, f"({type(exc).__name__}: {exc})")


def check_stream(settings, want_model, run_mode):
    import httpx

    print("== D) Backend streaming (no browser) ==")
    base = "http://127.0.0.1:8000"
    provider_mode = "cloud" if run_mode == "cloud" else "local"
    body = {
        "question": "یک جمله کوتاه بگو",
        "provider_mode": provider_mode,
        "model": want_model,
        "request_id": "diagnose",
    }
    n_chunks = 0
    t0 = time.perf_counter()
    first = None
    print(f"  [diag] request started ({provider_mode}, model={want_model})")
    try:
        # httpx.Timeout requires a default or all four phases explicitly.
        stream_timeout = httpx.Timeout(connect=8, read=120, write=8, pool=8)
        with httpx.stream(
            "POST", f"{base}/api/chat/stream", json=body, timeout=stream_timeout
        ) as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    now = time.perf_counter() - t0
                    if ev["type"] == "chunk" and first is None:
                        first = now
                        print(f"  [diag] first chunk/token received after {round(first, 2)}s")
                    if ev["type"] == "chunk":
                        n_chunks += 1
                    if ev["type"] == "error":
                        log_pass(f"stream {provider_mode}", False, f"(event error: {ev.get('detail')})")
                        return
                    if ev["type"] == "done":
                        print(f"  [diag] provider stream completed")
                        break
        total = time.perf_counter() - t0
        tok_sec = round(n_chunks / total, 2) if total > 0 and n_chunks else 0.0
        log_pass(
            f"stream {provider_mode}",
            n_chunks > 0,
            f"(streamed=True chunks={n_chunks} ttft={round(first, 2) if first else None}s "
            f"duration={round(total, 2)}s tokens_sec={tok_sec})",
        )
    except Exception as exc:
        log_pass(f"stream {provider_mode}", False, f"({type(exc).__name__}: {exc})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stream", action="store_true", help="run a real streaming call")
    parser.add_argument("--mode", choices=["auto", "local", "cloud"], default="auto")
    args = parser.parse_args()

    settings = get_settings()
    check_versions()
    check_config(settings)
    ok = check_frontend_backend()
    check_ollama(settings, settings.ollama_model)
    check_cloud(settings)
    if args.stream and ok:
        # cloud -> a cloud model; local -> the configured local (Ollama) model.
        test_model = settings.openai_model if args.mode == "cloud" else settings.ollama_model
        check_stream(settings, test_model, args.mode)

    print("\n== E) IIS/ARR streaming ==")
    print("   CANNOT be measured from inside the server. If A/C/D PASS but the")
    print("   browser shows the answer all-at-once / delayed, disable ARR response")
    print("   buffering for /api/chat/stream (see frontend/public/web.config).")


if __name__ == "__main__":
    main()
