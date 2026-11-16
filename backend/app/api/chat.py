"""Chat API endpoint."""

import json
import asyncio
import logging
import threading
import time
import traceback
import uuid
from queue import Empty, Full, Queue
from threading import Event, Lock
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.audit import log_audit_event
from app.core.auth import Principal, get_authorized_principal
from app.core.config import Settings, get_settings
from app.core.container import Container, get_container
from app.core.provider_policy import ProviderPolicyViolation, validate_provider_request
from app.providers.base import ModelServiceError
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.gates import ProviderBusy, ProviderWaitTimeout
from app.services.session_ids import (
    REQUEST_INVALID_CODE,
    REQUEST_INVALID_MESSAGE,
    SESSION_INVALID_CODE,
    SESSION_INVALID_MESSAGE,
    classify_request_id,
    classify_session_id,
    new_request_id,
    new_session_id,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

def _connection_profile(payload, principal, settings, container, general_model):
    """Owner requests bind the pinned runtime profile, including isolated rotation."""
    if general_model:return None
    owner=getattr(principal,'auth_source','')=='local_owner_session'
    choices=getattr(container,'owner_profiles',None)
    if owner and choices is not None:
        from app.sql_agent.owner_models import is_forbidden_model
        target_model = payload.model
        target_conn = payload.connection_id
        target_prov = payload.provider_mode

        if target_model and is_forbidden_model(target_model):
            raise HTTPException(status_code=403,detail='[403] مدل انتخابی ممنوع است.')

        if not target_model and not target_conn and not target_prov:
            default_choice = getattr(container, 'owner_default_profile', None)
            if default_choice is None:
                default_choice = next((p for p in choices if p.get('provider') == 'local' and p.get('model') == 'qwen2.5:14B'), choices[0] if choices else None)
            if default_choice is not None:
                return dict(default_choice)
            raise HTTPException(status_code=403,detail='Approved owner profile required')

        matches = []
        for p in choices:
            prov_match = (target_prov is None or p.get('provider') == target_prov)
            conn_match = (target_conn is None or p.get('id') == target_conn)
            mod_match = (target_model is None or p.get('model') == target_model or p.get('id') == target_model)
            if prov_match and conn_match and mod_match:
                matches.append(p)

        if len(matches) >= 1:
            return dict(matches[0])
        raise HTTPException(status_code=400,detail=f'پروفایل انتخابی معتبر نیست: {target_model or target_prov or target_conn}')
    if owner and getattr(container.chat_service,'_owner_snapshot_loader',None) is not None:
        raise HTTPException(status_code=403,detail='Pinned owner profiles unavailable')
    # The ordinary application keeps its original connection/consent policy.
    # Dedicated owner_session always supplies owner_profiles above.
    from app.services.cloud_connection import CloudConnectionStore
    store=CloudConnectionStore(settings);active=None
    if payload.connection_id:active=store.get_profile(principal,payload.connection_id)
    elif payload.provider_mode in ('openai','anthropic','gemini','custom'):
        profile=store.get_active_profile(principal)
        if profile and profile.get('provider')==payload.provider_mode:active=profile
        else:
            for profile in store._read_state(principal).get('profiles',[]):
                if profile.get('provider')==payload.provider_mode and (not payload.model or profile.get('model')==payload.model):
                    active=profile;break
    if active and active.get('provider') in ('openai','anthropic','gemini','custom') and not store._read_state(principal).get('consent_given',False):
        raise HTTPException(status_code=403,detail='[403] برای استفاده از اتصال ابری، تأیید صریح شفافیت ارسال اطلاعات در تنظیمات اتصال مدل الزامی است.')
    return active
# Active streams keyed by request id. Values are per-run dicts holding the
# run's own cancel event, a trusted principal key, an owner token, a lifecycle state and the SSE
# slot lease, so cleanup can only settle the entry that belongs to the same
# run (never a reused id's entry) and every resource has exactly one owner.
_ACTIVE_STREAMS: dict[str, dict] = {}
_STREAM_LOCK = Lock()
_STREAM_HEARTBEAT_SECONDS = 15.0
# Reservation TTL (seconds) for an entry whose generator never started:
# registration is necessary pre-SSE (for 409/503 decisions), but a run that
# never begins iteration must not pin a slot or an id forever. Sweeping
# happens lazily on the next registration (no reaper thread).
_RESERVATION_TTL_SECONDS = 15.0


def _sweep_expired_locked(now: float) -> None:
    """Drop reserved-but-never-started entries past TTL (caller holds lock).

    Each swept entry's slot lease is released exactly once here; the late
    generator, if it ever runs, finds no entry and starts no work.
    """
    expired = [
        rid for rid, entry in _ACTIVE_STREAMS.items()
        if isinstance(entry, dict) and entry.get("state") == "reserved"
        and now - float(entry.get("reserved_at", now)) > _RESERVATION_TTL_SECONDS
    ]
    for rid in expired:
        entry = _ACTIVE_STREAMS.pop(rid, None)
        slot = entry.get("slot") if isinstance(entry, dict) else None
        if slot is not None:
            slot.release()
        logger.error("[STREAM] reservation_expired request_id=%s", rid)


def _register_run(request_id: str, cancel_event: Event,
                  owner: object, *, principal: Principal | None = None) -> tuple:
    """Register a run: duplicate check first, then capacity, then reserve.

    Returns ``(entry, slot_lease, outcome)`` with outcome in
    ``{"registered", "duplicate", "exhausted"}``. A duplicate active id is
    rejected with 409 even when capacity is exhausted (never 503).
    """
    from app.core.config import get_settings
    from app.services.gates import stream_gate

    settings = get_settings()
    cap = max(1, int(getattr(settings, "stream_max_concurrent", 3) or 3))
    slot_timeout = float(getattr(settings, "stream_slot_timeout_seconds", 5.0) or 5.0)
    now = time.monotonic()
    with _STREAM_LOCK:
        _sweep_expired_locked(now)
        if request_id in _ACTIVE_STREAMS:
            return None, None, "duplicate"
    lease = stream_gate().acquire(cap, cap, slot_timeout, kind="stream")
    if lease is None:
        return None, None, "exhausted"
    with _STREAM_LOCK:
        if request_id in _ACTIVE_STREAMS:
            lease.release()
            return None, None, "duplicate"
        # Principal comes from the authenticated server dependency. The opaque
        # owner token remains separate: it protects cleanup against ID reuse.
        principal_key = ((principal.organization_id, principal.user_id)
                         if isinstance(principal, Principal) else None)
        entry = {"event": cancel_event, "owner": owner, "principal_key": principal_key, "state": "reserved",
                 "reserved_at": now, "slot": lease}
        _ACTIVE_STREAMS[request_id] = entry
        return entry, lease, "registered"


def _claim_run(request_id: str, owner: object) -> bool:
    """First-iteration claim: reserved -> active (atomic under lock)."""
    with _STREAM_LOCK:
        entry = _ACTIVE_STREAMS.get(request_id)
        if not isinstance(entry, dict) or entry.get("owner") is not owner:
            return False
        if entry.get("state") != "reserved":
            return False
        entry["state"] = "active"
        return True


def _settle_run(request_id: str, owner: object, lease) -> bool:
    """Terminal cleanup: pop only our own entry, release our slot once.

    Returns True when this run owned the entry. A missing or foreign entry
    means a sweep (or a newer run) already settled: the slot was released
    exactly once there, so nothing is released here and no warning fires.
    """
    owned = False
    with _STREAM_LOCK:
        current = _ACTIVE_STREAMS.get(request_id)
        if isinstance(current, dict) and current.get("owner") is owner:
            _ACTIVE_STREAMS.pop(request_id, None)
            current["state"] = "terminal"
            owned = True
    if owned and lease is not None and not lease.released:
        lease.release()
    return owned


def _rid(payload: ChatRequest) -> str:
    return (getattr(payload, "request_id", None) or "").strip() or uuid.uuid4().hex[:12]


def _model_policy_target(payload,principal,container):
    """General has its own pinned Groq scope; SQL keeps the selected model.

    The same local classifier is used by dispatch. No raw text is delegated
    to choose a route, and no client-supplied provider grants a destination.
    """
    plan=None
    if getattr(principal,'general_chat_enabled',False) and getattr(principal,'auth_source','')=='local_owner_session':
        policy=container.chat_service._sql_agent()._profile_factory
        if getattr(policy,'catalog_llm',False):
            from app.services.conversation_flow import TurnPlan
            plan=TurnPlan(payload.question,'DATA',0,visible_result_id=payload.visible_result_id)
            return payload.provider_mode,payload.model,False,plan
        from app.services.conversation_flow import plan_turn
        store=container.chat_service.session_store
        plan=(store.preview_owner_turn(payload.question,payload.session_id)
              if payload.session_id and store.check_ownership(payload.session_id,principal.organization_id,principal.user_id)
              else plan_turn(payload.question,{},[],'',1))
        if plan.row_reference is not None and payload.visible_result_id is not None and payload.visible_result_id!=(plan.row_reference or {}).get('result_id'):
            from dataclasses import replace
            plan=replace(plan,route='CLARIFY',row_reference=None,row_index=None,
                answer='جدول قابل مشاهده با مرجع فعلی گفتگو یکسان نیست؛ فهرست را دوباره درخواست کنید.',reason='visible_result_changed')
        if plan.route in ('LOCAL','CLARIFY'):
            # Immutable local plans cannot invoke a provider or data query.
            # A stale preflight is rejected again by the service turn version.
            return None,None,False,plan
        if plan.route=='ROW_DETAIL':
            return payload.provider_mode,payload.model,False,plan
        from datetime import datetime,timezone
        sql_end=getattr(getattr(principal,'sql_grant',None),'expires_at',None)
        if plan.route=='DATA' and sql_end is not None and datetime.now(timezone.utc)>=sql_end:
            return None,None,True,plan
        if plan.route=='GENERAL_CHAT':
            policy=container.chat_service._sql_agent()._profile_factory
            profile=getattr(policy,'profile',None)
            if not isinstance(profile,dict):
                raise HTTPException(status_code=503,detail='پروفایل مجاز گفتگوی عمومی در دسترس نیست.')
            return profile['provider'],profile['model'],True,plan
    return payload.provider_mode,payload.model,False,plan


def _ingress_question(payload, principal, container):
    from app.core.text_normalization import transliterate_qwerty_persian

    question = payload.question.strip()
    engine = getattr(container.chat_service, "_unified_sql", None)
    if getattr(principal, "auth_source", "") == "local_owner_session" and getattr(engine, "model_first", False):
        return question
    return transliterate_qwerty_persian(question)


def _resolve_ids(
    payload: ChatRequest,
    principal: Principal,
    store,
    *,
    pre_sse: bool,
) -> tuple[str, str]:
    """Validate or mint session/request ids with stable ownership behaviour.

    Missing (absent/``None``) ids are minted server-side exactly once here;
    new sessions are bound to the authenticated principal.
    Existing sessions MUST be owned by the caller's (org, user) pair.
    Unknown or foreign sessions receive an indistinguishable 404.
    """
    session_status, session_value = classify_session_id(payload.session_id)
    if session_status == "invalid":
        raise HTTPException(
            status_code=422,
            detail=f"[422] {SESSION_INVALID_MESSAGE} (code={SESSION_INVALID_CODE})",
        )
    request_status, request_value = classify_request_id(payload.request_id)
    if request_status == "invalid":
        raise HTTPException(
            status_code=422,
            detail=f"[422] {REQUEST_INVALID_MESSAGE} (code={REQUEST_INVALID_CODE})",
        )
    from app.sql_agent.trace import http_trace_context,bind_http_trace
    context=http_trace_context()
    request_id = request_value if request_value is not None else (context or {}).get('request_id') or new_request_id()
    bind_http_trace(request_id)

    if session_value is not None:
        # Client presented an existing session_id: strictly verify ownership
        if not store.check_ownership(session_value, principal.organization_id, principal.user_id):
            log_audit_event(
                request_id=request_id,
                principal=principal,
                route="/api/chat" if not pre_sse else "/api/chat/stream",
                action="session_access",
                outcome="deny",
                reason_code="SESSION_NOT_FOUND_OR_FORBIDDEN",
            )
            # Indistinguishable 404 between non-existent and belonging to another user
            raise HTTPException(status_code=404, detail="[404] نشست یافت نشد.")
        session_id = session_value
    else:
        # Server mints fresh session_id and binds it to the current principal
        session_id = new_session_id()
        store.bind_session(session_id, principal.organization_id, principal.user_id)

    return session_id, request_id


def _stream_settings() -> tuple[int, float]:
    """Bounded-handoff settings (queue slots, one put/get slice)."""
    from app.core.config import get_settings

    settings = get_settings()
    return (
        max(1, int(getattr(settings, "stream_queue_maxsize", 100) or 100)),
        max(0.5, float(getattr(settings, "stream_queue_timeout_seconds", 5.0) or 5.0)),
    )


def _stall_timeout() -> float:
    """Sustained-full-queue window before a controlled stall failure."""
    from app.core.config import get_settings

    return max(0.5, float(
        getattr(get_settings(), "consumer_queue_stall_timeout_seconds", 5.0) or 5.0))


def _terminal_timeout() -> float:
    """Single-attempt timeout for terminal/error puts (no unbounded retry)."""
    from app.core.config import get_settings

    return max(0.5, float(
        getattr(get_settings(), "transport_send_timeout_seconds", 10.0) or 10.0))


def _detail(status: int, detail: str, request_id: str) -> str:
    """Readable error string carrying the request id (no secrets)."""
    return f"[{status}] request_id={request_id} {detail}"


def _sse(event: dict) -> str:
    """Encode one normalized SSE event without buffering a response body."""
    from app.sql_agent.trace import event as trace_event,public_trace_id
    rid=event.get('request_id')
    if rid:event={**event,'trace_id':public_trace_id(rid)}
    if event.get('type') in ('done','error','stream_started'):
        trace_event(rid,'sse_terminal' if event.get('type')!='stream_started' else 'sse_started',
            status=event.get('type'),done_count=1 if event.get('type')=='done' else 0)
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _stream_error_component(exc: Exception) -> str:
    """Classify a stream error without ever masking the original exception.

    Importing ``httpx`` inside this small mapper protects the SSE error path if
    an incomplete deployment has a dependency/import problem.  The fallback
    component still lets the caller send an SSE error instead of raising a
    secondary ``NameError`` while handling the original failure.
    """
    try:
        import httpx

        if isinstance(exc, httpx.ConnectError):
            return "HTTP_CLIENT"
        if isinstance(exc, (httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.HTTPStatusError)):
            return "OLLAMA_OR_CLOUD"
    except Exception:  # noqa: BLE001 - error classification must never fail
        return "FASTAPI"
    return "FASTAPI"


@router.post("", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
):
    engine = getattr(container.chat_service, "_unified_sql", None)
    if payload.fluent_result_id is not None:
        answers = getattr(engine, "fluent_answers", None)
        if (getattr(principal, "auth_source", "") != "local_owner_session" or answers is None
                or not payload.session_id or not payload.model
                or not container.chat_service.session_store.check_ownership(
                    payload.session_id, principal.organization_id, principal.user_id)):
            raise HTTPException(404, "نتیجهٔ توضیح در این نشست پیدا نشد.")
        from app.sql_agent.trace import bind_http_trace

        profile = _connection_profile(payload, principal, settings, container, False)
        request_id = new_request_id()
        bind_http_trace(request_id)
        explanation = await asyncio.to_thread(
            answers.request, principal, payload.session_id, payload.fluent_result_id,
            (profile["provider"], profile["model"]), request_id, cancel=payload.cancel_fluent,
            status_only=payload.fluent_status_only)
        if explanation is None:
            raise HTTPException(404, "نتیجهٔ توضیح در این نشست پیدا نشد.")
        return ChatResponse(answer=explanation.get("answer", ""), kind="fluent_explanation",
                            meta={key: value for key, value in explanation.items() if key != "answer"},
                            request_id=request_id, session_id=payload.session_id)
    if getattr(principal, "auth_source", "") != "local_owner_session" or not getattr(engine, "model_first", False):
        from anyio import to_thread

        return await to_thread.run_sync(_chat_sync, payload, principal, container, settings)
    from app.core.request_lifetime import Lifetime, POLL_SECONDS, active_lifetime

    stopped = Event()
    with active_lifetime(Lifetime(lambda: not stopped.is_set(), local=payload.provider_mode == 'local')):
        worker = asyncio.create_task(asyncio.to_thread(_chat_sync, payload, principal, container, settings,
                                                      cancel_event=stopped))
    try:
        while not worker.done():
            if await request.is_disconnected():
                stopped.set()
            await asyncio.wait({worker}, timeout=POLL_SECONDS)
        return worker.result()
    finally:
        stopped.set()


def _chat_sync(payload, principal, container, settings, *, cancel_event=None):
    question = _ingress_question(payload, principal, container)
    payload.question = question
    from app.sql_agent.trace import event, fingerprint
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")

    # 1. Provider & model policy check
    try:
        policy_mode,policy_model,general_model,owner_turn_plan=_model_policy_target(payload,principal,container)
        if policy_mode is not None:validate_provider_request(policy_mode, policy_model, settings)
    except (ProviderPolicyViolation, ModelServiceError) as exc:
        raise HTTPException(status_code=getattr(exc, 'status_code', 400), detail=str(exc))

    # 2. File policy check
    if (payload.file_ids or payload.file_id) and not getattr(settings, "pilot_allow_files", False):
        raise HTTPException(status_code=403, detail="[403] استفاده از فایل در نسخه پایلوت غیرفعال است.")

    # 3. Session ownership check & server ID resolution
    session_id, request_id = _resolve_ids(
        payload, principal, container.chat_service.session_store, pre_sse=False
    )
    event(request_id, 'request_received', endpoint='/api/chat', mode=payload.provider_mode,
          input_hash=fingerprint(payload.question), received_hash=fingerprint(question))
    started = time.perf_counter()
    logger.info("[CHAT] request received request_id=%s streaming=False user=%s", request_id, principal.user_id)
    log_audit_event(
        request_id=request_id,
        principal=principal,
        route="/api/chat",
        action="ask",
        outcome="allow",
        reason_code="AUTHORIZED",
    )
    try:
        event(request_id, 'dispatch_entered', transport='normal')
        effective_history = None  # Client history is untrusted; SessionStore on server is authoritative

        active_conn = _connection_profile(payload,principal,settings,container,general_model)

        is_owner = getattr(principal, 'auth_source', '') == 'local_owner_session'
        if is_owner:
            from app.sql_agent.trace import register_owner_request, set_owner_interactive
            register_owner_request(request_id)
            set_owner_interactive(True)
        try:
            result = container.chat_service.ask(
                question,
                file_ids=payload.file_ids,
                all_files=payload.all_files,
                max_tokens=payload.max_tokens,
                session_id=session_id,
                provider_mode=payload.provider_mode,
                model_override=payload.model,
                image_b64=payload.image_b64,
                request_id=request_id,
                date_filter=payload.date_filter,
                history=effective_history,
                principal=principal,
                time_filter=payload.time_filter,
                connection_profile=active_conn,
                owner_turn_plan=owner_turn_plan,
                **({"candidate_id": payload.candidate_id} if payload.candidate_id else {}),
                **({"cancel_event": cancel_event} if cancel_event is not None else {}),
            )
        finally:
            if is_owner:
                from app.sql_agent.trace import unregister_owner_request
                unregister_owner_request(request_id)
        logger.info(
            "[CHAT] completed request_id=%s provider=%s model=%s duration=%.3fs",
            request_id, result.provider, result.model, time.perf_counter() - started,
        )
        status = (result.meta or {}).get('status')
        event(request_id, 'request_cancelled' if status=='cancelled' else
              ('request_failed' if status not in (None,'done','clarify') else 'request_completed'),
              response_source=(result.meta or {}).get('response_source', (result.meta or {}).get('source_type')), status=status)
    except ModelServiceError as exc:
        event(request_id, 'request_failed', code=exc.code)
        logger.warning("[CHAT] model_service_failed request_id=%s code=%s", request_id, exc.code)
        raise HTTPException(status_code=exc.status_code, detail=_detail(exc.status_code, str(exc), request_id),
                            headers={"X-Request-ID": request_id})
    except ValueError as exc:
        # Validation-shaped failures carry a fixed message; raw args (which
        # may echo paths or identifiers) stay out of ordinary logs.
        logger.error("[CHAT] ValueError request_id=%s type=%s", request_id, type(exc).__name__)
        logger.debug("[CHAT] ValueError request_id=%s args=%s", request_id, exc.args)
        raise HTTPException(status_code=400, detail=_detail(400, str(exc), request_id), headers={"X-Request-ID": request_id})
    except (ProviderBusy, ProviderWaitTimeout) as exc:
        # Provider capacity rejected before any header was sent: fail closed
        # with a stable code, never a generic 502.
        logger.error("[CHAT] provider_capacity request_id=%s code=%s", request_id, exc.code)
        raise HTTPException(status_code=503, detail=f"[503] {exc.message} (code={exc.code})",
                            headers={"X-Request-ID": request_id})
    except Exception as exc:  # noqa: BLE001
        # Client and ordinary logs carry no raw internals (SQL text and
        # parameters must never leak through error paths); the traceback
        # stays available at debug level for operators.
        logger.error("[CHAT] exception request_id=%s type=%s", request_id, type(exc).__name__)
        logger.debug("[CHAT] traceback request_id=%s\n%s", request_id, traceback.format_exc())
        raise HTTPException(status_code=502, detail=_detail(502, "خطای داخلی سرور.", request_id), headers={"X-Request-ID": request_id})
    return ChatResponse(
        answer=result.answer,
        kind=result.kind,
        sources=result.sources,
        table=result.table,
        meta=result.meta,
        retrieved_count=result.retrieved_count,
        scores=result.scores or [],
        used_threshold=result.used_threshold,
        usage=result.usage,
        provider=result.provider,
        model=result.model,
        session_id=result.session_id,
        request_id=request_id,
        progress=result.progress,
        elapsed_ms=result.elapsed_ms,
    )


@router.post("/stream")
def chat_stream(
    payload: ChatRequest,
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
):
    from app.sql_agent.trace import event as trace_event, fingerprint
    question = _ingress_question(payload, principal, container)
    payload.question = question
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")

    # 2. File policy check
    if (payload.file_ids or payload.file_id) and not getattr(settings, "pilot_allow_files", False):
        raise HTTPException(status_code=403, detail="[403] استفاده از فایل در نسخه پایلوت غیرفعال است.")

    # 3. Session ownership check & server ID resolution
    session_id, request_id = _resolve_ids(
        payload, principal, container.chat_service.session_store, pre_sse=True
    )
    trace_event(request_id, 'request_received', endpoint='/api/chat/stream', mode=payload.provider_mode,
                input_hash=fingerprint(payload.question), received_hash=fingerprint(question))

    log_audit_event(
        request_id=request_id,
        principal=principal,
        route="/api/chat/stream",
        action="stream_ask",
        outcome="allow",
        reason_code="AUTHORIZED",
    )
    is_owner_stream = getattr(principal, 'auth_source', '') == 'local_owner_session'
    if is_owner_stream:
        from app.sql_agent.trace import register_owner_request, set_owner_interactive
        register_owner_request(request_id)
        set_owner_interactive(True)
    cancel_event = Event()
    _run_token = object()
    _, slot_lease, outcome = _register_run(request_id, cancel_event, _run_token, principal=principal)
    if outcome == "duplicate":
        logger.error("[STREAM] duplicate_request_id request_id=%s", request_id)
        raise HTTPException(
            status_code=409,
            detail="[409] درخواستی با این شناسه در حال اجراست.",
            headers={"X-Request-ID": request_id},
        )
    if outcome == "exhausted":
        logger.error("[STREAM] slot_exhausted request_id=%s", request_id)
        raise HTTPException(
            status_code=503,
            detail="[503] ظرفیت streaming تکمیل است. لطفاً دوباره تلاش کنید.",
            headers={"X-Request-ID": request_id},
        )

    # Register authenticated ownership before the bounded model-inventory
    # preflight: Stop may arrive while that check is still in progress.
    # No worker/data read starts until all existing policy checks pass.
    try:
        policy_mode,policy_model,general_model,owner_turn_plan=_model_policy_target(payload,principal,container)
        if policy_mode is not None:validate_provider_request(policy_mode, policy_model, settings)
    except (ProviderPolicyViolation, ModelServiceError) as exc:
        _settle_run(request_id, _run_token, slot_lease)
        raise HTTPException(status_code=getattr(exc, 'status_code', 400), detail=str(exc))
    except BaseException:
        _settle_run(request_id, _run_token, slot_lease)
        raise

    started = time.perf_counter()

    async def event_stream():
        # Async consumer: framework cancellation (disconnect) is delivered
        # here as GeneratorExit at an await point, which sets the run's
        # cancel event and runs the owner-checked cleanup below. No
        # is_disconnected polling: the framework listener owns disconnect
        # observation; this loop only observes the cancel event and queue.
        # Each blocking queue wait borrows one threadpool token transiently
        # (released between slices); no dedicated per-waiter thread exists.
        import anyio

        queue_maxsize, queue_slice = _stream_settings()
        stall_timeout = _stall_timeout()
        terminal_timeout = _terminal_timeout()
        events: Queue[dict | Exception | None] = Queue(maxsize=queue_maxsize)

        if not _claim_run(request_id, _run_token):
            # Reservation expired before first iteration (or entry gone):
            # start no worker, run no model code; the slot was already
            # released by the sweep path.
            logger.error("[STREAM] reservation_unclaimed request_id=%s", request_id)
            return

        def _put_event(event, timeout: float) -> bool:
            """Single bounded put; False when the channel stays full."""
            try:
                events.put(event, timeout=timeout)
                return True
            except Full:
                return False

        def produce():
            it = None
            try:
                if is_owner_stream:
                    from app.sql_agent.trace import register_owner_request, set_owner_interactive
                    register_owner_request(request_id)
                    set_owner_interactive(True)
                trace_event(request_id, 'dispatch_entered', transport='sse')
                active_conn = _connection_profile(payload,principal,settings,container,general_model)

                it = container.chat_service.stream_ask(
                    question,
                    file_ids=payload.file_ids,
                    all_files=payload.all_files,
                    max_tokens=payload.max_tokens,
                    session_id=session_id,
                    provider_mode=payload.provider_mode,
                    model_override=payload.model,
                    cancel_event=cancel_event,
                    request_id=request_id,
                    date_filter=payload.date_filter,
                    history=None,  # Client history is untrusted; SessionStore on server is authoritative
                    principal=principal,
                    time_filter=payload.time_filter,
                    connection_profile=active_conn,
                    owner_turn_plan=owner_turn_plan,
                    **({'candidate_id': payload.candidate_id} if payload.candidate_id else {}),
                )
                from app.text2sql.model_retry import retry_progress

                def progress(attempt):
                    if is_owner_stream:
                        _put_event({"type": "provider_retry", "attempt": attempt, "request_id": request_id}, queue_slice)

                with retry_progress(progress):
                    forward(it)
            except Exception as exc:  # noqa: BLE001
                _put_event(exc, queue_slice)
            finally:
                # Cooperative close of an already-exhausted iterator is a
                # no-op; never force-close from another thread.
                if it is not None:
                    try:
                        it.close()
                    except Exception:  # noqa: BLE001
                        pass
                # Terminal marker: one attempt with the transport timeout,
                # never an unbounded retry.
                _put_event(None, terminal_timeout)

        def forward(it):
            stalled_since = None
            for event in it:
                # No early break on cancel: stream_ask itself emits the
                # authoritative terminal done(cancelled) event, which the
                # consumer must still receive.
                while not _put_event(event, queue_slice):
                    # Momentary Full is not a disconnect: the SAME event
                    # is retried until the sustained-stall window ends.
                    # Only a consumer that stopped draining fails.
                    now = time.monotonic()
                    if stalled_since is None:
                        stalled_since = now
                    if now - stalled_since >= stall_timeout:
                        try:
                            it.close()
                        except Exception:  # noqa: BLE001 - cooperative close only
                            pass
                        logger.error("[STREAM] consumer_stalled request_id=%s", request_id)
                        cancel_event.set()
                        # One bounded attempt to report the stall; the
                        # channel is full by definition, so delivery is
                        # not guaranteed (terminal depends on writability).
                        _put_event({"type": "error",
                                    "message": "مصرف‌کننده پاسخ را دریافت نکرد.",
                                    "code": "consumer_stalled",
                                    "request_id": request_id},
                                   terminal_timeout)
                        return
                stalled_since = None

        logger.info("[STREAM] request_started request_id=%s", request_id)
        yield _sse({"type": "stream_started", "request_id": request_id,
                    "session_id": session_id})
        logger.info(
            "[STREAM] first_event_sent request_id=%s latency=%.3fs",
            request_id, time.perf_counter() - started,
        )
        try:
            Thread(target=produce, name=f"chat-stream-{request_id}", daemon=True).start()
        except Exception as exc:  # noqa: BLE001 - thread spawn failure
            # Producer never started: settle immediately so the reservation
            # does not pin the slot or the id; the consumer loop below is
            # never entered.
            logger.error("[STREAM] producer_start_failed request_id=%s type=%s",
                         request_id, type(exc).__name__)
            _settle_run(request_id, _run_token, slot_lease)
            yield _sse({"type": "error", "message": _detail(503, "خطای داخلی سرور.", request_id),
                        "code": "stream_failed", "request_id": request_id})
            return
        last_heartbeat = time.perf_counter()
        try:
            while True:
                try:
                    # One transient limiter token per blocking wait, released
                    # between slices; no dedicated per-waiter thread exists.
                    event = await anyio.to_thread.run_sync(events.get, True, queue_slice)
                except Empty:
                    if cancel_event.is_set():
                        break
                    if time.perf_counter() - last_heartbeat >= _STREAM_HEARTBEAT_SECONDS:
                        logger.info("[STREAM] heartbeat_sent request_id=%s", request_id)
                        yield _sse({"type": "heartbeat", "model": getattr(payload, 'model', None), "elapsed_seconds": round(time.perf_counter() - started, 1)})
                        yield ": keepalive\n\n"
                        last_heartbeat = time.perf_counter()
                    continue
                if event is None:
                    break
                if isinstance(event, Exception):
                    raise event
                if event.get("type") == "chunk":
                    event["type"] = "token"
                    event["request_id"] = request_id
                if event.get("type") == "done":
                    status = event.get('status')
                    trace_event(request_id, 'request_cancelled' if event.get('cancelled') else
                        ('request_failed' if status not in (None,'done','clarify') else 'request_completed'), status=status)
                    logger.info(
                        "[STREAM] stream_completed request_id=%s duration=%.3fs",
                        request_id, time.perf_counter() - started,
                    )
                    event["request_id"] = request_id
                elif event.get("type") == "error":
                    trace_event(request_id, 'request_failed')
                    event["request_id"] = request_id
                yield _sse(event)
        except GeneratorExit:
            # Framework cancellation (e.g. client disconnect): propagate to
            # the producer as cancellation and run owner-checked cleanup.
            # The disconnect is observed HERE (framework-owned); the pump
            # observes it via the shared cancel event between stages/lines.
            logger.info("[STREAM] cancel_requested request_id=%s source=client_aborted outcome=signalled", request_id)
            cancel_event.set()
            raise
        except ModelServiceError as exc:
            logger.warning("[STREAM] model_service_failed request_id=%s code=%s", request_id, exc.code)
            yield _sse({"type": "error", "message": _detail(exc.status_code, str(exc), request_id),
                        "code": exc.code, "status": exc.status_code, "request_id": request_id})
        except ValueError as exc:
            logger.error("[STREAM] stream_error request_id=%s component=FASTAPI type=%s",
                         request_id, type(exc).__name__)
            yield _sse({"type": "error", "message": _detail(400, str(exc), request_id),
                        "code": "stream_failed", "request_id": request_id})
        except Exception as exc:  # noqa: BLE001
            # Never emit raw internals to the stream or ordinary logs; the
            # root cause stays available at debug level for operators.
            logger.error("[STREAM] stream_error_original request_id=%s type=%s",
                         request_id, type(exc).__name__)
            logger.debug("[STREAM] stream_traceback request_id=%s\n%s",
                         request_id, traceback.format_exc())
            component = _stream_error_component(exc)
            logger.error("[STREAM] stream_error_mapped request_id=%s component=%s",
                         request_id, component)
            yield _sse({"type": "error", "message": _detail(502, "خطای داخلی سرور.", request_id),
                        "code": "stream_failed", "request_id": request_id, "component": component})
        finally:
            if is_owner_stream:
                from app.sql_agent.trace import unregister_owner_request
                unregister_owner_request(request_id)
            # Cleanup settles only this run's own entry (owner-token check);
            # the slot lease is released exactly once here unless a sweep
            # already settled it (silent in that case, never a warning).
            _settle_run(request_id, _run_token, slot_lease)

    # SSE needs explicit headers so reverse proxies (IIS/ARR, Nginx, Varnish)
    # do not buffer the whole response before forward it to the browser.
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Nginx; ignored elsewhere
        },
    )


@router.post("/stream/{request_id}/cancel")
def cancel_chat_stream(
    request_id: str,
    principal: Principal = Depends(get_authorized_principal),
):
    """Signal a live stream to stop (shared cancellation event).

    Cancelling only signals the run's own cancel event; it is not proof
    that generation already stopped -- the pump's worker_exited /
    lease_released logs are the proof. After cancellation no new
    SQL/RAG/fallback or provider request starts for that run.
    """
    principal_key = ((principal.organization_id, principal.user_id)
                     if isinstance(principal, Principal) else None)
    # Ownership check and signalling share the lifecycle lock so settlement or
    # ID reuse cannot race between authorization and mutation of the Event.
    with _STREAM_LOCK:
        entry = _ACTIVE_STREAMS.get(request_id)
        event = (entry.get("event") if isinstance(entry, dict)
                 and principal_key is not None and entry.get("principal_key") == principal_key else None)
        if event is not None:
            already = event.is_set()
            event.set()
    if event is None:
        logger.info("[STREAM] cancel_requested request_id=%s outcome=no_such_run", request_id)
        return {"cancelled": False, "request_id": request_id}
    logger.info("[STREAM] cancel_requested request_id=%s outcome=signalled already_set=%s",
                request_id, str(bool(already)).lower())
    return {"cancelled": True, "request_id": request_id}


@router.get("/models")
def list_models(
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
):
    # Uses the model registry which has NO dependency on Chroma/RAG, so model
    # listing keeps working even when those services are broken.
    if getattr(container,'owner_profiles',None) is not None:
        from app.sql_agent.owner_models import public_models
        return {'models':public_models(container.owner_profiles)}
    from app.services.cloud_connection import connection_models
    return {"models": connection_models(container.model_registry.list(),settings,principal)}
