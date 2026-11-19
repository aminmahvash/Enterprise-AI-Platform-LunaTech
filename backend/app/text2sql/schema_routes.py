"""Isolated owner-only schema administration."""
from uuid import uuid4
from traceback import extract_tb

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.auth import get_authorized_principal
from app.core.request_lifetime import Lifetime, active_lifetime
from app.sql_agent.trace import bind_http_trace, event
from app.text2sql.schema_manager import Activate, ActivateBatch, BuildDraft, Deactivate, ObjectSelection, Rollback
from app.text2sql.schema_metadata import SchemaError, UNAVAILABLE
from app.text2sql.reader import ReadError


def install(app, manager, principal, authorize):
    router = APIRouter(prefix="/api/schema")

    def owner(request: Request, current=Depends(get_authorized_principal)):
        if current != principal or not authorize(current) or getattr(request.state, "authenticated_principal", None) != current:
            raise HTTPException(403, "نشست مالک یا ادمین لازم است.")
        return current

    def run(action, work, *, local=False):
        rid = uuid4().hex
        bind_http_trace(rid)
        try:
            with active_lifetime(Lifetime(local=local)):
                result = work(rid)
        except PermissionError:
            raise HTTPException(403, "مجوز خواندن متادیتا تأیید نشد.") from None
        except ReadError as error:
            raise HTTPException(403 if error.code == "permission" else 503, UNAVAILABLE) from None
        except SchemaError as error:
            event(rid, "schema_operation_rejected", stage=action, reason_code=error.reason_code,
                  field=error.field, conflicting_table=error.conflicting_table)
            raise HTTPException(409, error.detail()) from None
        except Exception as error:
            if action in {"activate", "activate_batch"}:
                # Record only application frames and a class, never exception text or SQL values.
                frames = [[frame.name, frame.lineno] for frame in extract_tb(error.__traceback__)
                          if frame.filename.endswith(("schema_routes.py", "schema_manager.py", "schema_metadata.py"))]
                kinds = {"TypeError", "AttributeError", "KeyError", "OSError", "RuntimeError", "ValueError"}
                kind = type(error).__name__
                event(rid, "schema_operation_failed", stage="activate",
                      schema_frames=frames, error_type=kind if kind in kinds else "Exception")
                raise HTTPException(503, "فعال‌سازی کامل نشد و نسخهٔ فعال تغییر نکرد. کد پیگیری را بررسی کنید.") from None
            if not isinstance(error, (OSError, RuntimeError, ValueError, KeyError)):
                raise
            raise HTTPException(503, "عملیات اسکیما کامل نشد.") from None
        event(rid, "schema_operation", status="done", stage=action)
        return {**result, "request_id": rid}

    @router.get("/discover")
    def discover(q: str = Query("", max_length=128), offset: int = Query(0, ge=0, le=20000),
                 limit: int = Query(20, ge=1, le=50), current=Depends(owner)):
        return run("discover", lambda rid: manager.discover(q.strip(), offset, limit, rid))

    @router.get("/columns")
    def columns(schema: str = Query(min_length=1, max_length=128), table: str = Query(min_length=1, max_length=128),
                current=Depends(owner)):
        return run("columns", lambda rid: {"columns": manager.metadata.columns(schema, table, rid)[0]})

    @router.get("/versions")
    def versions(current=Depends(owner)):
        from app.text2sql.runtime_flags import effective_flags
        return run("versions", lambda _: {**manager.state(),
                   "flags": effective_flags(manager.features) if hasattr(manager, "features") else {}})

    @router.post("/build-draft")
    def build(body: BuildDraft, current=Depends(owner)):
        return run("build_draft", lambda rid: manager.build(current, body, rid), local=body.provider == "local")

    @router.post("/activate")
    def activate(body: Activate, current=Depends(owner)):
        return run("activate", lambda rid: manager.activate(current, body, rid))

    @router.post("/activate-batch")
    def activate_batch(body: ActivateBatch, current=Depends(owner)):
        return run("activate_batch", lambda rid: manager.activate_batch(current, body.items, rid, body.audit_note))

    @router.post("/preview")
    def preview(body: ObjectSelection, current=Depends(owner)):
        return run("preview", lambda rid: manager.metadata.preview(body.schema_name, body.table, body.columns, rid))

    @router.post("/deactivate")
    def deactivate(body: Deactivate, current=Depends(owner)):
        return run("deactivate", lambda rid: manager.deactivate(body, rid))

    @router.post("/rollback")
    def rollback(body: Rollback, current=Depends(owner)):
        return run("rollback", lambda rid: manager.rollback(body, rid))

    app.include_router(router)
