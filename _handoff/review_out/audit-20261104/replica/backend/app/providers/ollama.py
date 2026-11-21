"""Ollama-based local model provider.

Tailored for on-premise CPU inference (e.g. Qwen2.5:14b). Local behaviour is
kept distinct from cloud:
  - num_thread lets Ollama use the machine's full CPU.
  - timeout = 0 disables httpx timeout so long CPU answers never ReadTime out.
  - num_predict follows the caller's effective budget verbatim (no silent
    floor); user "complete/detailed" requests carry their own larger budget.
Non-streaming requests return the full content in one response.
"""

import json
import logging
import time
from threading import Event
from typing import Any, Iterator

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse, StreamChunk, ModelServiceError

logger = logging.getLogger(__name__)


class LineTooLongError(ValueError):
    """One provider line exceeded the byte cap (stable internal signal)."""


def iter_capped_lines(raw_lines, line_cap_bytes: int):
    """Yield transport lines with a hard per-line byte cap, applied BEFORE
    unbounded accumulation.

    ``raw_lines`` is an iterable of RAW text fragments as produced
    incrementally while reading the transport (e.g. httpx
    ``iter_text()``), WITH newline characters intact. Pre-split iterables
    whose lines lack terminators (e.g. httpx ``iter_lines()`` on 0.28.1)
    must NOT be passed: without ``\\n`` no line ever completes mid-stream
    and everything is held until end-of-stream. Bytes are counted as UTF-8
    of the decoded text held so far; a line (newline-terminated or
    trailing) exceeding the cap raises :class:`LineTooLongError` instead
    of being truncated or delivered partially. Split multibyte sequences
    are safe: callers only ever see complete lines joined on success.
    """
    pending: list[str] = []
    pending_bytes = 0
    for fragment in raw_lines:
        text = fragment if isinstance(fragment, str) else str(fragment)
        pending.append(text)
        pending_bytes += len(text.encode("utf-8"))
        if pending_bytes > line_cap_bytes:
            raise LineTooLongError(
                f"provider line exceeded {line_cap_bytes} bytes")
        while True:
            joined = "".join(pending)
            newline_at = joined.find("\n")
            if newline_at < 0:
                break
            line = joined[:newline_at + 1]
            rest = joined[newline_at + 1:]
            pending = [rest] if rest else []
            pending_bytes = len(rest.encode("utf-8")) if rest else 0
            yield line
    if pending:
        yield "".join(pending)


class OllamaProvider(ModelProvider):
    name = "local"

    def __init__(self, settings=None, model: str | None = None) -> None:
        self._settings = settings or get_settings()
        self._model = model or self._settings.ollama_model
        if getattr(self._settings, "pilot_mode", False):
            base = (self._settings.ollama_base_url or "").strip().rstrip("/")
            allowed = getattr(self._settings, "pilot_allowed_ollama_url_set", set())
            if allowed and base not in allowed:
                raise ValueError(f"Ollama base_url '{base}' is not in approved pilot allowlist: {sorted(allowed)}")

    @property
    def model(self) -> str:
        return self._model

    def _endpoint(self) -> str:
        return f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"

    def _dev_unlimited_wait(self) -> bool:
        """Explicit dev-only unlimited wait, local Ollama only.

        True only when ``ollama_dev_unlimited_wait`` is enabled (default
        False). Callers additionally require the selected provider to be
        local; this helper alone never widens scope to cloud providers.
        """
        return bool(getattr(self._settings, "ollama_dev_unlimited_wait", False)) is True

    def _timeout(self) -> float | httpx.Timeout | None:
        # Default behaviour unchanged: 0 => wait indefinitely.
        if self._dev_unlimited_wait():
            # Dev-only: read unlimited, connect still fails fast.
            connect = self._settings.ollama_connect_timeout
            return httpx.Timeout(connect=connect, write=connect, pool=connect, read=None)
        return None if self._settings.ollama_timeout == 0 else self._settings.ollama_timeout

    def _stream_timeout(self) -> httpx.Timeout:
        """Per-phase timeouts tuned for long on-prem streaming.

        - connect: short, so a down Ollama fails fast instead of hanging.
        - read: large/configurable (0 => never cut) so slow chunks between
          tokens are never interpreted as a timeout.
        - dev-only (``ollama_dev_unlimited_wait``): read is forced to None
          while connect is preserved.
        """
        connect = self._settings.ollama_connect_timeout
        if self._dev_unlimited_wait():
            return httpx.Timeout(connect=connect, write=connect, pool=connect, read=None)
        read = None if self._settings.ollama_read_timeout == 0 else self._settings.ollama_read_timeout
        return httpx.Timeout(connect=connect, write=connect, pool=connect, read=read)

    def _options(self, max_tokens: int | None) -> dict[str, Any]:
        options: dict[str, Any] = {}
        # num_predict follows the effective requested budget verbatim: the
        # previous max() floor against ollama_max_tokens silently overrode
        # small budgets (e.g. 300 -> 8192). num_ctx is untouched (no num_ctx
        # is set anywhere in this codebase).
        if max_tokens is not None and max_tokens > 0:
            options["num_predict"] = int(max_tokens)
        if self._settings.ollama_num_threads and self._settings.ollama_num_threads > 0:
            options["num_thread"] = self._settings.ollama_num_threads
        return options

    def _request(self, messages: list[dict[str, str]], max_tokens: int | None = None, json_mode: bool = False,
                 *, json_schema=None, timeout_seconds=None) -> ModelResponse:
        payload = {
            "model": self._model,
            "messages": messages,
            "stream": False,
            "options": self._options(max_tokens),
        }
        if json_mode:
            # Ollama's structured-output guarantee: the model is constrained
            # to emit a single JSON value. Used by callers (e.g. the SQL
            # agent) that must never fail to parse the model's output.
            payload["format"] = json_schema.get('schema',json_schema) if isinstance(json_schema,dict) else "json"
        if self._settings.ollama_keep_alive.strip():
            payload["keep_alive"] = self._settings.ollama_keep_alive.strip()
        started = time.perf_counter()
        timeout=self._timeout()
        if timeout_seconds is not None:
            timeout=min(float(timeout_seconds),float(timeout)) if isinstance(timeout,(int,float)) else float(timeout_seconds)
            if timeout<=0:raise ModelServiceError('MODEL_TIMEOUT','مهلت درخواست مدل پایان یافت.',504)
        from app.sql_agent.trace import external_model_attempt,provider_response,model_payload
        model_payload(messages[-1]['content'],'provider_transport')
        try:
            with httpx.Client(timeout=timeout,follow_redirects=False) as client:
                external_model_attempt(self.name,self.model)
                resp = client.post(self._endpoint(), json=payload)
                provider_response(self.name,self.model,resp.status_code,round((time.perf_counter()-started)*1000,3))
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            self._log_request_error(exc, payload)
            code = exc.response.status_code
            if code >= 500 or code == 429:
                raise ModelServiceError('MODEL_SERVICE_UNAVAILABLE', 'سرویس مدل در حال حاضر پاسخ‌گو نیست.', 503) from None
            message = 'مدل انتخاب‌شده در سرویس موجود نیست.' if code == 404 else 'مدل یا درخواست با سرویس متصل سازگار نیست.'
            raise ModelServiceError('MODEL_REQUEST_REJECTED', message, 400) from None
        except httpx.TimeoutException:
            raise ModelServiceError('MODEL_TIMEOUT', 'مهلت پاسخ مدل انتخاب‌شده تمام شد.', 504) from None
        except httpx.TransportError:
            raise ModelServiceError('MODEL_SERVICE_UNAVAILABLE', 'اتصال به سرویس مدل برقرار نشد.', 503) from None
        if data.get('model') and data['model'] != self._model:
            raise ModelServiceError('MODEL_RESPONSE_MISMATCH', 'مدل پاسخ‌دهنده با مدل انتخاب‌شده تطبیق ندارد.', 502)

        # Ollama's final response carries the real timing breakdown (ns). A
        # large load_ms means a cold model load (keep_alive too short / server
        # restart); large prompt_eval_ms means a big prompt, not a cold start.
        logger.info(
            "[OLLAMA] response_completed model=%s elapsed_ms=%d load_ms=%s prompt_eval_ms=%s eval_ms=%s total_ms=%s prompt_tokens=%s",
            self._model,
            int((time.perf_counter() - started) * 1000),
            _ns_to_ms(data.get("load_duration")),
            _ns_to_ms(data.get("prompt_eval_duration")),
            _ns_to_ms(data.get("eval_duration")),
            _ns_to_ms(data.get("total_duration")),
            data.get("prompt_eval_count"),
        )

        content = (data.get("message", {}) or {}).get("content", "")
        usage = self._usage(data)
        finish=data.get('done_reason') if data.get('done') is True else None
        return ModelResponse(content=content, usage=usage, provider=self.name, model=self._model,finish_reason=finish)

    @staticmethod
    def _usage(data: dict) -> dict[str, Any] | None:
        eval_count = data.get("eval_count")
        prompt_eval_count = data.get("prompt_eval_count")
        if eval_count is None and prompt_eval_count is None:
            return None
        result: dict[str, Any] = {
            "input_tokens": int(prompt_eval_count or 0),
            "output_tokens": int(eval_count or 0),
            "total_tokens": int((prompt_eval_count or 0) + (eval_count or 0)),
        }
        # Real Ollama timing/stats (nano-second durations). Exposed so UI can
        # show generated tokens, tokens/sec and generation time truthfully.
        for key in (
            "prompt_eval_count", "eval_count",
            "prompt_eval_duration", "eval_duration",
            "total_duration", "load_duration",
        ):
            if data.get(key) is not None:
                result[key] = data[key]
        return result

    @staticmethod
    def _attach_image(messages: list[dict], image_b64: str) -> list[dict]:
        """Attach a base64 image to the last user message (Ollama vision).

        Ollama's /api/chat accepts a base64 string (no data: URL prefix) under
        the message ``images`` field, so it can drive local vision models such
        as qwen2.5vl:7b.
        """
        out = [dict(m) for m in messages]
        for i in range(len(out) - 1, -1, -1):
            if out[i].get("role") == "user":
                out[i]["images"] = [image_b64]
                break
        return out

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        if kwargs.get("image_b64"):
            messages = self._attach_image(messages, kwargs["image_b64"])
        return self._request(messages, max_tokens=max_tokens, json_mode=bool(kwargs.get("json_mode")),
            json_schema=kwargs.get('json_schema'),timeout_seconds=kwargs.get('timeout_seconds'))

    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        full = []
        if system:
            full.append({"role": "system", "content": system})
        full.extend(messages)
        if kwargs.get("image_b64"):
            full = self._attach_image(full, kwargs["image_b64"])
        return self._request(full, max_tokens=max_tokens, json_mode=bool(kwargs.get("json_mode")),
            json_schema=kwargs.get('json_schema'),timeout_seconds=kwargs.get('timeout_seconds'))

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> Iterator[StreamChunk]:
        full = []
        if system:
            full.append({"role": "system", "content": system})
        full.extend(messages)
        if kwargs.get("image_b64"):
            full = self._attach_image(full, kwargs["image_b64"])

        payload = {
            "model": self._model,
            "messages": full,
            "stream": True,
            "options": self._options(max_tokens),
        }
        buffer: list[str] = []
        request_id = kwargs.get("request_id") or "-"
        if self._settings.ollama_keep_alive.strip():
            payload["keep_alive"] = self._settings.ollama_keep_alive.strip()
        final_usage: dict[str, int] | None = None
        request_started = time.perf_counter()
        logger.info("[STREAM] ollama_request_started request_id=%s model=%s elapsed_ms=0", request_id, self._model)
        # stream comment above; Chrome/Nginx/httpx see the connection stay open
        # as long as chunks keep arriving, so long generations never hit an
        # artificial read-timeout and the RemoteProtocolError case is avoided.
        with httpx.Client(timeout=self._stream_timeout()) as client:
            with client.stream("POST", self._endpoint(), json=payload) as resp:
                try:
                    resp.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    self._log_request_error(exc, payload)
                    raise
                logger.info(
                    "[STREAM] ollama_http_headers_received request_id=%s model=%s status=%s elapsed_ms=%d",
                    request_id, self._model, resp.status_code, int((time.perf_counter() - request_started) * 1000),
                )
                try:
                    line_cap = max(1, int(getattr(self._settings, "provider_frame_or_line_max_bytes",
                                                  262144) or 262144))
                    # Cooperative cancellation: observed BETWEEN transport
                    # lines. A read blocked inside the body iterator
                    # (headers / first body byte / next chunk gap) is
                    # bounded by the configured connect/read timeouts, not
                    # by this flag -- cross-thread close of the sync httpx
                    # response is NOT attempted (not guaranteed thread-safe
                    # on httpx 0.28.1), so cancel latency there equals the
                    # transport timeout.
                    # NOTE: the wrapper takes ``iter_text()`` (raw text
                    # chunks WITH newlines), never bare ``iter_lines()``:
                    # httpx 0.28.1 strips the trailing newline per line, so
                    # a newline-waiting framer fed with iter_lines() would
                    # hold EVERY line until end-of-stream (first-chunk
                    # timing lost; a mid-stream timeout would discard all
                    # received deltas instead of reporting them promptly).
                    # The iter_lines branch below exists ONLY for old test
                    # fakes without iter_text: stripped lines are
                    # re-terminated so framing stays prompt there too.
                    if hasattr(resp, "iter_text"):
                        _raw_text = resp.iter_text()
                    else:  # pragma: no cover - legacy test doubles only
                        def _raw_text():
                            for fragment in resp.iter_lines():
                                text = fragment if isinstance(fragment, str) else str(fragment)
                                yield text if text.endswith("\n") else text + "\n"
                        _raw_text = _raw_text()
                    for line in iter_capped_lines(_raw_text, line_cap):
                        if kwargs.get("cancel_event") and kwargs["cancel_event"].is_set():
                            logger.info(
                                "[STREAM] ollama_cancel_observed request_id=%s model=%s elapsed_ms=%d",
                                request_id, self._model,
                                int((time.perf_counter() - request_started) * 1000),
                            )
                            return
                        if not line:
                            continue
                        import json as _json
                        obj = _json.loads(line)
                        delta = (obj.get("message", {}) or {}).get("content", "")
                        if delta:
                            if not buffer:
                                logger.info(
                                    "[STREAM] ollama_first_chunk_received request_id=%s model=%s elapsed_ms=%d",
                                    request_id, self._model, int((time.perf_counter() - request_started) * 1000),
                                )
                            buffer.append(delta)
                            yield StreamChunk(content=delta, usage=None, provider=self.name, done=False)
                        if obj.get("done"):
                            final_usage = self._usage(obj)
                            logger.info(
                                "[STREAM] ollama_completed request_id=%s model=%s elapsed_ms=%d load_ms=%s prompt_eval_ms=%s eval_ms=%s total_ms=%s",
                                request_id, self._model,
                                int((time.perf_counter() - request_started) * 1000),
                                _ns_to_ms(obj.get("load_duration")),
                                _ns_to_ms(obj.get("prompt_eval_duration")),
                                _ns_to_ms(obj.get("eval_duration")),
                                _ns_to_ms(obj.get("total_duration")),
                            )
                except httpx.RemoteProtocolError as exc:
                    logger.error(
                        "Ollama closed the stream early (model=%s). Cause and connection "
                        "were dropped while generation was in progress: %s", self._model, exc,
                    )
                    raise
                except Exception:
                    logger.exception("Ollama stream read failed for model=%s", self._model)
                    raise
        # Emit a final usage chunk so callers get real token accounting.
        yield StreamChunk(content="", usage=final_usage, provider=self.name, done=True)


    @staticmethod
    def _log_request_error(exc: httpx.HTTPStatusError, payload: dict) -> None:
        """Log Ollama's error shape without prompt/CRM/raw content.

        A server error body can echo prompt/CRM data; log its length only.
        """
        try:
            body = len(getattr(exc.response, "text", "") or "")
        except Exception:  # noqa: BLE001 - best-effort body capture
            body = 0
        try:
            messages = payload.get("messages") or []
            shape = (
                f"messages={len(messages)} "
                f"chars={sum(len(str(m.get('content') or '')) for m in messages if isinstance(m, dict))} "
                f"options={sorted((payload.get('options') or {}).keys())} "
                f"stream={payload.get('stream')}"
            )
        except Exception:  # noqa: BLE001 - shape logging is best-effort
            shape = "messages=?"
        logger.error(
            "[OLLAMA] http_error model=%s status=%s response_chars=%s payload_shape=%s",
            payload.get("model") or "-",
            getattr(exc.response, "status_code", None),
            body,
            shape,
        )

    def _with_model(self, model: str) -> "OllamaProvider":
        return OllamaProvider(self._settings, model=model)

    def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/embed"
        payload = {"model": self._settings.ollama_embedding_model, "input": texts}
        # Embedding is usually fast; keep a sane timeout unless disabled.
        # Intentionally independent of ollama_dev_unlimited_wait (chat-only).
        _raw = self._settings.ollama_timeout
        timeout = None if _raw == 0 else _raw
        with httpx.Client(timeout=timeout if timeout is not None else 300.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data.get("embeddings", [])


def _ns_to_ms(value: Any) -> int | None:
    return int(value / 1_000_000) if isinstance(value, (int, float)) else None
