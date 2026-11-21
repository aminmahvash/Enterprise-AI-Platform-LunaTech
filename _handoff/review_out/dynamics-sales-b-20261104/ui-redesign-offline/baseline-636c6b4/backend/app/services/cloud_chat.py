"""Explicit free chat: only the current message, no CRM, retrieval or history."""
import time
from app.providers.base import ModelServiceError
from app.providers.gemini import GeminiProvider
from app.providers.gemini_egress import recorded_budget,current_message_scope
from app.services.cloud_connection import CloudConnectionStore


def answer(settings,principal,question,model,request_id,cancel_event=None):
    value=CloudConnectionStore(settings).read(principal)
    if not value or not value['enabled']:
        raise ModelServiceError('CLOUD_NOT_ENABLED','اتصال Gemini را ابتدا در تنظیمات ذخیره و فعال کنید.',409)
    if model!=value['model']:
        raise ModelServiceError('CLOUD_MODEL_CHANGED','مدل درخواست با اتصال ذخیره‌شده یکسان نیست؛ مدل فعال را دوباره انتخاب کنید.',409)
    if not isinstance(question,str) or not question.strip():
        raise ModelServiceError('CLOUD_MESSAGE_EMPTY','پیام خالی قابل ارسال نیست.',400)
    # Request-scoped copy; never mutate global settings or the local model.
    selected=settings.model_copy(update={'gemini_api_key':value['api_key'],'gemini_model':value['model'],
        'gemini_base_url':'','gemini_experimental_enabled':True,'gemini_synthetic_fixture':False})
    provider=GeminiProvider(selected)
    with recorded_budget() as budget:
        with current_message_scope(selected,question,budget=budget,
                deadline=time.monotonic()+min(25,settings.stream_buffer_timeout_seconds),
                request_id=request_id,cancel_event=cancel_event):
            try:
                return provider.generate(question,max_tokens=settings.default_max_tokens,stage='free_chat')
            except ModelServiceError as exc:
                # Upstream credential failure is not expiry of the panel user's
                # session. Keep the safe model error, not a false login failure.
                if exc.code in ('GEMINI_AUTH_FAILED','GEMINI_ACCESS_DENIED'):
                    raise ModelServiceError(exc.code,str(exc),502) from None
                raise
