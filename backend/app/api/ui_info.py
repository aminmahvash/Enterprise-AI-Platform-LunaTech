"""Read-only display data for the authenticated owner chat."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request, Response

from app.core.auth import get_authorized_principal
from app.core.config import get_settings
from app.core.container import get_container
from app.sql_agent.catalog import SqlAccessDenied, require_pilot_data_access

router = APIRouter()
PATH = "/api/ui_info"
TEHRAN = ZoneInfo("Asia/Tehran")


def install(app, allowed_get_routes):
    app.include_router(router)
    allowed_get_routes.add(PATH)


def _entries(path):
    try:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # A concurrent append may leave a partial last line.
                if isinstance(record, dict):
                    yield record
    except (OSError, UnicodeError):
        return


def _daily_usage(sink, metrics_path):
    """Join existing counters to dated traces. Unattributed usage stays unknown."""
    if sink is None:
        return None
    today = datetime.now(TEHRAN).date()
    requests = {}
    paths = [sink.path, *(sink.folder / f"owner-trace.{i}.jsonl" for i in range(1, sink.backups + 1))]
    for path in paths:
        for row in _entries(path):
            trace_id = row.get("trace_id")
            event = row.get("event")
            if not isinstance(trace_id, str) or event not in {"request_received", "request_completed",
                    "request_failed", "request_cancelled", "external_model_attempt"}:
                continue
            try:
                instant = datetime.fromisoformat(row.get("utc"))
            except (TypeError, ValueError):
                continue
            if instant.tzinfo is None or instant.astimezone(TEHRAN).date() != today:
                continue
            turn = requests.setdefault(trace_id, {"models": set()})
            if event == "external_model_attempt":
                provider, model = row.get("provider"), row.get("model")
                if all(isinstance(v, str) and v and v != "other" for v in (provider, model)):
                    turn["models"].add((provider, model))
                else:
                    turn["unattributed"] = True
            elif event == "request_received":
                turn["start"] = instant
            else:
                turn["end"] = instant
    tokens = {}
    for row in _entries(metrics_path):
        request_id, usage = row.get("request_id"), row.get("tokens")
        if isinstance(request_id, str) and request_id and isinstance(usage, dict):
            trace_id = sink.pseudo(request_id)
            if trace_id in requests:
                tokens[trace_id] = usage
    totals = defaultdict(lambda: {"requests": 0, "timings": 0, "elapsed_ms": 0,
                                  "input_tokens": None, "output_tokens": None, "total_tokens": None,
                                  "usage_samples": 0})
    for trace_id, turn in requests.items():
        if "start" not in turn or "end" not in turn:
            continue
        for model_key in turn["models"]:
            entry = totals[model_key]
            entry["requests"] += 1
            elapsed = (turn["end"] - turn["start"]).total_seconds() * 1000
            if elapsed >= 0:
                entry["timings"] += 1
                entry["elapsed_ms"] += elapsed
            usage = tokens.get(trace_id)
            if len(turn["models"]) != 1 or turn.get("unattributed") or usage is None:
                continue
            entry["usage_samples"] += 1
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                value = usage.get(key)
                if type(value) is int and value >= 0:
                    entry[key] = (entry[key] or 0) + value
    return [dict(provider=provider, model=model, **entry) for (provider, model), entry in sorted(totals.items())]


@router.get(PATH)
def info(request: Request, response: Response,
         principal=Depends(get_authorized_principal), settings=Depends(get_settings)):
    response.headers["Cache-Control"] = "no-store"
    # The owner runtime keeps the pinned source snapshot in memory. Intersect
    # it with this principal's existing grant before exposing display names.
    trace = getattr(request.app.state, "owner_trace", None)
    snapshot = getattr(trace, "snapshot", None)
    if snapshot is None:
        container = request.app.dependency_overrides.get(get_container)
        store = getattr(container(), "semantic_catalog_store", None) if container else None
        snapshot = getattr(store, "base", None)
    tables = None
    if snapshot is not None:
        try:
            require_pilot_data_access(replace(snapshot, access_grant=getattr(principal, "sql_grant", None)))
        except SqlAccessDenied:
            pass
        else:
            tables = [{"name": spec["physical_name"],
                       "technical_id": name,
                       "label": spec.get("semantic", {}).get("label_fa") or spec["physical_name"],
                       "status": "قابل افزودن"}
                      for name, spec in snapshot.sources.items()]
            dependency = request.app.dependency_overrides.get(get_container)
            container = dependency() if dependency else None
            engine = getattr(getattr(container, "chat_service", None), "_unified_sql", None)
            manager = getattr(engine, "schema_manager", None)
            if manager is not None:
                active = manager.state()
                for table in tables:
                    spec = snapshot.sources[table["technical_id"]]
                    physical = f"[{spec['schema']}].[{spec['physical_name']}]"
                    detail = active["source_details"].get(physical)
                    if detail:
                        table.update(label=detail["title"] or table["name"], status=f"فعال در v{active['active']}")
    return {"tables": tables, "today": _daily_usage(trace, Path(settings.sql_agent_log_path)),
            "knowledge": {"enabled": False}}
