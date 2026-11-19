"""The local owner admission boundary also applies to dashboard cache reads."""
from fastapi import Depends, HTTPException, Request

from app.core.auth import get_authorized_principal
from app.text2sql.dashboard import Dashboard


PATH = "/api/dashboard/owner"


def install(app, engine, principal, authorize):
    dashboard = Dashboard(engine, principal, authorize)

    def owner(request: Request, current=Depends(get_authorized_principal)):
        if current != principal or getattr(request.state, "authenticated_principal", None) != current or not authorize(current):
            raise HTTPException(403, "نشست مالک با دسترسی به داده لازم است.")

    @app.get(PATH, dependencies=[Depends(owner)])
    def read():
        return dashboard.status()

    @app.post(PATH + "/refresh", dependencies=[Depends(owner)])
    def refresh():
        value = dashboard.status(refresh=True)
        if "refreshing" not in value:
            raise HTTPException(429, "برای به‌روزرسانی دوباره کمی صبر کنید.",
                                headers={"Retry-After": str(value["retry_after"])})
        return value

    app.add_event_handler("startup", dashboard.start)
    app.add_event_handler("shutdown", dashboard.close)
