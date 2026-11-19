"""Durable owner SQL submission quota, independent of query/result contents.

Production state uses existing Windows DPAPI and a protected owner directory.
Every native execute is reserved before dispatch. No SQL, parameters or secrets
are persisted. The injectable codec is solely an I/O seam for offline tests.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import threading

CATEGORIES = ('preflight', 'metadata', 'lookup', 'product', 'reference')
# Legacy enrollments retain their exact issued ceiling. Only a fresh reviewed
# enrollment may select the owner-approved acceptance policy.
LEGACY_LIMITS = dict(automatic=50, owner=10, total=60)
ENROLLMENT_LIMITS = dict(automatic=150, owner=50, total=200)
_CATEGORY = ContextVar('owner_sql_category', default='product')
_LOCKS = {}
_LOCKS_GATE = threading.Lock()


class SqlBudgetDenied(PermissionError):
    pass


def approved_limits(value):
    if (not isinstance(value, dict) or set(value) != {'automatic', 'owner', 'total'}
            or any(type(n) is not int for n in value.values())
            or value not in (LEGACY_LIMITS, ENROLLMENT_LIMITS)):
        raise SqlBudgetDenied('SQL_BUDGET_POLICY_UNSUPPORTED')
    return dict(value)


@contextmanager
def sql_category(category):
    if category not in CATEGORIES:
        raise ValueError('INVALID_SQL_CATEGORY')
    token = _CATEGORY.set(category)
    try:
        yield
    finally:
        _CATEGORY.reset(token)


def dpapi(value, *, decrypt=False):
    from app.services.cloud_connection import _crypt
    return _crypt(value, decrypt=decrypt)


class BudgetStore:
    def __init__(self, path, *, codec=dpapi):
        self.path = Path(path)
        self.codec = codec
        with _LOCKS_GATE:
            self.lock = _LOCKS.setdefault(str(self.path.resolve()), threading.RLock())

    @contextmanager
    def transaction(self):
        # Directory creation/ACL belongs to official enrollment, never a read.
        if not self.path.parent.is_dir():
            raise SqlBudgetDenied('SQL_BUDGET_UNAVAILABLE')
        with self.lock:
            with self.path.with_suffix('.lock').open('a+b') as handle:
                if handle.tell() == 0:
                    handle.write(b'0'); handle.flush()
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    handle.seek(0)
                    if os.name == 'nt':
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def read(self):
        try:
            return json.loads(self.codec(self.path.read_bytes(), decrypt=True))
        except Exception:
            raise SqlBudgetDenied('SQL_BUDGET_UNAVAILABLE') from None

    def write(self, value):
        temporary = self.path.with_name('budget-' + secrets.token_hex(12) + '.tmp')
        try:
            payload = self.codec(json.dumps(value, sort_keys=True).encode())
            with temporary.open('xb') as handle:
                handle.write(payload); handle.flush(); os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except Exception:
            # A failed reservation is never followed by SQL. Preserve artifacts.
            raise SqlBudgetDenied('SQL_BUDGET_WRITE_FAILED') from None


class SqlBudget:
    def __init__(self, store, enrollment_id, scope_hash, *, clock=None, scope_check=None, limits=None, continuous=False):
        self.store, self.enrollment_id, self.scope_hash = store, enrollment_id, scope_hash
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.scope_check = scope_check or (lambda: scope_hash)
        self.continuous = continuous is True
        self.limits = None if self.continuous else approved_limits(LEGACY_LIMITS if limits is None else limits)

    def initialize_continuous(self, start, *, create=False):
        """A new counter, never a migration or reset of a dated pilot ledger."""
        if not self.continuous or start.tzinfo is None:
            raise SqlBudgetDenied('INVALID_AUTHORIZATION_MODE')
        with self.store.transaction():
            if self.store.path.exists():
                self._checked(self.store.read()); return
            if not create:raise SqlBudgetDenied('SQL_BUDGET_UNAVAILABLE')
            self.store.write(dict(version=2, enrollment_id=self.enrollment_id, scope_hash=self.scope_hash,
                start=start.isoformat(), end=None, phase='preflight', limits=None, automatic=0, owner=0,
                attempts={key:0 for key in CATEGORIES}, failed_ids=[]))

    def initialize(self, start, end, *, create=False):
        if start.tzinfo is None or end.tzinfo is None or not start < end or (end-start).total_seconds() > 14400:
            raise SqlBudgetDenied('INVALID_AUTHORIZATION_WINDOW')
        with self.store.transaction():
            if self.store.path.exists():
                self._checked(self.store.read())  # Retry must retain all attempts.
                return
            if not create:raise SqlBudgetDenied('SQL_BUDGET_UNAVAILABLE')
            self.store.write(dict(version=1, enrollment_id=self.enrollment_id, scope_hash=self.scope_hash,
                start=start.isoformat(), end=end.isoformat(), phase='preflight',
                limits=dict(self.limits), automatic=0, owner=0,
                attempts={key:0 for key in CATEGORIES}, failed_ids=[]))

    def _checked(self, state):
        if self.continuous:
            return self._checked_continuous(state)
        try:
            if (set(state) != {'version','enrollment_id','scope_hash','start','end','phase','limits',
                             'automatic','owner','attempts','failed_ids'} or state['version'] != 1 or
                    state['enrollment_id'] != self.enrollment_id or state['scope_hash'] != self.scope_hash or
                    self.scope_check() != self.scope_hash or
                    state['limits'] != self.limits or
                    state['phase'] not in ('preflight','automatic','owner') or
                    set(state['attempts']) != set(CATEGORIES)):
                raise ValueError()
            start, end = datetime.fromisoformat(state['start']), datetime.fromisoformat(state['end'])
            if start.tzinfo is None or end.tzinfo is None or not 0 < (end-start).total_seconds() <= 14400:
                raise ValueError()
            counts = [state['automatic'],state['owner'],*state['attempts'].values()]
            total = state['automatic'] + state['owner']
            if (any(type(n) is not int or n < 0 for n in counts) or state['automatic'] > self.limits['automatic'] or
                    state['owner'] > self.limits['owner'] or total > self.limits['total'] or sum(state['attempts'].values()) != total or
                    not isinstance(state['failed_ids'],list) or len(set(state['failed_ids'])) != len(state['failed_ids']) or
                    any(type(n) is not int or not 1 <= n <= total for n in state['failed_ids'])):
                raise ValueError()
            if not start <= self.clock() < end:
                raise SqlBudgetDenied('AUTHORIZATION_EXPIRED')
        except SqlBudgetDenied:
            raise
        except Exception:
            raise SqlBudgetDenied('SQL_BUDGET_INVALID_OR_SCOPE_CHANGED') from None
        return state

    def _checked_continuous(self, state):
        try:
            if (set(state) != {'version','enrollment_id','scope_hash','start','end','phase','limits',
                              'automatic','owner','attempts','failed_ids'} or state['version'] != 2 or
                    state['enrollment_id'] != self.enrollment_id or state['scope_hash'] != self.scope_hash or
                    self.scope_check() != self.scope_hash or state['end'] is not None or state['limits'] is not None or
                    state['phase'] not in ('preflight','continuous') or state['owner'] != 0 or
                    set(state['attempts']) != set(CATEGORIES)):
                raise ValueError()
            start = datetime.fromisoformat(state['start'])
            total = state['automatic']
            if (start.tzinfo is None or start > self.clock() or
                    any(type(n) is not int or n < 0 for n in [total,state['owner'],*state['attempts'].values()]) or
                    sum(state['attempts'].values()) != total or not isinstance(state['failed_ids'], list) or
                    len(set(state['failed_ids'])) != len(state['failed_ids']) or
                    any(type(n) is not int or not 1 <= n <= total for n in state['failed_ids'])):
                raise ValueError()
        except SqlBudgetDenied:raise
        except Exception:raise SqlBudgetDenied('SQL_BUDGET_INVALID_OR_SCOPE_CHANGED') from None
        return state

    def inspect(self):
        with self.store.transaction():
            state = self._checked(self.store.read())
            return dict(state)

    def activate(self):
        with self.store.transaction():
            state = self._checked(self.store.read())
            if state['phase'] != 'preflight':
                raise SqlBudgetDenied('ENROLLMENT_NOT_PENDING')
            state['phase'] = 'continuous' if self.continuous else 'automatic'; self.store.write(state)

    def claim_owner(self):
        if self.continuous:raise SqlBudgetDenied('OWNER_HANDOFF_NOT_APPLICABLE')
        with self.store.transaction():
            state = self._checked(self.store.read())
            if state['phase'] != 'automatic':
                raise SqlBudgetDenied('OWNER_HANDOFF_UNAVAILABLE')
            state['phase'] = 'owner'; self.store.write(state)

    def reserve(self, *, actor='runtime', category=None):
        category = category or _CATEGORY.get()
        if category not in CATEGORIES or actor not in ('runtime','automatic','owner','preflight'):
            raise SqlBudgetDenied('INVALID_SQL_BUDGET_USE')
        with self.store.transaction():
            state = self._checked(self.store.read())
            phase = state['phase']
            if self.continuous and phase == 'continuous':
                if actor not in ('runtime','automatic'):
                    raise SqlBudgetDenied('INVALID_SQL_BUDGET_USE')
                state['automatic'] += 1; state['attempts'][category] += 1
                ticket = state['automatic']; self.store.write(state); return ticket
            if phase == 'preflight':
                if actor != 'preflight' or category != 'preflight':
                    raise SqlBudgetDenied('PREFLIGHT_ONLY')
                charged = 'automatic'
            else:
                charged = phase if actor == 'runtime' else actor
                if charged != phase:
                    raise SqlBudgetDenied('SQL_BUDGET_ACTOR_BLOCKED')
            if not self.continuous and (state[charged] >= state['limits'][charged] or state['automatic'] + state['owner'] >= state['limits']['total']):
                raise SqlBudgetDenied('SQL_BUDGET_EXHAUSTED')
            state[charged] += 1; state['attempts'][category] += 1
            ticket = state['automatic'] + state['owner']
            self.store.write(state)
            return ticket

    def failed(self, ticket):
        with self.store.transaction():
            # Deadline may have elapsed after the submitted command. Failure
            # telemetry must never allow another send or reset any attempts.
            state = self.store.read()
            if state.get('enrollment_id') != self.enrollment_id or type(ticket) is not int:
                raise SqlBudgetDenied('SQL_BUDGET_INVALID')
            if ticket not in state['failed_ids']:
                state['failed_ids'].append(ticket); self.store.write(state)


_NATIVE_TIMEOUT = ContextVar("owner_reader_native_timeout", default=15)


@contextmanager
def native_timeout_limit(seconds):
    if type(seconds) is not int or not 1 <= seconds <= 15:
        raise SqlBudgetDenied('SQL_TIMEOUT_OUTSIDE_APPROVAL')
    token = _NATIVE_TIMEOUT.set(seconds)
    try:
        yield
    finally:
        _NATIVE_TIMEOUT.reset(token)


class BudgetConnection:
    def __init__(self, native, budget, *, actor='runtime'):
        self.native, self.budget, self.actor = native, budget, actor
        self.healthy = True

    @property
    def timeout(self): return self.native.timeout

    @timeout.setter
    def timeout(self, value):
        if type(value) is not int or not 1 <= value <= 15:
            raise SqlBudgetDenied('SQL_TIMEOUT_OUTSIDE_APPROVAL')
        self.native.timeout = value

    def cursor(self):
        self.timeout = _NATIVE_TIMEOUT.get()
        return BudgetCursor(self, self.native.cursor())

    def close(self): self.native.close()

    def __getattr__(self, name):
        if name in ('execute','executemany'):
            raise SqlBudgetDenied('USE_BUDGETED_CURSOR')
        return getattr(self.native, name)


class BudgetCursor:
    def __init__(self, connection, native):
        self.connection, self.native = connection, native
        self.ticket=None

    def execute(self, sql, *params):
        self.connection.timeout = _NATIVE_TIMEOUT.get()
        from app.sql_agent.trace import before_native_send,native_send
        before_native_send()
        ticket = self.connection.budget.reserve(actor=self.connection.actor)
        self.ticket=ticket
        try:
            native_send(sql,params)
            self.native.execute(sql, *params)
        except Exception:
            self.connection.healthy = False
            self.connection.budget.failed(ticket)
            raise
        return self

    def _fetch(self,name,*args):
        try:return getattr(self.native,name)(*args)
        except Exception:
            self.connection.healthy=False
            if self.ticket is not None:self.connection.budget.failed(self.ticket)
            raise

    def fetchone(self):return self._fetch('fetchone')
    def fetchmany(self,*args):return self._fetch('fetchmany',*args)
    def fetchall(self):return self._fetch('fetchall')

    def executemany(self, *args, **kwargs):
        raise SqlBudgetDenied('SQL_BATCH_DISPATCH_NOT_APPROVED')

    def __getattr__(self, name): return getattr(self.native, name)
