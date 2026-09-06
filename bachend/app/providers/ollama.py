"""Ollama-based local model provider.

Tailored for on-premise CPU inference (e.g. Qwen2.5:14b). Local behaviour is
kept distinct from cloud:
  - num_thread lets Ollama use the machine's full CPU.
  - timeout = 0 disables httpx timeout so long CPU answers never ReadTime out.
  - num_predict uses a generous ceil (ollama_max_tokens) so answers are not
    truncated; user "complete/detailed" requests are not arbitrarily capped.
Non-streaming requests return the full content in one response.
"""

import json
import logging
import time
from threading import Event
from typing import Any, Iterator

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse, StreamChunk

logger = logging.getLogger(__name__)


class OllamaProvider(ModelProvider):
    name = "local"

    def __init__(self, settings=None, model: str | None = None) -> None:
        self._settings = settings or get_settings()
        self._model = model or self._settings.ollama_model

    @property
    def model(self) -> str:
        return self._model

    def _endpoint(self) -> str:
        return f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"

    def _timeout(self) -> float | None:
        # 0 => wait indefinitely (no artificial cut for slow CPU inference).
        return None if self._settings.ollama_timeout == 0 else self._settings.ollama_timeout

    def _stream_timeout(self) -> httpx.Timeout:
        """Per-phase timeouts tuned for long on-prem streaming.

        - connect: short, so a down Ollama fails fast instead of hanging.
        - read: large/configurable (0 => never cut) so slow chunks between
          tokens are never interpreted as a timeout.
        """
        connect = self._settings.ollama_connect_timeout
        read = None if self._settings.ollama_read_timeout == 0 else self._settings.ollama_read_timeout
        return httpx.Timeout(connect=connect, write=connect, pool=connect, read=read)

    def _options(self, max_tokens: int | None) -> dict[str, Any]:
        options: dict[str, Any] = {}
        ceiling = max(max_tokens or 0, self._settings.ollama_max_tokens)
        options["num_predict"] = ceiling
        if self._settings.ollama_num_threads and self._settings.ollama_num_threads > 0:
            options["num_thread"] = self._settings.ollama_num_threads
        return options

    def _request(self, messages: list[dict[str, str]], max_tokens: int | None = None, json_mode: bool = False) -> ModelResponse:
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
            payload["format"] = "json"
        if self._settings.ollama_keep_alive.strip():
            payload["keep_alive"] = self._settings.ollama_keep_alive.strip()
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self._timeout()) as client:
                resp = client.post(self._endpoint(), json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            self._log_request_error(exc, payload)
            raise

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
        return ModelResponse(content=content, usage=usage, provider=self.name, model=self._model)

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
        return self._request(messages, max_tokens=max_tokens, json_mode=bool(kwargs.get("json_mode")))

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
        return self._request(full, max_tokens=max_tokens, json_mode=bool(kwargs.get("json_mode")))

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
                    for line in resp.iter_lines():
                        if kwargs.get("cancel_event") and kwargs["cancel_event"].is_set():
                            # Closing the response context aborts Ollama's
                            # active generation instead of hiding its output.
                            logger.info("Ollama stream cancelled for %s", self._model)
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
        """Log Ollama's error response body + the (truncated) request payload.

        Ollama returns important diagnostics in the body (e.g. ``time: missing
        unit in duration ...`` for a bad keep_alive). Without this, a 400/404
        surfaces to callers as a bare HTTP status with no cause.
        """
        try:
            body = (getattr(exc.response, "text", "") or "")[:1000]
        except Exception:  # noqa: BLE001 - best-effort body capture
            body = ""
        try:
            payload_text = json.dumps(payload, ensure_ascii=False)[:2000]
        except Exception:  # noqa: BLE001 - payload may contain non-serialisable values
            payload_text = repr(payload)[:2000]
        logger.error(
            "[OLLAMA] http_error model=%s status=%s response=%r payload=%r",
            payload.get("model") or "-",
            getattr(exc.response, "status_code", None),
            body,
            payload_text,
        )

    def _with_model(self, model: str) -> "OllamaProvider":
        return OllamaProvider(self._settings, model=model)

    def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/embed"
        payload = {"model": self._settings.ollama_embedding_model, "input": texts}
        # Embedding is usually fast; keep a sane timeout unless disabled.
        timeout = self._timeout()
        with httpx.Client(timeout=timeout if timeout is not None else 300.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data.get("embeddings", [])


def _ns_to_ms(value: Any) -> int | None:
    return int(value / 1_000_000) if isinstance(value, (int, float)) else None
