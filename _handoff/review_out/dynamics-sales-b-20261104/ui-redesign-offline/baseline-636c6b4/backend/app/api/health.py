"""Health endpoint for load-balancer / IIS reverse-proxy checks."""

from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health():
    settings = get_settings()
    if getattr(settings, "pilot_mode", False):
        return HealthResponse(
            status="ok",
            app=settings.app_name,
            version=settings.app_version,
            default_provider="local",
            sql=None,
            ollama=None,
        )
    sql_status = None
    if settings.sql_host:
        try:
            from app.services.status import _sql_status

            sql_status = _sql_status(settings)
        except Exception:  # noqa: BLE001
            sql_status = {"status": "error", "detail": "SQL check failed"}
    ollama_status = None
    try:
        from app.services.status import _ollama_status

        ollama_status = _ollama_status(settings)
    except Exception:  # noqa: BLE001
        ollama_status = {"status": "error", "detail": "Ollama check failed"}
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        default_provider=settings.default_provider,
        sql=sql_status,
        ollama=ollama_status,
    )