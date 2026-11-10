"""Optional wiring for an already authorized 18006 host.

The shipped launcher uses a synthetic host. This composition requires a
trusted authentication adapter, an existing Reader DSN and local model,
and an owner-approved installation projection.
"""
from pathlib import Path

from app.text2sql.catalog import load_installation
from app.text2sql.ledger import Ledger
from app.text2sql.provider import LocalModel
from app.text2sql.reader import LiveReader
from app.text2sql.routes import install
from app.text2sql.service import Service

MISSION_ROOT = Path(__file__).resolve().parents[3]


def install_live(app, settings, reviewed_catalog, approved_model, *, authorization_check):
    if not settings.text2sql_enabled or settings.backend_port != 18006 or settings.backend_host != "127.0.0.1":
        raise ValueError("Live adapter requires the explicitly enabled isolated host")
    installation = load_installation(reviewed_catalog, environment="live")
    if not installation.sources or installation.database != "LunaGroup_MSCRM":
        raise ValueError("A reviewed catalog for the approved Reader database is required")
    runtime = MISSION_ROOT / ".runtime-18006"
    ledger = Ledger(runtime / "budget.sqlite3")
    ledger.usage()
    service = Service(installation, LocalModel(approved_model, ledger), LiveReader(settings, ledger, installation),
                      ledger, runtime / "turns.jsonl", authorization_check=authorization_check)
    install(app, settings, service)
