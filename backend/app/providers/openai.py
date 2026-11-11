"""OpenAI-compatible cloud provider.

Token usage is reported by OpenAI-style APIs in ``usage`` and is passed
through verbatim (no estimation).
"""

import logging
import time
from typing import Any, Iterator

import httpx

from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelResponse, StreamChunk
from app.providers.model_catalog import ModelCatalog, ModelSpec

logger = logging.getLogger(__name__)


def _extract_usage(data: dict[str, Any]) -> dict[str, int] | None:
    usage = data.get("usage")
    if not usage:
        return None
    # OpenAI-compatible APIs may return reasoning tokens in a nested field.
    details = usage.get("completion_tokens_details") or {}
    reasoning = details.get("reasoning_tokens")
    accepted_prediction = details.get("accepted_prediction_tokens")
    rejected_prediction = details.get("rejected_prediction_tokens")
    result = {
        "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
        "output_tokens": int(usage.get("completion_tokens", 0) or 0),
        "total_tokens": int(usage.get("total_tokens", 0) or 0),
    }
    if reasoning is not None:
        result["reasoning_tokens"] = int(reasoning)
    if accepted_prediction is not None:
        result["accepted_prediction_tokens"] = int(accepted_prediction)
    if rejected_prediction is not None:
        result["rejected_prediction_tokens"] = int(rejected_prediction)
    return result


def _extract_content(data: dict[str, Any]) -> str:
    """Read visible assistant text from OpenAI-compatible response shapes."""
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            (
                part.get("text")
                or part.get("content")
                or (part.get("output_text", "") if isinstance(part.get("output_text"), str) else "")
                or ""
            ) if isinstance(part, dict) else str(part)
            for part in content
        )
    # Some reasoning-compatible gateways place visible text under a
    # provider-specific field instead of `content`.
    for key in ("text", "output_text", "response", "answer"):
        value = message.get(key)
        if isinstance(value, str) and value:
            return value
    # Some OpenAI-compatible APIs use the legacy completion field.
    return choice.get("text") or ""


class OpenAIProvider(ModelProvider):
    name = "openai"
    responses_api_compatibility = True
    report_upstream_model = False

    def __init__(
        self,
        settings=None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        provider_name: str = "openai",
    ) -> None:
        self._settings = settings or get_settings()
        self._model = model or getattr(self._settings, "openai_model", "gpt-4o")
        self._api_key = api_key if api_key is not None else getattr(self._settings, "openai_api_key", "")
        self._base_url = base_url if base_url is not None else getattr(self._settings, "openai_base_url", "https://api.openai.com/v1")
        self.name = provider_name
        self._spec: ModelSpec | None = ModelCatalog.get(self._model)

    @property
    def model(self) -> str:
        return self._model

    def _with_model(self, model: str) -> "OpenAIProvider":
        return OpenAIProvider(self._settings, model=model, api_key=self._api_key, base_url=self._base_url, provider_name=self.name)

    def _chat_url(self):
        from app.core.url_safety import build_openai_chat_url
        return build_openai_chat_url(self._base_url)

    def _is_reasoning_model(self) -> bool:
        if self._spec is not None:
            return self._spec.reasoning
        name = self._model.lower()
        return name.startswith("gpt-5") or name.startswith("o1") or name.startswith("o3") or "gpt-oss" in name

    def _is_vision_model(self) -> bool:
        return bool(self._spec and self._spec.vision)

    def _completion_limit(self, requested: int | None) -> int:
        limit = requested or self._settings.default_max_tokens
        if self._is_reasoning_model():
            return max(limit, self._settings.reasoning_min_completion_tokens)
        return limit

    def _payload(self, messages: list[dict[str, str]], completion_limit: int, model: str | None = None) -> dict[str, Any]:
        chosen = model or self._model
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": messages,
            "temperature": 0.2,
        }
        chosen_str = str(chosen).lower()
        is_groq = ("api.groq.com" in getattr(self, "_base_url", "") or "groq" in getattr(self, "name", "").lower() or "gpt-oss" in chosen_str)
        if self._is_reasoning_model():
            payload["max_completion_tokens"] = max(completion_limit, 2048) if is_groq else completion_limit
            payload["reasoning_effort"] = "low" if is_groq else "minimal"
        else:
            payload["max_tokens"] = completion_limit
        return payload

    def _post_chat(self, url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
        from app.providers.base import ModelServiceError
        from app.sql_agent.trace import model_payload
        from app.core.request_lifetime import current, model_request
        if payload.get('messages'):model_payload(payload['messages'][-1]['content'],'provider_transport')
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                from app.sql_agent.trace import external_model_attempt
                external_model_attempt(self.name,self._model)
                started=time.perf_counter()
                response = (model_request(client, "POST", url, headers=headers, json=payload)
                            if current() is not None else client.post(url, headers=headers, json=payload))
                from app.sql_agent.trace import provider_response
                provider_response(self.name,self._model,response.status_code,round((time.perf_counter()-started)*1000,3))
                if (response.status_code == 400 and
                        (payload.get('response_format') or {}).get('type') in ('json_object','json_schema')):
                    # A structured generation rejection is not a transport or
                    # quota failure. Preserve only its fixed class; never send
                    # failed_generation, error text or provider internals back.
                    try:
                        body = response.json()
                        error = body.get('error') if isinstance(body, dict) else None
                    except ValueError:
                        error = None
                    if isinstance(error, dict) and error.get('code') == 'json_validate_failed':
                        from app.sql_agent.trace import structured_rejection
                        try:structured_rejection(payload,error)
                        except Exception:pass
                        raise ModelServiceError('MODEL_JSON_INVALID',
                            'ساختار JSON خروجی مدل معتبر نبود.', 400)
                if self.responses_api_compatibility and response.status_code == 400 and "responses" in response.text.lower():
                    # Seamless support for OpenAI Responses API (e.g. gpt-5.6-sol on AgentRouter)
                    responses_url = url.replace("/chat/completions", "/responses")
                    resp_payload = {
                        "model": payload.get("model"),
                        "input": payload.get("messages", []),
                        "max_output_tokens": payload.get("max_tokens") or payload.get("max_completion_tokens") or 2048,
                    }
                    external_model_attempt(self.name,self._model)
                    started=time.perf_counter()
                    resp2 = (model_request(client, "POST", responses_url, headers=headers, json=resp_payload)
                             if current() is not None else client.post(responses_url, headers=headers, json=resp_payload))
                    provider_response(self.name,self._model,resp2.status_code,round((time.perf_counter()-started)*1000,3))
                    if resp2.status_code == 200:
                        data2 = resp2.json()
                        out_text = ""
                        for item in data2.get("output", []):
                            if item.get("type") == "message":
                                for c in item.get("content", []):
                                    if c.get("text"):
                                        out_text += c.get("text")
                        return {
                            "choices": [{"message": {"role": "assistant", "content": out_text}}],
                            "usage": data2.get("usage", {}),
                        }
                    response = resp2

                if response.status_code == 400 and "content-blocked" in response.text.lower():
                    raise ModelServiceError("CONTENT_BLOCKED", "ارائه‌دهنده پیام را به دلیل فیلتر محتوایی (الزام زبان انگلیسی یا زمینهٔ کد) مسدود کرد.", 400)
                if response.status_code in (401, 403):
                    if "unauthorized client" in response.text.lower():
                        raise ModelServiceError("UNAUTHORIZED_CLIENT", "کلاینت توسط درگاه ارائه‌دهنده مسدود شد. هدر کلاینت مجاز الزامی است.", 401)
                    raise ModelServiceError("OPENAI_AUTH_FAILED", "احراز هویت ارائه‌دهنده پذیرفته نشد؛ کلید API را بررسی کنید.", 401)
                if response.status_code == 404:
                    raise ModelServiceError("OPENAI_MODEL_UNAVAILABLE", f"مدل «{self._model}» در این ارائه‌دهنده یافت نشد یا در دسترس نیست.", 404)
                if response.status_code == 429:
                    from app.sql_agent.trace import provider_rate_limit
                    provider_rate_limit(response.headers, url=url, stage='chat_completion')
                    err = ModelServiceError("OPENAI_QUOTA", "ارائه‌دهنده درخواست را با خطای 429 (محدودیت نرخ یا سهمیه) نپذیرفت. لطفاً کمی بعد دوباره امتحان کنید.", 429)
                    try:
                        from email.utils import parsedate_to_datetime
                        from datetime import datetime, timezone
                        retry=response.headers.get('retry-after','')
                        err.retry_after_seconds=max(0,float(retry)) if retry.replace('.','',1).isdigit() else max(0,(parsedate_to_datetime(retry)-datetime.now(timezone.utc)).total_seconds())
                    except (ValueError,TypeError,OverflowError):err.retry_after_seconds=None
                    raise err
                if response.status_code >= 400:
                    failure=ModelServiceError("OPENAI_REQUEST_FAILED", f"درخواست مدل با خطای {response.status_code} مواجه شد.", response.status_code)
                    try:
                        from email.utils import parsedate_to_datetime
                        from datetime import datetime, timezone
                        retry=response.headers.get('retry-after','')
                        failure.retry_after_seconds=max(0,float(retry)) if retry.replace('.','',1).isdigit() else max(0,(parsedate_to_datetime(retry)-datetime.now(timezone.utc)).total_seconds())
                    except (ValueError,TypeError,OverflowError):failure.retry_after_seconds=None
                    raise failure
                return response.json()
        except ModelServiceError:
            raise
        except httpx.TimeoutException:
            raise ModelServiceError("OPENAI_TIMEOUT", "مهلت پاسخ ارائه‌دهنده به پایان رسید (Timeout).", 504) from None
        except httpx.ConnectError:
            raise ModelServiceError("OPENAI_CONNECT_ERROR", "اتصال به سرویس ارائه‌دهنده برقرار نشد. شبکه یا آدرس را بررسی کنید.", 503) from None
        except httpx.TransportError as exc:
            raise ModelServiceError("OPENAI_NETWORK_ERROR", f"خطای شبکه در ارتباط با سرویس: {type(exc).__name__}", 503) from None

    @staticmethod
    def _is_reasoning_length_without_text(data: dict[str, Any], content: str) -> bool:
        choice = (data.get("choices") or [{}])[0]
        return choice.get("finish_reason") == "length" and not content.strip()

    @staticmethod
    def _attach_image(messages: list[dict], image_b64: str) -> list[dict]:
        """Turn the last user message into an OpenAI vision content array."""
        out: list[dict] = []
        for i, msg in enumerate(messages):
            if i == len(messages) - 1 and msg.get("role") == "user":
                user_content = msg.get("content", "")
                out.append({
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_content},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                    ],
                })
            else:
                out.append(msg)
        return out

    def _payload(self, messages: list[dict[str, str]], completion_limit: int, model: str | None = None) -> dict[str, Any]:
        chosen = model or self._model
        payload: dict[str, Any] = {
            "model": chosen,
            "messages": messages,
            "temperature": 0.2,
        }
        chosen_str = str(chosen).lower()
        is_groq = ("api.groq.com" in getattr(self, "_base_url", "") or "groq" in getattr(self, "name", "").lower() or "gpt-oss" in chosen_str)
        if self._is_reasoning_model():
            payload["max_completion_tokens"] = max(completion_limit, 2048) if is_groq else completion_limit
            payload["reasoning_effort"] = "low" if is_groq else "minimal"
        else:
            payload["max_tokens"] = completion_limit
        return payload

    def _chat_completion(self, messages: list[dict[str, str]], max_tokens: int | None = None, model: str | None = None, image_b64: str | None = None, *, json_mode: bool = False, timeout_seconds: float = 60.0, json_schema: dict | None = None, temperature: float | None = None) -> ModelResponse:
        url = self._chat_url()
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "cline/1.0.0",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        chosen = model or self._model
        spec = ModelCatalog.get(chosen) if model is not None else self._spec
        limit = self._completion_limit(max_tokens)
        payload_messages = self._attach_image(messages, image_b64) if image_b64 else messages
        payload = self._payload(payload_messages, limit, chosen)
        if temperature is not None:
            payload["temperature"] = temperature
        # GPT-OSS on Groq is a reasoning model, but OpenAI's `minimal`
        # value is not its contract. Keep the requested completion ceiling.
        from urllib.parse import urlsplit
        if chosen=='openai/gpt-oss-120b' or urlsplit(url).hostname=='api.groq.com':
            payload.pop('max_tokens',None)
            payload['max_completion_tokens']=max(limit, 2048)
            payload['reasoning_effort']='low'
        if json_mode:
            payload['response_format'] = {'type':'json_object'}
            if json_schema is not None:
                payload['response_format']={'type':'json_schema','json_schema':json_schema}
        data = self._post_chat(url, headers, payload, timeout=max(0.1,min(60.0,timeout_seconds)))

        content = _extract_content(data)
        usage = _extract_usage(data)
        if spec:
            usage = self._attach_cost(usage, spec)
        choice = (data.get("choices") or [{}])[0]
        if json_mode:
            from app.providers.base import ModelServiceError
            if choice.get('finish_reason') not in (None,'stop') or (choice.get('message') or {}).get('refusal'):
                raise ModelServiceError('MODEL_OUTPUT_INCOMPLETE','خروجی مدل کامل یا قابل استفاده نبود؛ SQL اجرا نشد.',502)
            if not content.strip():
                raise ModelServiceError('MODEL_OUTPUT_EMPTY','مدل خروجی متنی معتبری نداد؛ SQL اجرا نشد.',502)

        # Retry only for the specific reasoning-budget exhaustion condition.
        is_reasoning = self._is_reasoning_model()
        from app.sql_agent.trace import owner_sink
        if not json_mode and is_reasoning and self._is_reasoning_length_without_text(data, content):
            retry_limit = max(limit + 1, self._settings.reasoning_retry_completion_tokens)
            logger.warning(
                "Reasoning budget exhausted without visible text; retrying once. "
                "model=%s first_usage=%s first_limit=%s retry_limit=%s",
                chosen, usage, limit, retry_limit,
            )
            retry_data = self._post_chat(url, headers, self._payload(payload_messages, retry_limit, chosen))
            retry_content = _extract_content(retry_data)
            retry_usage = _extract_usage(retry_data)
            if spec:
                retry_usage = self._attach_cost(retry_usage, spec)
            retry_choice = (retry_data.get("choices") or [{}])[0]
            logger.info(
                "Reasoning retry completed: model=%s usage=%s finish_reason=%s visible_content=%s",
                chosen, retry_usage, retry_choice.get("finish_reason"), bool(retry_content.strip()),
            )
            data, content, usage, limit = retry_data, retry_content, retry_usage, retry_limit

        if not content.strip():
            logger.warning(
                "OpenAI-compatible provider returned empty visible content; "
                "model=%s finish_reason=%s usage=%s response_keys=%s completion_limit=%s",
                chosen,
                (data.get("choices") or [{}])[0].get("finish_reason"),
                usage,
                list(data.keys()),
                limit,
            )
        upstream_model = data.get("model")
        actual_model = upstream_model if self.report_upstream_model and isinstance(upstream_model, str) and upstream_model else chosen
        return ModelResponse(content=content, usage=usage, provider=self.name, model=actual_model,
                             finish_reason=(data.get("choices") or [{}])[0].get("finish_reason"))

    @staticmethod
    def _attach_cost(usage: dict[str, int] | None, spec: ModelSpec | None) -> dict[str, Any] | None:
        """Estimate cost from real token counts. Never fabricates tokens."""
        if not usage:
            return usage
        inp = usage.get("input_tokens", 0) or 0
        out = usage.get("output_tokens", 0) or 0
        cost = None
        if spec and (spec.input_price or spec.output_price):
            cost = round((inp / 1_000_000 * spec.input_price) + (out / 1_000_000 * spec.output_price), 6)
        result = dict(usage)
        if cost is not None:
            result["estimated_cost_usd"] = cost
        result["model"] = spec.id if spec else ""
        return result

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, model: str | None = None, **kwargs: Any) -> ModelResponse:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self._chat_completion(messages, max_tokens=max_tokens, model=model, image_b64=kwargs.get("image_b64"),
                                     json_mode=kwargs.get('json_mode',False),timeout_seconds=kwargs.get('timeout_seconds',60.0),
                                     json_schema=kwargs.get('json_schema'),temperature=kwargs.get('temperature'))

    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        full = []
        if system:
            full.append({"role": "system", "content": system})
        full.extend(messages)
        return self._chat_completion(full, max_tokens=max_tokens, model=model, image_b64=kwargs.get("image_b64"),
                                     timeout_seconds=kwargs.get('timeout_seconds',60.0))

    def _post_chat_stream(self,url,headers,payload,*,timeout_seconds,cancel_event=None):
        from app.providers.base import ModelServiceError
        from app.sql_agent.trace import external_model_attempt
        import json,time
        deadline=time.perf_counter()+float(timeout_seconds)
        remaining=deadline-time.perf_counter()
        if remaining<=0:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
        configured=float(getattr(self._settings,'openai_stream_read_timeout',0) or 0)
        read=min(configured,remaining) if configured>0 else remaining
        timeout=httpx.Timeout(connect=min(10,remaining),read=read,write=min(10,remaining),pool=min(10,remaining))
        try:
            with httpx.Client(timeout=timeout,follow_redirects=False) as client:
                external_model_attempt(self.name,self._model)
                with client.stream('POST',url,headers=headers,json=payload) as response:
                    from app.sql_agent.trace import provider_response
                    provider_response(self.name,self._model,response.status_code,0)
                    if response.status_code in (401,403):raise ModelServiceError('OPENAI_AUTH_FAILED','احراز هویت مدل پذیرفته نشد.',response.status_code)
                    if response.status_code==429:
                        from app.sql_agent.trace import provider_rate_limit
                        provider_rate_limit(response.headers, url=url, stage='chat_stream')
                        err = ModelServiceError('OPENAI_QUOTA','ارائه‌دهنده با محدودیت نرخ یا سهمیه پاسخ داد.',429)
                        try:
                            from email.utils import parsedate_to_datetime
                            from datetime import datetime, timezone
                            retry=response.headers.get('retry-after','')
                            err.retry_after_seconds=max(0,float(retry)) if retry.replace('.','',1).isdigit() else max(0,(parsedate_to_datetime(retry)-datetime.now(timezone.utc)).total_seconds())
                        except (ValueError,TypeError,OverflowError):err.retry_after_seconds=None
                        raise err
                    if response.status_code>=400:raise ModelServiceError('OPENAI_REQUEST_FAILED','درخواست پاسخ جریانی پذیرفته نشد.',response.status_code)
                    for line in response.iter_lines():
                        if cancel_event is not None and cancel_event.is_set():raise ModelServiceError('REQUEST_CANCELLED','درخواست متوقف شد.')
                        if time.perf_counter()>=deadline:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
                        if not line.startswith('data:'):continue
                        value=line[5:].strip()
                        if value=='[DONE]':yield None;return
                        if value:
                            try:yield json.loads(value)
                            except (ValueError,TypeError):raise ModelServiceError('GENERAL_STREAM_INVALID','جریان پاسخ معتبر نبود.',502) from None
        except ModelServiceError:raise
        except httpx.TimeoutException:raise ModelServiceError('OPENAI_TIMEOUT','مهلت پاسخ جریانی پایان یافت.',504) from None
        except httpx.TransportError:raise ModelServiceError('OPENAI_NETWORK_ERROR','ارتباط پاسخ جریانی قطع شد.',503) from None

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

        from app.providers.base import ModelServiceError
        url=self._chat_url()
        headers={'Content-Type':'application/json','User-Agent':'cline/1.0.0'}
        if self._api_key:headers['Authorization']='Bearer '+self._api_key
        limit = self._completion_limit(max_tokens)
        # Use the resolved model (a Cloud model selected via model_override is
        # carried on self._model), never the .env default.
        payload={**self._payload(full,limit),'stream':True,'stream_options':{'include_usage':True}}
        finish=None;usage=None;actual_model=self._model
        for obj in self._post_chat_stream(url,headers,payload,timeout_seconds=kwargs.get('timeout_seconds',60.0),cancel_event=kwargs.get('cancel_event')):
            if obj is None:
                if finish not in ('stop','length'):raise ModelServiceError('GENERAL_OUTPUT_INCOMPLETE','پایان معتبر پاسخ دریافت نشد.',502)
                yield StreamChunk(done=True,provider=self.name,model=actual_model,usage=usage,finish_reason=finish);return
            choice=(obj.get('choices') or [{}])[0]
            if isinstance(obj.get('model'),str):actual_model=obj['model']
            finish=choice.get('finish_reason') or finish
            usage=_extract_usage(obj) or usage
            delta=(choice.get('delta') or {}).get('content','')
            if delta:yield StreamChunk(content=delta,provider=self.name)
        raise ModelServiceError('GENERAL_STREAM_INCOMPLETE','جریان پاسخ پیش از پایان معتبر قطع شد.',502)

    def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        url = f"{self._settings.openai_base_url.rstrip('/')}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._settings.openai_api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self._settings.openai_embedding_model, "input": texts}
        with httpx.Client(timeout=120) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return [item["embedding"] for item in data["data"]]
