"""Single-port synthetic composition. No live enrollment or secret discovery."""
from __future__ import annotations

import argparse
import os
from shutil import copyfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / ".runtime-18006"
INSTALLATIONS = ROOT / "backend" / "app" / "text2sql" / "installations"


def fixture_service(runtime):
    from app.text2sql.catalog import load_installation
    from app.text2sql.fixture import FixtureModel, FixtureReader
    from app.text2sql.ledger import Ledger
    from app.text2sql.service import Service

    installation = load_installation(INSTALLATIONS / "fixture.json", environment="fixture")
    ledger = Ledger(runtime / "budget.sqlite3")
    ledger.usage()
    return Service(installation, FixtureModel(), FixtureReader(installation), ledger, runtime / "turns.jsonl")


def create_app(runtime, enabled):
    from app.sql_agent.mock_pilot import create_mock_app
    service = fixture_service(runtime)

    def configure(app, settings):
        from app.text2sql.routes import install

        install(app, settings, service)

    return create_mock_app(port=18006, runtime_dir=runtime, text2sql_enabled=enabled,
                           configure=configure)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--provision", action="store_true")
    group.add_argument("--fixture-metadata", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    RUNTIME.mkdir(exist_ok=True)
    if args.provision:
        from app.text2sql.ledger import Ledger

        Ledger(RUNTIME / "budget.sqlite3").provision()
        return
    if args.fixture_metadata:
        from app.text2sql.metadata import write_fixture_inventory

        write_fixture_inventory(INSTALLATIONS / "fixture.json", RUNTIME / "fixture-metadata.json")
        return
    os.environ["LOG_DIR"] = str(RUNTIME / "logs")
    state = RUNTIME / "state"
    state.mkdir(exist_ok=True)
    os.environ["LUNATECH_OWNER_STATE_DIR"] = str(state)
    # The legacy mock needs its tracked catalog to retain the off path.
    # The new mode uses only installations/fixture.json.
    copyfile(ROOT / "backend" / "app" / "schema_catalog.json", state / "schema_catalog.json")
    app = create_app(RUNTIME, os.environ.get("TEXT2SQL_ENABLED") == "1")
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=18006, workers=1, proxy_headers=False)


if __name__ == "__main__":
    main()
