"""Production entrypoint for the FastAPI backend.

Runs uvicorn with production-safe settings (no reload, no debug), suitable
for running as a Windows Service / NSSM or invoked by IIS. Paths are resolved
from the project root (see core/config.py), independent of the working
directory.

Usage:
    python run_production.py
"""

import uvicorn

from app.core.config import get_settings
from app.core.logging_setup import setup_logging

setup_logging()

host = get_settings().backend_host or "127.0.0.1"
port = get_settings().backend_port or 8000

if __name__ == "__main__":
    # SSE streaming requires a single worker: the in-process stream registry
    # (_ACTIVE_STREAMS) must be shared, so the /cancel endpoint can stop the
    # right live Ollama stream. Never raise workers above 1 for this build.
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        workers=1,
        reload=False,
    )
