"""Local-owner egress: fixed public questions and a process-local call ceiling.

SQL/result-based repair prompts are outside P3's question/schema-only payload.
The normal agent's repair budget/validation are unchanged for other entrypoints.
"""
from threading import Lock
from app.providers.base import ModelServiceError
from app.sql_agent.owner_scope import PUBLIC_SQL_QUESTIONS


class OwnerProviderFactory:
    def __init__(self, settings, profile, *, factory=None, max_calls=5):
        if factory is None:
            from app.providers.factory import ProviderFactory
            factory=ProviderFactory(settings)
        self.factory=factory
        self.profile=dict(profile)
        self.max_calls=max_calls
        self._lock=Lock()
        self.calls=0
        self.blocked=0

    def metrics(self):
        with self._lock:return {'provider_calls':self.calls,'payload_policy_checks':self.calls,'blocked_payloads':self.blocked,'provider_call_limit':self.max_calls}

    def create_from_profile(self, profile):
        if dict(profile)!=self.profile:
            raise ModelServiceError('PROFILE_CHANGED','پروفایل تأییدشده تغییر کرده است؛ اجرا متوقف شد.')
        delegate=self.factory.create_from_profile(profile)
        policy=self
        class Guarded:
            name=getattr(delegate,'name','custom')
            model=getattr(delegate,'model',profile['model'])
            def generate(self,prompt,**kwargs):
                allowed={'system','max_tokens','json_mode','timeout_seconds'}
                if (prompt not in PUBLIC_SQL_QUESTIONS or set(kwargs)-allowed
                        or kwargs.get('json_mode') is not True or not isinstance(kwargs.get('system'),str)):
                    with policy._lock:policy.blocked+=1
                    raise ModelServiceError('LOCAL_PAYLOAD_BLOCKED','این payload یا repair در مجوز سؤال عمومی و schema نیست؛ به مدل ارسال نشد.')
                with policy._lock:
                    if policy.calls>=policy.max_calls:
                        raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف فراخوانی مدل این اجرای محلی تمام شد.')
                    policy.calls+=1
                return delegate.generate(prompt,**kwargs)
        return Guarded()
