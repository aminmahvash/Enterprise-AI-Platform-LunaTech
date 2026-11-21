"""Closed Gemini egress; only exact server-approved synthetic texts may leave."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from pathlib import Path
import json
import os
import sys
import time
from app.providers.base import ModelServiceError


class AttemptBudget:
    def __init__(self, limit=20, used=0):
        if type(limit) is not int or not 0 < limit <= 20 or type(used) is not int or not 0 <= used <= limit:
            raise ValueError('Invalid external request budget')
        self.limit, self.used, self.records = limit, used, []
        self._lock = Lock()

    def reserve(self, stage, model):
        with self._lock:
            if self.used >= self.limit:
                raise ModelServiceError('GEMINI_BUDGET_EXHAUSTED', 'سقف درخواست آزمایشی Gemini تمام شده است.', 429)
            self.used += 1
            record = {'attempt':self.used,'stage':stage,'provider':'gemini','model':model}
            self.records.append(record)
            return record


MISSION_LEDGER_PATH = Path(__file__).resolve().parents[3] / 'data/review_backups/gemini-20261020/external-budget.json'
SYNTHETIC_PROBE_TEXT = 'Reply with exactly OK.'


@contextmanager
def recorded_budget(path=None):
    """One explicit probe at a time, across CLI and web, without resetting budget."""
    path = Path(path or MISSION_LEDGER_PATH)
    lock_path, temporary = path.with_suffix('.lock'), path.with_suffix('.tmp')
    try:
        lock = lock_path.open('x')
    except OSError:
        raise ModelServiceError('GEMINI_PROBE_BUSY','آزمون دیگری فعال است یا ledger در دسترس نیست.',409) from None
    try:
        try:
            state=json.loads(path.read_text(encoding='utf-8'))
            attempts=state['attempts']; used=state['used']; docs=state['documentation_requests']
            valid=(state['limit']==20 and type(used) is int and 0<=used<=20
                    and type(docs) is int and docs>=0 and isinstance(attempts,list)
                    and docs+len(attempts)==used
                    and all(isinstance(a,dict) and type(a.get('attempt')) is int and 0<a['attempt']<=used for a in attempts)
                    and len({a['attempt'] for a in attempts})==len(attempts))
            if not valid: raise ValueError('Invalid ledger')
        except (OSError,ValueError,KeyError,TypeError):
            raise ModelServiceError('GEMINI_LEDGER_INVALID','ledger معتبر در دسترس نیست؛ بودجه بازنشانی نشد.',503) from None

        class RecordedBudget(AttemptBudget):
            def save(self):
                owned=False
                try:
                    with temporary.open('x',encoding='utf-8') as stream:
                        owned=True
                        json.dump({**state,'used':self.used,'attempts':attempts+self.records},stream,indent=2)
                    os.replace(temporary,path)
                except OSError:
                    if owned:
                        try: temporary.unlink(missing_ok=True)
                        except OSError: pass
                    raise ModelServiceError('GEMINI_LEDGER_WRITE_FAILED','ثبت بودجهٔ آزمون ممکن نیست.',503) from None
            def reserve(self,stage,model):
                record=super().reserve(stage,model)
                self.save()  # Failure here prevents the external request.
                return record

        budget=RecordedBudget(limit=20,used=used)
        try: yield budget
        finally:
            if budget.records:
                primary=sys.exc_info()[0] is not None
                try: budget.save()
                except ModelServiceError:
                    if not primary: raise
    finally:
        primary=sys.exc_info()[0] is not None
        try:
            lock.close()
            lock_path.unlink(missing_ok=True)
        except OSError:
            if not primary:
                raise ModelServiceError('GEMINI_LEDGER_CLEANUP_FAILED','پایان آزمون و آزادسازی ledger تأیید نشد.',503) from None


@dataclass(frozen=True)
class SyntheticScope:
    settings_identity: object
    approved_hashes: frozenset[str]
    deadline: float
    budget: AttemptBudget
    request_id: str
    cancel_event: object = None


@dataclass(frozen=True)
class CurrentMessageScope(SyntheticScope):
    """Server-approved current message; no approval for system/history/rows."""


_scope = ContextVar('gemini_synthetic_egress', default=None)


@contextmanager
def current_message_scope(settings,text,*,budget,deadline,request_id='',cancel_event=None):
    value=CurrentMessageScope(settings,frozenset((sha256(text.encode()).hexdigest(),)),
                              deadline,budget,request_id,cancel_event)
    token=_scope.set(value)
    try: yield value
    finally: _scope.reset(token)


@contextmanager
def synthetic_scope(settings, texts, *, budget, deadline, request_id='', cancel_event=None):
    if (getattr(settings,'environment','production') not in ('development','test')
            or getattr(settings,'gemini_synthetic_fixture',False) is not True):
        raise ModelServiceError('GEMINI_FIXTURE_FORBIDDEN', 'fixture خارجی فقط در محیط آزمایشی صریح مجاز است.', 403)
    value = SyntheticScope(settings,frozenset(sha256(t.encode()).hexdigest() for t in texts),deadline,budget,request_id,cancel_event)
    token = _scope.set(value)
    try: yield value
    finally: _scope.reset(token)


def authorize(settings, texts):
    value = _scope.get()
    if (value is None or value.settings_identity is not settings or
            (not isinstance(value,CurrentMessageScope) and
             (settings.environment not in ('development','test') or not settings.gemini_synthetic_fixture))):
        raise ModelServiceError('GEMINI_DATA_EGRESS_DENIED','ارسال دادهٔ برنامه و CRM به Gemini مجاز نیست؛ فقط fixture مصنوعی سمت سرور قابل استفاده است.',403)
    if any(sha256(t.encode()).hexdigest() not in value.approved_hashes for t in texts):
        raise ModelServiceError('GEMINI_DATA_EGRESS_DENIED','محتوای این درخواست در fixture مصنوعی تأیید نشده است.',403)
    if value.cancel_event is not None and value.cancel_event.is_set():
        raise ModelServiceError('GEMINI_CANCELLED','درخواست لغو شد.',409)
    if time.monotonic() >= value.deadline:
        raise ModelServiceError('GEMINI_DEADLINE','مهلت درخواست آزمایشی پایان یافت.',504)
    return value
