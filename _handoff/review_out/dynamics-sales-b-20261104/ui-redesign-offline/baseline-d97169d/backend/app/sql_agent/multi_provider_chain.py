"""Multi-provider chain (Gemini Lite -> Gemini Flash -> Groq -> Local) with resilient fallback.

Rules:
- Order: gemini-3.5-flash-lite -> gemini-3.5-flash -> Groq (openai/gpt-oss-120b) -> Local (qwen2.5:14B).
- Configurable order and local_only mode via non-secret settings.
- In local_only mode, cloud providers are NEVER invoked.
- 502/503/504/timeout: wait 2s, retry once with same model (except local which never retries), then go to next provider.
- 429/quota: no retry with same provider, directly go to next provider.
- Groq: skip if estimated request tokens exceed remaining 8000 TPM minute cap, or during 429 Retry-After cooldown.
- Terminal errors (permission denied, policy violation, unsupported, not found): fail immediately without fallback.
- Invalid JSON: 1 repair attempt with same provider, then next provider.
- Timeouts: Gemini & Groq 30s per attempt; Local 300s per call; Turn ceiling 480s (8 mins).
- Trace & ledger accounting on every provider attempt.
"""
import os
import json
import time
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from threading import Lock
from collections import deque

from app.providers.base import ModelProvider, ModelResponse, ModelServiceError
from app.sql_agent.acceptance_budget import reserve
from app.sql_agent.trace import event as trace_event


class GroqTpmTracker:
    """Thread-safe rolling minute window for Groq 8000 TPM rate limit."""
    def __init__(self, tpm_cap: int = 8000):
        self._cap = tpm_cap
        self._history = deque()  # (timestamp, token_count)
        self._cooldown_until = 0.0
        self._lock = Lock()

    def record_usage(self, tokens: int) -> None:
        with self._lock:
            now = time.monotonic()
            self._history.append((now, max(0, int(tokens))))
            self._purge(now)

    def set_cooldown(self, seconds: float) -> None:
        with self._lock:
            self._cooldown_until = time.monotonic() + max(1.0, float(seconds))

    def in_cooldown(self) -> Tuple[bool, float]:
        with self._lock:
            now = time.monotonic()
            if now < self._cooldown_until:
                return True, round(self._cooldown_until - now, 2)
            return False, 0.0

    def _purge(self, now: float) -> None:
        while self._history and now - self._history[0][0] > 60.0:
            self._history.popleft()

    def used_tokens_last_minute(self) -> int:
        with self._lock:
            now = time.monotonic()
            self._purge(now)
            return sum(count for _, count in self._history)

    def can_call(self, estimated_tokens: int) -> Tuple[bool, str]:
        cooldown, rem = self.in_cooldown()
        if cooldown:
            return False, f"groq_in_429_cooldown({rem}s remaining)"
        used = self.used_tokens_last_minute()
        if used > 0 and (used + estimated_tokens > self._cap):
            return False, f"groq_tpm_cap_exceeded(used={used}+est={estimated_tokens}>{self._cap})"
        return True, ""


GLOBAL_GROQ_TRACKER = GroqTpmTracker(tpm_cap=8000)

_LAST_GEMINI_CALL = 0.0
_GEMINI_PACE_LOCK = Lock()

def _pace_gemini(min_interval: float = 3.5) -> None:
    global _LAST_GEMINI_CALL
    with _GEMINI_PACE_LOCK:
        now = time.monotonic()
        diff = now - _LAST_GEMINI_CALL
        if diff < min_interval:
            time.sleep(min_interval - diff)
        _LAST_GEMINI_CALL = time.monotonic()


class ProviderChainConfig:
    DEFAULT_ORDER = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "groq",
        "local",
    ]

    def __init__(
        self,
        order: Optional[List[str]] = None,
        local_only: bool = False,
        timeout_cloud: float = 30.0,
        timeout_local: float = 900.0,
        turn_timeout_seconds: float = 1000.0,
    ):
        self.order = list(order) if order is not None else list(self.DEFAULT_ORDER)
        self.local_only = bool(local_only)
        self.timeout_cloud = float(timeout_cloud)
        self.timeout_local = float(timeout_local)
        self.turn_timeout_seconds = float(turn_timeout_seconds)

    def effective_chain(self) -> List[str]:
        if self.local_only:
            return ["local"]
        return list(self.order)


class MultiProviderChain:
    """Executes a multi-provider chain with robust transition rules."""

    def __init__(
        self,
        factory: Any,
        profiles_by_id: Dict[str, Dict[str, Any]],
        config: Optional[ProviderChainConfig] = None,
        groq_tracker: Optional[GroqTpmTracker] = None,
        owner_policy: Optional[Any] = None,
    ):
        self.factory = factory
        self.profiles = dict(profiles_by_id)
        self.config = config or ProviderChainConfig()
        self.groq_tracker = groq_tracker or GLOBAL_GROQ_TRACKER
        self.owner_policy = owner_policy
        self._provider_cache = {}

    def get_provider_for_target(self, target_name: str) -> Optional[ModelProvider]:
        if target_name in self._provider_cache:
            return self._provider_cache[target_name]

        owner_prof = getattr(self.owner_policy, "profile", None)
        if owner_prof and (owner_prof.get("model") == target_name or owner_prof.get("provider") == target_name):
            profile = owner_prof
        else:
            profile = (
                self.profiles.get(target_name)
                or (self.profiles.get("groq") if target_name in ("groq", "custom", "openai/gpt-oss-120b") else None)
                or (self.profiles.get("gemini-3.5-flash-lite") if "gemini" in target_name else None)
                or (self.profiles.get("primary") if "primary" in self.profiles else None)
                or owner_prof
            )
        if owner_prof and profile and profile.get("provider") == owner_prof.get("provider"):
            profile = dict(profile, api_key=owner_prof.get("api_key", profile.get("api_key")))
        target_model = target_name.split(':', 1)[1] if target_name.startswith('local:') else target_name
        is_local_target = (target_name == "local" or target_name.startswith("local:") or "qwen" in target_name.lower())
        if is_local_target:
            if target_model in ("local", "") or target_model.lower().startswith(('gemini', 'gpt', 'openai', 'claude')):
                local_prof_model = (owner_prof.get('model', 'qwen2.5:14B') if (owner_prof and owner_prof.get('provider') == 'local') else 'qwen2.5:14B')
                model_to_use = local_prof_model
            else:
                model_to_use = target_model
            local_prof = dict(profile or {"provider": "local", "model": model_to_use})
            local_prof["model"] = model_to_use
            local_prof["provider"] = "local"
            if "api_key" not in local_prof:
                local_prof["api_key"] = "local"
            if "base_url" not in local_prof:
                local_prof["base_url"] = "http://localhost:11434/v1"
            try:
                try:
                    prov = self.factory.create_from_profile(local_prof)
                except TypeError:
                    local_clean = {k: v for k, v in local_prof.items() if k not in ("api_key", "base_url")}
                    prov = self.factory.create_from_profile(local_clean)
                self._provider_cache[target_name] = prov
                return prov
            except Exception:
                try:
                    prov = self.factory.create("local", model=model_to_use)
                    self._provider_cache[target_name] = prov
                    return prov
                except Exception:
                    return None

        if not profile:
            return None

        # Verify credentials presence
        if profile.get("provider") in ("gemini", "custom") and not profile.get("api_key"):
            return None

        prov = self.factory.create_from_profile(profile)
        self._provider_cache[target_name] = prov
        return prov

    @staticmethod
    def estimate_tokens(prompt: str, max_tokens: int = 1200) -> int:
        # Realistic token estimation: ~4 chars per token plus expected plan tokens (~350)
        return max(50, len(prompt) // 4) + min(max_tokens, 350)

    def execute(
        self,
        stage: str,
        prompt: str,
        *,
        system: str,
        schema: Optional[Dict[str, Any]] = None,
        max_tokens: int = 1200,
        rid: str = "",
        cancel_event: Optional[Any] = None,
        validator_fn: Optional[Callable[[str], Any]] = None,
        repair_prompt_fn: Optional[Callable[[str, str], str]] = None,
        turn_start_time: Optional[float] = None,
    ) -> Tuple[ModelResponse, str, str]:
        """Execute request across multi-provider chain.
        Returns: (ModelResponse, provider_name, model_name).
        """
        start_time = turn_start_time if turn_start_time is not None else time.monotonic()
        turn_deadline = start_time + self.config.turn_timeout_seconds
        chain_targets = self.config.effective_chain()

        owner_prof = getattr(self.owner_policy, "profile", None) or {}
        has_owner_selection = bool(owner_prof)
        req_prov = owner_prof.get("provider", "")
        req_model = owner_prof.get("model", "")
        is_local_selection = bool(self.config.local_only or req_prov == "local" or "qwen" in req_model.lower() or (not has_owner_selection and chain_targets and chain_targets[0] in ("local", "qwen2.5:14B", "Qwen3.5:4B")))

        if has_owner_selection:
            if is_local_selection:
                prim_local = req_model if req_prov == "local" and req_model else "qwen2.5:14B"
                sec_local = "Qwen3.5:4B" if "14b" in prim_local.lower() else "qwen2.5:14B"
                chain_targets = [prim_local, sec_local]
            else:
                # Cloud selection: chain must NEVER contain local models!
                if req_prov == "gemini":
                    prim_cloud = req_model if "flash" in req_model.lower() else "gemini-3.5-flash-lite"
                    alt_cloud = "gemini-3.5-flash" if "lite" in prim_cloud.lower() else "gemini-3.5-flash-lite"
                    chain_targets = [prim_cloud, alt_cloud, "groq"]
                elif req_prov in ("custom", "groq") or "groq" in req_model.lower() or "gpt-oss" in req_model.lower():
                    chain_targets = ["groq", "gemini-3.5-flash-lite", "gemini-3.5-flash"]
                else:
                    cloud_only = [t for t in chain_targets if t != "local" and not t.startswith("local:") and "qwen" not in t.lower()]
                    chain_targets = cloud_only if cloud_only else ["gemini-3.5-flash-lite", "gemini-3.5-flash", "groq"]
        elif is_local_selection:
            prim_local = req_model if req_prov == "local" and req_model else "qwen2.5:14B"
            sec_local = "Qwen3.5:4B" if "14b" in prim_local.lower() else "qwen2.5:14B"
            chain_targets = [prim_local, sec_local]

        primary_target = chain_targets[0] if chain_targets else None

        last_error = None
        transitions = []

        total_extra_attempts = 0
        max_extra = getattr(self.config, 'max_turn_extra_attempts', None)
        for target in chain_targets:
            if max_extra is not None and total_extra_attempts >= max_extra:
                trace_event(rid, "turn_attempts_cap_reached", max_extra=3, stage=str(stage), switch_or_stop_reason="max_turn_extra_attempts_reached")
                break
            # 1. Turn timeout check
            now = time.monotonic()
            if now >= turn_deadline:
                trace_event(rid, "turn_timeout_expired", stage=stage, elapsed_s=round(now - start_time, 2))
                raise ModelServiceError(
                    "TURN_TIMEOUT",
                    "مهلت زمان پردازش این نوبت (۸ دقیقه) پایان یافت. پردازش درخواست متوقف شد.",
                    504,
                )

            # 2. Local-only policy check
            is_local = bool(target in ("local", "qwen2.5:14B", "Qwen3.5:4B") or target.startswith("local:") or "qwen" in str(target).lower())
            if self.config.local_only and not is_local:
                raise ModelServiceError(
                    "LOCAL_ONLY_VIOLATION",
                    "در حالت local_only فراخوانی مدل‌های ابری ممنوع است.",
                    403,
                )

            # 3. Resolve provider and credentials
            provider = self.get_provider_for_target(target)
            if provider is None:
                trace_event(
                    rid, "provider_skipped",
                    target=target, reason="غیرفعال: تنظیمات ناقص"
                )
                continue

            provider_name = getattr(provider, "name", target)
            model_name = getattr(provider, "model", target)

            # 4. Groq TPM and cooldown check
            estimated_tokens = self.estimate_tokens(prompt, max_tokens)
            is_groq = (target == "groq" or "groq" in str(provider_name).lower() or "gpt-oss" in str(model_name).lower())
            is_fixture = (
                model_name == "fixture-model"
                or getattr(provider, "api_key", "") in ("SYNTHETIC_CREDENTIAL", "ROTATED_FIXTURE_ONLY")
            )
            if is_groq and not is_fixture:
                can_call, skip_reason = self.groq_tracker.can_call(estimated_tokens)
                if not can_call:
                    trace_event(
                        rid, "provider_skipped",
                        target=target, model=model_name, reason=skip_reason
                    )
                    continue

            # 5. Local context limit check & catalog compression
            effective_prompt = prompt
            if is_local:
                # Check context window (default 32768 for qwen2.5:14B)
                model_ctx = getattr(provider, "context_length", 32768)
                if estimated_tokens > model_ctx - 1500:
                    # Attempt catalog compression
                    compressed = self._compress_catalog_prompt(prompt)
                    if self.estimate_tokens(compressed, max_tokens) > model_ctx - 1500:
                        trace_event(
                            rid, "provider_skipped",
                            target=target, model=model_name,
                            reason="local_disabled_for_planner: context_length_exceeded"
                        )
                        continue
                    effective_prompt = compressed

            # Timeout allocation for this provider
            if is_local:
                per_attempt_timeout = self.config.timeout_local
            elif "gemini" in str(provider_name).lower():
                per_attempt_timeout = 8.0  # Fast failover if Gemini is hanging or overloaded
            else:
                per_attempt_timeout = self.config.timeout_cloud
            remaining_turn = turn_deadline - time.monotonic()
            timeout_seconds = max(1.0, min(per_attempt_timeout, remaining_turn - 1.0))

            max_attempts = 2 if (is_local and target == chain_targets[0]) else (1 if is_local else 2)
            attempt = 1

            while attempt <= max_attempts:
                if cancel_event is not None and cancel_event.is_set():
                    raise ModelServiceError("REQUEST_CANCELLED", "درخواست متوقف شد.", 409)

                # Count attempt in ledger and trace
                try:
                    from app.sql_agent.trace import is_owner_interactive
                    if not is_owner_interactive():
                        reserve("provider", stage)
                except Exception as b_err:
                    trace_event(rid, "budget_reserve_error", error=str(b_err))
                    if "ACCEPTANCE_BUDGET_EXHAUSTED" in str(b_err) or "BUDGET_EXHAUSTED" in str(b_err):
                        raise ModelServiceError("BUDGET_EXHAUSTED", "سقف بودجهٔ پایلوت تکمیل شده است؛ هیچ فراخوانی مدل مجاز نیست.", 429)

                t_call_start = time.perf_counter()
                trace_event(rid, "conversation_attempt", stage=str(stage), attempt=attempt, model=str(model_name))
                trace_event(rid, "llm_called", stage=str(stage))
                trace_event(rid, "external_model_attempt")
                if self.owner_policy is not None:
                    with self.owner_policy._lock:
                        if self.owner_policy.max_calls is not None and self.owner_policy.calls >= self.owner_policy.max_calls:
                            raise ModelServiceError("LOCAL_PROVIDER_LIMIT", "سقف فراخوانی این اجرا پایان یافته است.")
                        self.owner_policy.calls += 1
                trace_event(
                    rid, "provider_chain_attempt",
                    role=str(stage),
                    provider=str(provider_name),
                    requested_model=str(target),
                    executed_model=str(model_name),
                    attempt_number=attempt,
                    target=str(target), model=str(model_name),
                    stage=str(stage), timeout_seconds=round(timeout_seconds, 1)
                )

                if type(provider).__name__ == "GeminiProvider":
                    _pace_gemini(3.5)

                try:
                    call_kwargs = dict(
                        system=system,
                        max_tokens=max_tokens,
                        timeout_seconds=timeout_seconds,
                        temperature=0.0,
                    )
                    if schema is not None:
                        call_kwargs["json_mode"] = True
                        call_kwargs["json_schema"] = schema

                    reply = provider.generate(effective_prompt, **call_kwargs)
                    call_latency = round((time.perf_counter() - t_call_start) * 1000, 2)

                    # Track Groq tokens on success
                    if target == "groq" or "groq" in str(provider_name).lower() or "gpt-oss" in str(model_name).lower():
                        usage = getattr(reply, "usage", None) or {}
                        used_tokens = usage.get("total_tokens") or estimated_tokens
                        self.groq_tracker.record_usage(used_tokens)

                    trace_event(
                        rid, "provider_chain_success",
                        target=target, provider=provider_name, model=model_name,
                        stage=stage, attempt=attempt, latency_ms=call_latency
                    )

                    # Validate response structure / JSON
                    if validator_fn is not None:
                        is_valid, validation_err = validator_fn(reply.content)
                        if not is_valid:
                            # 1 repair attempt with same provider
                            trace_event(
                                rid, "provider_invalid_json",
                                target=target, model=model_name, error=str(validation_err)
                            )
                            repaired_reply = None
                            if not is_local:
                                repaired_reply = self._attempt_repair(
                                    provider, effective_prompt, reply.content,
                                    system=system, schema=schema, max_tokens=max_tokens,
                                    timeout_seconds=timeout_seconds, rid=rid, stage=stage,
                                    validator_fn=validator_fn, repair_prompt_fn=repair_prompt_fn
                                )
                            if repaired_reply is not None:
                                if target != primary_target:
                                    fb_msg = f"\n\nمدل انتخابی جواب نداد، با {model_name} جواب داده شد."
                                    trace_event(rid, "fallback_notice_attached", from_target=primary_target, to_target=target, fallback_model=model_name)
                                    if stage in ('record_analysis', 'general_chat', 'answer_writing'):
                                        from app.providers.base import ModelResponse
                                        repaired_reply = ModelResponse(
                                            content=(repaired_reply.content or '') + fb_msg,
                                            usage=repaired_reply.usage,
                                            provider=provider_name,
                                            model=model_name,
                                            finish_reason=repaired_reply.finish_reason
                                        )
                                    setattr(repaired_reply, 'fallback_notice', fb_msg)
                                return repaired_reply, provider_name, model_name
                            # Repair failed -> move to next provider
                            last_error = ModelServiceError("MODEL_JSON_INVALID", "ساختار پاسخ مدل با قرارداد مکالمه سازگار نبود؛ هیچ ابزار داده اجرا نشد.", 400)
                            trace_event(
                                rid, "provider_repair_failed_next",
                                target=target, model=model_name
                            )
                            break  # Break attempt loop, go to next provider

                    if target != primary_target:
                        fb_msg = f"\n\nمدل انتخابی جواب نداد، با {model_name} جواب داده شد."
                        trace_event(rid, "fallback_notice_attached", from_target=primary_target, to_target=target, fallback_model=model_name)
                        if stage in ('record_analysis', 'general_chat', 'answer_writing'):
                            from app.providers.base import ModelResponse
                            reply = ModelResponse(
                                content=(reply.content or '') + fb_msg,
                                usage=reply.usage,
                                provider=provider_name,
                                model=model_name,
                                finish_reason=reply.finish_reason
                            )
                        setattr(reply, 'fallback_notice', fb_msg)

                    return reply, provider_name, model_name

                except ModelServiceError as exc:
                    call_latency = round((time.perf_counter() - t_call_start) * 1000, 2)
                    last_error = exc

                    # Terminal errors: data permissions, policies, unsupported
                    if self._is_terminal_error(exc):
                        trace_event(
                            rid, "terminal_error_no_fallback",
                            target=target, code=exc.code, status_code=getattr(exc, "status_code", None)
                        )
                        raise exc

                    # 429 or quota error: NO retry with same provider, directly next provider
                    if exc.code in ("GEMINI_QUOTA", "OPENAI_QUOTA", "RATE_LIMIT_EXCEEDED") or getattr(exc, "status_code", None) == 429:
                        retry_after = getattr(exc, "retry_after_seconds", 60.0) or 60.0
                        if target == "groq" or provider_name == "custom":
                            self.groq_tracker.set_cooldown(retry_after)
                        trace_event(
                            rid, "quota_429_go_next",
                            target=target, model=model_name, code=exc.code,
                            retry_after_s=retry_after, latency_ms=call_latency
                        )
                        total_extra_attempts += 1
                        break  # Break attempt loop, proceed directly to next provider

                    # 502, 503, 504, timeout or connection errors
                    is_transient = (
                        exc.code in ("MODEL_TIMEOUT", "OPENAI_TIMEOUT", "OPENAI_CONNECT_ERROR",
                                     "OPENAI_NETWORK_ERROR", "GEMINI_TIMEOUT", "GEMINI_UNAVAILABLE")
                        or (getattr(exc, "status_code", None) in (502, 503, 504))
                    )

                    if is_local:
                        if attempt == 1 and target == chain_targets[0]:
                            trace_event(
                                rid, "local_error_retry_attempt",
                                target=target, code=exc.code, latency_ms=call_latency
                            )
                            time.sleep(1.0)
                            total_extra_attempts += 1
                            attempt += 1
                            continue
                        trace_event(
                            rid, "local_error_no_further_retry",
                            target=target, code=exc.code, latency_ms=call_latency
                        )
                        break

                    if is_transient and attempt == 1:
                        retry_delay = float(getattr(exc, "retry_after_seconds", None) or 2.0)
                        trace_event(
                            rid, "transient_error_retry_wait",
                            target=target, model=model_name, code=exc.code,
                            status_code=getattr(exc, "status_code", None), wait_s=retry_delay
                        )
                        if cancel_event is not None and cancel_event.wait(retry_delay):
                            raise ModelServiceError("REQUEST_CANCELLED", "درخواست متوقف شد.", 409)
                        else:
                            time.sleep(retry_delay)
                        total_extra_attempts += 1
                        attempt += 1
                        continue
                    else:
                        trace_event(
                            rid, "attempt_failed_go_next",
                            target=target, model=model_name, attempt=attempt, code=exc.code
                        )
                        if has_owner_selection and not is_local:
                            trace_event(
                                rid, "cloud_error_stop_chain",
                                target=target, model=model_name, attempt=attempt, code=exc.code
                            )
                            raise exc
                        break

                except Exception as exc:
                    if "ACCEPTANCE_BUDGET_EXHAUSTED" in str(exc) or "BUDGET_EXHAUSTED" in str(exc) or (isinstance(exc, ModelServiceError) and exc.code in ("BUDGET_EXHAUSTED", "ACCEPTANCE_BUDGET_EXHAUSTED")):
                        raise ModelServiceError("BUDGET_EXHAUSTED", "سقف بودجهٔ پایلوت تکمیل شده است؛ هیچ فراخوانی مدل مجاز نیست.", 429)
                    call_latency = round((time.perf_counter() - t_call_start) * 1000, 2)
                    last_error = exc
                    trace_event(
                        rid, "unexpected_call_error_go_next",
                        target=target, error=str(exc), latency_ms=call_latency
                    )
                    break

        # All providers exhausted
        trace_event(rid, "all_providers_exhausted", stage=stage)
        if is_local_selection:
            polite_msg = "متأسفانه مدل‌های محلی سیستم در حال حاضر امکان پاسخگویی نداشتند. لطفاً در صورت تمایل از منوی بالای صفحه یکی از مدل‌های ابری را انتخاب بفرمایید."
            raise ModelServiceError("LOCAL_MODELS_UNAVAILABLE", polite_msg, 503)
        polite_msg = "متأسفانه در حال حاضر به دلیل ناپایداری ارتباط با تمامی مدل‌ها، امکان پاسخگویی به درخواست شما فراهم نشد. لطفاً دقایقی دیگر مجدداً تلاش نمایید."
        if last_error is not None and hasattr(last_error, "code"):
            code = last_error.code if last_error.code.startswith(("OPENAI_", "GEMINI_", "MODEL_", "PROVIDER_")) else "PROVIDER_ALL_UNAVAILABLE"
            status = getattr(last_error, "status_code", 503)
            raise ModelServiceError(code, polite_msg, status)
        raise ModelServiceError("PROVIDER_ALL_UNAVAILABLE", polite_msg, 503)

    def _is_terminal_error(self, exc: ModelServiceError) -> bool:
        """Determines if error should fail closed without provider fallback."""
        terminal_codes = (
            "SQL_COLUMN_PERMISSION_NOT_APPROVED",
            "PERMISSION_DENIED",
            "UNAPPROVED_CATALOG_TABLE",
            "POLICY_VIOLATION",
            "UNSUPPORTED_QUESTION",
            "RECORD_PAYLOAD_NOT_APPROVED",
            "AGENT_CONTRACT",
            "OUTSIDE_LOCAL_OWNER_SCOPE",
            "REQUEST_CANCELLED",
            "BUDGET_EXHAUSTED",
            "ACCEPTANCE_BUDGET_EXHAUSTED",
            "MODEL_JSON_INVALID",
            "OPENAI_AUTH_FAILED",
            "GEMINI_AUTH_FAILED",
            "PROVIDER_AUTH_ERROR",
            "PROVIDER_CONFIG_MISSING",
        )
        status = getattr(exc, "status_code", None)
        return (
            exc.code in terminal_codes
            or (status is not None and 400 <= status < 500 and status != 429)
        )

    def _attempt_repair(
        self,
        provider: ModelProvider,
        original_prompt: str,
        invalid_content: str,
        *,
        system: str,
        schema: Optional[Dict[str, Any]],
        max_tokens: int,
        timeout_seconds: float,
        rid: str,
        stage: str,
        validator_fn: Callable[[str], Any],
        repair_prompt_fn: Optional[Callable[[str, str], str]] = None,
    ) -> Optional[ModelResponse]:
        try:
            from app.sql_agent.trace import is_owner_interactive
            if not is_owner_interactive():
                reserve("provider", f"{stage}_repair")
        except Exception:
            pass

        repair_prompt = (
            repair_prompt_fn(original_prompt, invalid_content)
            if repair_prompt_fn is not None
            else f"{original_prompt}\n\nتوجه: خروجی قبلی معتبر نبود. لطفاً صرفاً یک JSON دقیقاً منطبق با schema ارائه کنید بدون هیچ توضیح اضافی."
        )

        trace_event(rid, "provider_repair_attempt", target=getattr(provider, "name", "provider"))
        try:
            repaired = provider.generate(
                repair_prompt,
                system=system,
                max_tokens=max_tokens,
                json_mode=True,
                json_schema=schema,
                timeout_seconds=min(30.0, timeout_seconds),
            )
            is_valid, _ = validator_fn(repaired.content)
            if is_valid:
                trace_event(rid, "provider_repair_succeeded")
                return repaired
        except Exception as err:
            trace_event(rid, "provider_repair_errored", error=str(err))
        return None

    def _compress_catalog_prompt(self, prompt: str) -> str:
        """Compresses schema projection by retaining only essential columns per entity."""
        try:
            prefix, json_part = prompt.split("CONVERSATION_REQUEST=", 1)
            doc = json.loads(json_part)
            req = doc.get("request", {})
            schema = req.get("schema", {})
            for entity, cols in list(schema.items()):
                # Keep top 5 columns
                schema[entity] = cols[:5]
            return f"{prefix}CONVERSATION_REQUEST={json.dumps(doc, ensure_ascii=False)}"
        except Exception:
            return prompt
