"""Native Gemini REST through ModelProvider; closed to real application data."""
import json
import logging
import math
import re
import time
from urllib.parse import urlsplit
import httpx
from app.core.config import get_settings
from app.core.request_lifetime import model_request
from app.providers.base import ModelProvider, ModelResponse, ModelServiceError, parse_retry_after
from app.providers.gemini_egress import authorize

logger = logging.getLogger(__name__)
OFFICIAL_BASE = 'https://generativelanguage.googleapis.com'
_USAGE_MAP = {'promptTokenCount':'input_tokens','candidatesTokenCount':'output_tokens','totalTokenCount':'total_tokens'}


class GeminiProvider(ModelProvider):
    name = 'gemini'

    def __init__(self, settings=None, model=None, api_key=None, base_url=None):
        self._settings = settings or get_settings()
        self._explicit_key = api_key
        if not self._explicit_key and not getattr(self._settings,'gemini_experimental_enabled',False):
            raise ModelServiceError('GEMINI_DISABLED','Gemini آزمایشی سمت سرور فعال نشده است.',403)
        self._model = model or self._settings.gemini_model
        if self._model.startswith('models/'): self._model = self._model[7:]
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',self._model)
                or (self._settings.gemini_api_key and self._settings.gemini_api_key in self._model)):
            raise ModelServiceError('GEMINI_MODEL_INVALID','شناسهٔ مدل Gemini نامعتبر است.',400)
        eff_key = self._explicit_key or self._settings.gemini_api_key
        if not eff_key:
            raise ModelServiceError('GEMINI_KEY_MISSING','کلید Gemini در backend تنظیم نشده است.',503)
        base = (base_url or self._settings.gemini_base_url or OFFICIAL_BASE).strip().rstrip('/')
        try:
            p = urlsplit(base)
            valid = (p.scheme=='https' and p.hostname=='generativelanguage.googleapis.com' and p.port in (None,443)
                     and p.path in ('','/v1beta') and not p.username and not p.password and not p.query and not p.fragment)
        except ValueError: valid = False
        if not valid:
            raise ModelServiceError('GEMINI_BASE_INVALID','این override برای API رسمی Gemini پشتیبانی نشده است؛ endpoint چاپ نشد.',400)
        self._base = OFFICIAL_BASE+'/v1beta'
        bound = self._settings.stream_buffer_timeout_seconds
        if isinstance(bound,bool) or not isinstance(bound,(int,float)) or not math.isfinite(bound) or bound<=0:
            raise ModelServiceError('GEMINI_TIMEOUT_INVALID','مهلت محدود مدل معتبر نیست.',503)
        self._timeout = min(float(bound),120.0)

    @property
    def model(self): return self._model

    def _with_model(self, model: str) -> "GeminiProvider":
        return GeminiProvider(self._settings, model=model, api_key=self._explicit_key)

    def _request(self, method, path, *, payload=None, texts=(), stage='generate', timeout_seconds=None):
        if self._explicit_key:
            key = self._explicit_key
            remaining = self._timeout
            if timeout_seconds is not None:
                if isinstance(timeout_seconds,bool) or not isinstance(timeout_seconds,(int,float)) or not math.isfinite(timeout_seconds) or timeout_seconds<=0:
                    raise ModelServiceError('GEMINI_TIMEOUT_INVALID','مهلت معتبر نیست.',503)
                remaining=min(remaining,float(timeout_seconds))
            error, data, status = None, None, None
            try:
                with httpx.Client(timeout=httpx.Timeout(remaining, connect=min(10.0, remaining)), follow_redirects=False, trust_env=False) as client:
                    from app.sql_agent.trace import external_model_attempt,provider_response
                    started=time.perf_counter();external_model_attempt(self.name,self.model)
                    response = model_request(client, method, self._base + path, trust_env=False, json=payload,
                        headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
                    status = response.status_code
                    provider_response(self.name,self.model,status,round((time.perf_counter()-started)*1000,3))
                    if status != 200:
                        code, message, public_status = {
                            400: ('GEMINI_REQUEST_REJECTED', 'مدل یا قابلیت درخواست‌شده پذیرفته نشد.', 400),
                            401: ('GEMINI_AUTH_FAILED', 'احراز هویت Gemini پذیرفته نشد؛ کلید API را بررسی کنید.', 401),
                            403: ('GEMINI_ACCESS_DENIED', 'مجوز این عملیات Gemini تأیید نشد.', 403),
                            404: ('GEMINI_MODEL_UNAVAILABLE', 'مدل یا مسیر Gemini در دسترس نیست.', 400),
                            429: ('GEMINI_QUOTA', 'سهمیه یا ظرفیت Gemini کافی نیست.', 429),
                        }.get(status, ('GEMINI_SERVICE_ERROR', 'سرویس Gemini درخواست را کامل نکرد.', 503))
                        error = ModelServiceError(code, message, public_status)
                        # Kept on the exception only; the ambiguity step owns its diagnostic trace.
                        try:
                            body = response.json().get('error', {})
                            error.provider_body = {'code': status, 'message': str(body.get('message', '')).replace(key, '[redacted]')[:2000],
                                                   'status': str(body.get('status', '')).replace(key, '[redacted]')[:80]}
                        except (ValueError, AttributeError, TypeError):
                            error.provider_body = {'code': status, 'message': 'non_json_provider_error'}
                        error.retry_after_seconds = parse_retry_after(response.headers.get('retry-after'))
                    else:
                        try:
                            data = response.json()
                        except ValueError:
                            error = ModelServiceError('GEMINI_INVALID_RESPONSE', 'ساختار پاسخ Gemini معتبر نیست.', 502)
            except httpx.TimeoutException:
                error = ModelServiceError('GEMINI_TIMEOUT', 'مهلت پاسخ Gemini تمام شد.', 504)
            except httpx.TransportError:
                error = ModelServiceError('GEMINI_UNAVAILABLE', 'اتصال به Gemini برقرار نشد.', 503)
            if error:
                raise error from None
            if not isinstance(data, dict):
                raise ModelServiceError('GEMINI_INVALID_RESPONSE', 'ساختار پاسخ Gemini معتبر نیست.', 502)
            return data
        scope = authorize(self._settings,texts)
        key = self._settings.gemini_api_key
        if key in json.dumps(payload,ensure_ascii=False) or key in self._model:
            raise ModelServiceError('GEMINI_DATA_EGRESS_DENIED','محتوای حساس برای ارسال مجاز نیست.',403)
        remaining = min(self._timeout,scope.deadline-time.monotonic())
        if remaining<=0: raise ModelServiceError('GEMINI_DEADLINE','مهلت درخواست پایان یافت.',504)
        record = scope.budget.reserve(stage,self.model)
        started = time.perf_counter()
        # Record phase names/times only; trace info contains headers and must
        # never be copied, logged, or passed to the UI.
        phases = {}
        def trace(name, info):
            if name in {
                'connection.connect_tcp.complete','connection.start_tls.complete',
                'http11.send_request_headers.complete','http11.send_request_body.complete',
                'http11.receive_response_headers.complete','http11.receive_response_body.complete',
            }:
                phases[name] = int((time.perf_counter()-started)*1000)
        error, data, status = None, None, None
        try:
            with httpx.Client(timeout=httpx.Timeout(remaining,connect=min(10.0,remaining)),follow_redirects=False,trust_env=False) as client:
                response = client.request(method,self._base+path,json=payload,
                    headers={'x-goog-api-key':key,'Content-Type':'application/json'},extensions={'trace':trace})
                status = response.status_code
                record['response_json'] = response.headers.get('content-type','').split(';')[0].strip() == 'application/json'
                record['via_header_present'] = 'via' in response.headers
                if status!=200:
                    try: details = response.json().get('error',{})
                    except (ValueError,AttributeError,TypeError): details = {}
                    error_status = details.get('status') if isinstance(details,dict) else None
                    if isinstance(error_status,str) and error_status in {
                        'INVALID_ARGUMENT','UNAUTHENTICATED','PERMISSION_DENIED','NOT_FOUND',
                        'RESOURCE_EXHAUSTED','UNAVAILABLE','INTERNAL','DEADLINE_EXCEEDED','FAILED_PRECONDITION',
                    }:
                        record['upstream_error_status'] = error_status
                    code, message, public_status = {
                        400:('GEMINI_REQUEST_REJECTED','مدل یا قابلیت درخواست‌شده پذیرفته نشد.',400),
                        401:('GEMINI_AUTH_FAILED','احراز هویت Gemini پذیرفته نشد.',401),
                        403:('GEMINI_ACCESS_DENIED','مجوز این عملیات Gemini تأیید نشد.',403),
                        404:('GEMINI_MODEL_UNAVAILABLE','مدل یا مسیر Gemini در دسترس نیست.',400),
                        429:('GEMINI_QUOTA','سهمیه یا ظرفیت Gemini کافی نیست.',429),
                    }.get(status,('GEMINI_SERVICE_ERROR','سرویس Gemini درخواست را کامل نکرد.',503))
                    error = ModelServiceError(code,message,public_status)
                elif key in response.text:
                    error = ModelServiceError('GEMINI_INVALID_RESPONSE','پاسخ سرویس قابل استفاده نیست.',502)
                else: data = response.json()
        except httpx.TimeoutException as exc:
            record['timeout_phase'] = type(exc).__name__
            error = ModelServiceError('GEMINI_TIMEOUT','مهلت پاسخ Gemini تمام شد.',504)
        except httpx.TransportError:
            error = ModelServiceError('GEMINI_UNAVAILABLE','اتصال به Gemini برقرار نشد.',503)
        except (ValueError,TypeError):
            error = ModelServiceError('GEMINI_INVALID_RESPONSE','پاسخ Gemini JSON معتبر نیست.',502)
        except Exception:
            error = ModelServiceError('GEMINI_CLIENT_ERROR','درخواست Gemini کامل نشد؛ جزئیات داخلی نمایش داده نمی‌شود.',503)
        record.update(latency_ms=int((time.perf_counter()-started)*1000),upstream_http_status=status,
                      status=error.code if error else 'http_complete',transport_phases_ms=phases)
        logger.info('[GEMINI] request_id=%s stage=%s provider=gemini model=%s attempt=%d latency_ms=%d status=%s',
                    scope.request_id,stage,self.model,record['attempt'],record['latency_ms'],record['status'])
        if error: raise error from None
        authorize(self._settings,texts)
        if not isinstance(data,dict): raise ModelServiceError('GEMINI_INVALID_RESPONSE','ساختار پاسخ Gemini معتبر نیست.',502)
        return data

    def list_models(self):
        data = self._request('GET','/models?pageSize=1000',stage='metadata')
        models = data.get('models')
        if not isinstance(models,list): raise ModelServiceError('GEMINI_INVALID_RESPONSE','فهرست مدل‌ها معتبر نیست.',502)
        return {'models':[{'name':m['name'],'methods':m.get('supportedGenerationMethods',[])}
                          for m in models if isinstance(m,dict) and isinstance(m.get('name'),str)],
                'partial':bool(data.get('nextPageToken'))}

    def generate(self,prompt,system=None,max_tokens=None,**kwargs):
        return self.chat([{'role':'user','content':prompt}],system=system,max_tokens=max_tokens,**kwargs)

    def chat(self,messages,system=None,max_tokens=None,**kwargs):
        contents, texts = [], []
        if system: texts.append(system)
        for message in messages:
            if set(message)-{'role','content'} or message.get('role') not in ('user','assistant') or not isinstance(message.get('content'),str):
                raise ModelServiceError('GEMINI_CONTENT_UNSUPPORTED','فقط متن مصنوعی تأییدشده مجاز است.',400)
            texts.append(message['content'])
            contents.append({'role':'model' if message['role']=='assistant' else 'user','parts':[{'text':message['content']}]})
        config = {'responseMimeType':'application/json'} if kwargs.get('json_mode') else {}
        if kwargs.get('json_schema') is not None:
            config['responseJsonSchema']=kwargs['json_schema']['schema']
        if max_tokens is not None:
            if type(max_tokens) is not int or max_tokens<=0: raise ModelServiceError('GEMINI_TOKEN_BOUND','سقف خروجی معتبر نیست.',400)
            config['maxOutputTokens'] = max_tokens
        config['temperature'] = float(kwargs.get('temperature', 0.0))
        payload = {'contents':contents,'generationConfig':config}
        if system: payload['systemInstruction'] = {'parts':[{'text':system}]}
        from app.sql_agent.trace import model_payload
        model_payload(messages[-1]['content'],'provider_transport')
        data = self._request('POST','/models/'+self.model+':generateContent',payload=payload,texts=texts,stage=kwargs.get('stage','generate'),timeout_seconds=kwargs.get('timeout_seconds'))
        candidates, feedback = data.get('candidates'), data.get('promptFeedback') or {}
        if (not isinstance(feedback,dict) or feedback.get('blockReason') or not isinstance(candidates,list)
                or len(candidates)!=1 or not isinstance(candidates[0],dict)):
            raise ModelServiceError('GEMINI_BLOCKED','Gemini پاسخ قابل استفاده ارائه نکرد.',502)
        candidate = candidates[0]
        content_block = candidate.get('content') or {}
        parts = content_block.get('parts',[]) if isinstance(content_block,dict) else []
        if (candidate.get('finishReason')!='STOP' or not isinstance(parts,list)
                or any(not isinstance(p,dict) or p.get('functionCall') or not isinstance(p.get('text',''),str) for p in parts)):
            raise ModelServiceError('GEMINI_INCOMPLETE','پاسخ Gemini ناقص یا متوقف شده است؛ SQL اجرا نشد.',502)
        content = ''.join(p.get('text','') for p in parts if not p.get('thought'))
        if not content.strip(): raise ModelServiceError('GEMINI_EMPTY','Gemini پاسخ متنی معتبر برنگرداند.',502)
        if kwargs.get('json_mode'):
            try: parsed = json.loads(content)
            except (ValueError,TypeError): parsed = None
            if not isinstance(parsed,dict):
                from app.providers.json_output import first_object, wrapped_json_allowed
                if wrapped_json_allowed():
                    try: parsed = first_object(content)
                    except ValueError: pass
            if not isinstance(parsed,dict): raise ModelServiceError('GEMINI_INVALID_JSON','خروجی ساخت‌یافتهٔ Gemini معتبر نیست.',502)
        metadata = data.get('usageMetadata') or {}
        if not isinstance(metadata,dict): metadata = {}
        usage = {target:metadata[name] for name,target in _USAGE_MAP.items()
                 if type(metadata.get(name)) is int and metadata[name]>=0}
        return ModelResponse(content=content,usage=usage or None,provider=self.name,model=self.model,finish_reason='stop')
