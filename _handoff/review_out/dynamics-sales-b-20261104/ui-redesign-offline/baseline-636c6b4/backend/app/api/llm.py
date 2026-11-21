"""LLM diagnostics: Ollama health and an explicitly local synthetic Gemini probe.

Provides a dynamic, non-hard-coded view of the models Ollama actually has
installed, plus a dedicated health probe. Kept independent of RAG/Chroma so
these endpoints keep working even when the vector store or embedding stack is
broken.
The Gemini action accepts no chat, history, schema or CRM records.
"""

import time
import uuid

import httpx
from fastapi import APIRouter, Depends, Request, HTTPException
from pydantic import BaseModel, ConfigDict
from typing import Literal

from app.core.auth import Principal, get_authorized_principal
from app.core.config import get_settings
from app.services.model_registry import ModelRegistry

router = APIRouter(prefix="/llm", tags=["llm"])


@router.get('/connection')
def read_cloud_connection(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        return CloudConnectionStore(settings).public(principal)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.put('/connection')
async def save_cloud_connection(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, 'بدنهٔ تنظیمات معتبر نیست.') from None
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).save, principal, payload)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.get('/connection/profiles')
def list_connection_profiles(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        return CloudConnectionStore(settings).list_profiles(principal)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.post('/connection/profiles')
async def create_connection_profile(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, 'بدنهٔ درخواست معتبر نیست.') from None
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).save_profile, principal, payload)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.put('/connection/profiles/{profile_id}')
async def update_connection_profile(profile_id: str, request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, 'بدنهٔ درخواست معتبر نیست.') from None
    payload["id"] = profile_id
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).save_profile, principal, payload)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.delete('/connection/profiles/{profile_id}')
async def delete_connection_profile(profile_id: str, request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).delete_profile, principal, profile_id)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.post('/connection/select')
async def select_connection_profile(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'مدیریت اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, 'بدنهٔ درخواست معتبر نیست.') from None
    profile_id = (payload.get('profile_id') or '').strip()
    if not profile_id:
        raise HTTPException(400, 'شناسهٔ پروفایل الزامی است.')
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).set_active_profile, principal, profile_id)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.post('/connection/test')
async def test_connection_endpoint(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'آزمون اتصال فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, 'بدنهٔ درخواست معتبر نیست.') from None
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).test_connection, principal, payload)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


@router.post('/connection/consent')
async def record_cloud_consent(request: Request, principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    from starlette.concurrency import run_in_threadpool
    from app.services.cloud_connection import CloudConnectionStore
    from app.providers.base import ModelServiceError
    if getattr(request.state, 'local_test_authorized', False) is not True:
        raise HTTPException(403, 'تأیید هشدار ابری فعلاً فقط در پنل محلی مجاز است.')
    try:
        payload = await request.json()
    except ValueError:
        payload = {}
    consent = bool(payload.get('consent', True))
    try:
        return await run_in_threadpool(CloudConnectionStore(settings).set_consent, principal, consent)
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None


class SyntheticHealthRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    provider: Literal['gemini']


@router.post('/health')
def gemini_synthetic_health(payload: SyntheticHealthRequest, request: Request,
        principal: Principal = Depends(get_authorized_principal), settings=Depends(get_settings)):
    """Existing health action; fixed server text only, never chat/CRM inputs."""
    from app.providers.base import ModelServiceError
    from app.providers.gemini import GeminiProvider
    from app.providers.gemini_egress import recorded_budget, synthetic_scope, SYNTHETIC_PROBE_TEXT
    # This state is set by the existing capability middleware, not a body flag
    # or localhost/proxy IP alone. Its normal authorization is still required.
    if getattr(request.state,'local_test_authorized',False) is not True:
        raise HTTPException(403,'این آزمون فقط از مسیر محلی مجاز Vite قابل اجرا است.')
    rid=uuid.uuid4().hex
    started=time.perf_counter()
    try:
        provider=GeminiProvider(settings)
        with recorded_budget() as budget:
            with synthetic_scope(settings,(SYNTHETIC_PROBE_TEXT,),budget=budget,
                    deadline=time.monotonic()+25,request_id=rid):
                response=provider.generate(SYNTHETIC_PROBE_TEXT,max_tokens=64,stage='panel_synthetic_probe')
            if response.content.strip()!='OK':
                raise ModelServiceError('GEMINI_PROBE_UNEXPECTED','پاسخ آزمون با انتظار مصنوعی مطابقت نداشت.',502)
            return {'status':'success','provider':response.provider,'model':response.model,
                    'response':response.content,'dataset':'synthetic','request_id':rid,
                    'latency_ms':int((time.perf_counter()-started)*1000),
                    'budget_used':budget.used,'budget_limit':budget.limit}
    except ModelServiceError as exc:
        raise HTTPException(exc.status_code,detail=f'{exc} — Request ID: {rid}',
                            headers={'X-Request-ID':rid}) from None


@router.get("/models")
def list_llm_models(principal: Principal = Depends(get_authorized_principal)):
    """All selectable models with real Ollama availability + metadata.

    Reuses the model registry (which probes ``GET /api/tags``), so the list is
    always derived from the live server and never hard-coded. Returns
    ``name``, ``size``, ``modified_at``, ``available`` and ``provider`` per
    model.
    """
    settings=get_settings()
    registry = ModelRegistry(settings)
    from app.services.cloud_connection import connection_models
    models = connection_models(registry.list(),settings,principal)
    out = []
    for m in models:
        out.append({
            "name": m.get("id"),
            "provider": m.get("provider"),
            "available": m.get("available"),
            "size": m.get("size"),
            "modified_at": m.get("modified_at"),
            "display": m.get("display"),
            "reason": m.get("reason"),
        })
    return {"models": out, "count": len(out)}


@router.get("/health")
def llm_health(principal: Principal = Depends(get_authorized_principal)):
    """Live Ollama health: connectivity, model inventory and response time.

    If Ollama is unreachable, this returns ``ollama=unavailable`` plus a clear
    ``error`` string instead of raising, so the UI can distinguish a gateway
    problem from a model/config problem.
    """
    settings = get_settings()
    ollama_url = settings.ollama_base_url
    started = time.perf_counter()
    connected = False
    error = None
    installed: dict[str, dict] = {}
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{ollama_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            for item in data.get("models", []):
                name = item.get("name") or item.get("model")
                if name:
                    installed[name.strip()] = item
            connected = True
    except Exception as exc:  # noqa: BLE001
        error = str(exc)

    latency_ms = int((time.perf_counter() - started) * 1000)
    default_model = settings.ollama_model
    installed_lower = {k.lower() for k in installed}
    return {
        "ollama": "connected" if connected else "unavailable",
        "ollama_url": ollama_url,
        "models_count": len(installed),
        "models": sorted(installed.keys()),
        "default_model": default_model,
        "default_model_available": default_model.strip().lower() in installed_lower,
        "response_time_ms": latency_ms,
        "error": error,
    }
