"""Dashboard API: serves generated HTML dashboards and detects dashboard asks.

Kept separate from analytics so visualization remains an optional add-on.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pathlib import Path

from app.core.auth import Principal, get_authorized_principal
from app.core.config import get_settings
from app.core.container import Container, get_container

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# Keywords that signal a dashboard / visualization request from a user.
DASHBOARD_KEYWORDS = (
    "dash", "داشبورد", "نمودار", "chart", "چارت", "visual", "تجسم", "گراف",
)


def is_dashboard_request(question: str) -> bool:
    return any(k in (question or "").lower() for k in DASHBOARD_KEYWORDS)


@router.get("/{name}", response_class=HTMLResponse)
def get_dashboard(
    name: str,
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
):
    settings = get_settings()
    path = Path(settings.data_dir) / "dashboards" / f"{name}.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Dashboard یافت نشد. ابتدا یک سؤال داشبوردی بپرسید.")
    return path.read_text(encoding="utf-8")
