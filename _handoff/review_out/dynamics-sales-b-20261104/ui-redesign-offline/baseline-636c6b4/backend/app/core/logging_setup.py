"""Logging bootstrap for the application.

Ensures the app's own ``logger.info`` lines (e.g. the [STREAM]/[CHAT] metrics)
are actually visible in the terminal/server output. Python's default root level
is WARNING, which is why provider/debug lines often do not appear in
production. Call :func:`setup_logging` once, early (module import or entrypoint).
"""

import logging
import os
import sys
from pathlib import Path

_STD_FORMAT = "[%(asctime)s] %(levelname)s %(name)s: %(message)s"

# Default log file relative to the project root. Set LOG_DIR env to override.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # backend/.. = project
LOG_DIR = Path(os.environ.get("LOG_DIR", str(_PROJECT_ROOT / "data" / "logs")))


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logging to INFO with stdout + file handlers (idempotent)."""
    root = logging.getLogger()
    if any(getattr(h, "configured", False) for h in root.handlers):
        return

    formatter = logging.Formatter(_STD_FORMAT)

    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(formatter)
    stdout.configured = True  # type: ignore[attr-defined]
    root.addHandler(stdout)

    # Also persist to a rotating file under data/logs so an IIS/NSSM service
    # run still leaves a readable audit trail without exposing secrets.
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        from logging.handlers import RotatingFileHandler

        file_handler = RotatingFileHandler(
            LOG_DIR / "backend.log",
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.configured = True  # type: ignore[attr-defined]
        root.addHandler(file_handler)
    except Exception:  # noqa: BLE001 - logging must never crash startup
        pass

    root.setLevel(level)
    # Tame overly chatty third-party logs while keeping our INFO lines.
    for noisy in ("uvicorn", "uvicorn.error", "sentence_transformers", "httpx", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def short_presence(value) -> str:
    """True/False presence marker so secrets are never printed."""
    return "set" if value else "missing"
