"""Read-only SQL execution for the Text-to-SQL agent.

Delegates to the project's existing, shared :class:`app.sql.client.SqlClient`
(``ApplicationIntent=ReadOnly`` + the ``validate_select`` guard baked into
every ``exec_readonly`` call -- see :mod:`app.sql.client`). This module adds
nothing beyond bounding rows/timeout and shaping the result/error for the
agent's repair loop; it never opens its own connection and never bypasses the
shared client's read-only guard.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.sql.client import SqlClient, SqlAgentReadOnlyClient

# Kept short and free of connection details (host/user/password never appear
# here) so it is always safe to feed straight into the repair-loop prompt.
_MAX_ERROR_CHARS = 500


@dataclass
class ExecutionResult:
    ok: bool
    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool
    error: str
    elapsed_ms: int
    error_category: str = ''


class SqlExecutor:
    """Thin, bounded wrapper around :class:`SqlClient` for the agent."""

    def __init__(self, settings: Settings | None = None, client: SqlClient | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def _sql(self) -> SqlClient:
        if self._client is None:
            self._client = SqlAgentReadOnlyClient(self._settings)
        return self._client

    def execute(self, sql: str, params: list[Any] | None = None) -> ExecutionResult:
        """Run one validated, read-only SELECT with the agent's bounds.

        Never raises: any driver/server error is captured and returned as a
        short, secret-free string in :attr:`ExecutionResult.error` so the
        caller can feed it straight into the one-shot repair prompt.
        """
        started = time.perf_counter()
        try:
            result = self._sql().exec_readonly(
                sql,
                params=params,
                max_rows=self._settings.sql_agent_max_rows,
                timeout=self._settings.sql_agent_timeout,
            )
        except Exception as exc:  # noqa: BLE001 - controlled SQL error, fed to repair prompt
            from app.sql_agent.failure_category import exception_category
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ExecutionResult(
                ok=False,
                columns=[],
                rows=[],
                truncated=False,
                error=_redact(str(exc)),
                elapsed_ms=elapsed_ms,
                error_category=exception_category(exc,'sql'),
            )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return ExecutionResult(
            ok=True,
            columns=result.get("columns", []),
            rows=result.get("rows", []),
            truncated=bool(result.get("truncated")),
            error="",
            elapsed_ms=elapsed_ms,
        )


def _redact(message: str) -> str:
    return (message or "").strip()[:_MAX_ERROR_CHARS]


from app.services.incident_sql import IncidentSqlService, _COLUMN_CANDIDATES


class IncidentStatusClarification(ValueError):
    """An unverified status meaning is not an execution failure or a zero."""


class PreparedReadFailure(RuntimeError):
    def __init__(self, reason):
        self.reason=reason
        super().__init__('PREPARED_READ_'+reason.upper())


class PreparedReadCancelled(Exception):
    """Cooperative stop at a prepared read boundary, not a driver abort."""


class CatalogIncidentSqlService(IncidentSqlService):
    """Existing prepared builders, request-local catalog and SAME safe executor.

    No legacy schema discovery, connection, customer cache or admin client.
    Every prepared statement passes the SQL-agent validator and data grant.
    """
    def __init__(self, settings, snapshot, executor, request_id, *, cancel_event=None,
                 required_range=None, range_source=None):
        self._settings, self._snapshot = settings, snapshot
        self._executor, self._request_id = executor, request_id
        self._cancel_event = cancel_event
        self._required_range, self._range_source = required_range, range_source
        # Request-local only: never reuse metadata across connection environments,
        # entities, fields or languages. No credentials enter response metadata.
        self._label_cache = {}

    def record_option_labels(self, entity, column):
        from hashlib import sha256
        from app.sql_agent.formatter import approved_option_labels
        if entity != 'incident' or column not in ('StateCode', 'StatusCode'):
            return {}, None
        spec = self._snapshot.sources.get(entity, {})
        language = spec.get('option_values', {}).get('StateCode', {})
        lang_id = language.get('language_id')
        if language.get('status') != 'observed_metadata_unambiguous' or type(lang_id) is not int:
            return {}, None
        environment = sha256(str(getattr(self._settings, 'sql_agent_readonly_dsn', '')).encode()).digest()
        key = (environment, self._snapshot.catalog_version, entity, column, lang_id)
        if key not in self._label_cache:
            labels = approved_option_labels(spec, column)
            info = spec.get('option_values', {}).get(column, {})
            if not labels or info.get('language_id') != lang_id:
                labels, _ = self._incident_status_labels(column)
            self._label_cache[key] = (labels, lang_id)
        return self._label_cache[key]

    def _check_cancelled(self):
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise PreparedReadCancelled()

    def _sql(self):
        raise RuntimeError('Legacy SQL client is unavailable in the catalog-bound path.')

    def _mapping(self, table=None):
        from app.sql_agent.catalog import CatalogConfigError
        key = table or 'incident'
        spec = self._snapshot.sources.get(key)
        if spec is None:
            raise CatalogConfigError('این داده در این نصب فعال نیست.')
        actual = {c.lower(): c for c in spec['columns']}
        mapping = {}
        for role, candidates in _COLUMN_CANDIDATES.items():
            for candidate in candidates:
                if candidate.lower() in actual:
                    mapping[role] = actual[candidate.lower()]
                    break
        name = self._qi(spec['physical_name'])
        if spec.get('schema'): name = self._qi(spec['schema']) + '.' + name
        return key, name, mapping

    def _optionset_labels(self, codes, optionset_name, object_fallback):
        spec = self._snapshot.sources.get(object_fallback, {})
        values = spec.get('option_values', {}).get('StatusCode', {}).get('values', ())
        return {str(v['value']): v['label'] for v in values if str(v['value']) in {str(c) for c in codes}}

    def _incident_status_contract(self, dimension):
        from app.sql_agent.catalog import CatalogConfigError
        spec = self._snapshot.sources.get('incident', {})
        column = {'state': 'StateCode', 'reason': 'StatusCode'}.get(dimension)
        if dimension == 'default':
            column = spec.get('crm_semantics', {}).get('grouping_columns', {}).get('وضعیت')
            if column != 'StateCode':
                column = None  # StatusCode requires an explicit reason/detail ask.
        if column not in ('StateCode', 'StatusCode') or column not in spec.get('columns', ()):
            raise IncidentStatusClarification('تعریف پیش‌فرض وضعیت در این نصب تأیید نشده است؛ وضعیت کلی تیکت‌ها را می‌خواهید یا دلیل و جزئیات وضعیت؟')
        _, qualified, columns = self._mapping('incident')
        identifier = spec.get('id_column')
        if (not identifier or columns.get('incident_id') != identifier or
                spec.get('column_metadata', {}).get(identifier, {}).get('is_nullable') is not False):
            raise CatalogConfigError('قرارداد ستون شناسهٔ غیرNULL برای شمارش تأیید نشده است.')
        return column, qualified, columns

    def _incident_status_labels(self, column):
        """Bound, one-language metadata read; never JOIN labels into counts.

        The language and entity code travel with the same immutable source
        snapshot as the aggregate. Conflicting labels remain unmapped.
        """
        from app.sql_agent.catalog import CatalogConfigError
        spec = self._snapshot.sources['incident']
        language = spec.get('option_values', {}).get('StateCode', {})
        lang_id = language.get('language_id')
        if language.get('status') != 'observed_metadata_unambiguous' or type(lang_id) is not int:
            raise IncidentStatusClarification('زبان تأییدشدهٔ برچسب‌های وضعیت موجود نیست؛ شمارش وضعیت اجرا نشد.')
        object_code = self._snapshot.entity_codes.get('incident')
        metadata = self._snapshot.sources.get('stringmap', {})
        required = {'StringMapId', 'ObjectTypeCode', 'AttributeName', 'AttributeValue', 'Value', 'LangId'}
        if type(object_code) is not int or not required <= set(metadata.get('columns', ())):
            raise CatalogConfigError('منبع مجاز نگاشت وضعیت در این نصب کامل نیست.')
        if metadata.get('column_metadata', {}).get('StringMapId', {}).get('is_nullable') is not False:
            raise CatalogConfigError('قرارداد شناسهٔ نگاشت وضعیت تأیید نشده است.')
        _, qualified, _ = self._mapping('stringmap')
        bound = self._settings.sql_agent_max_rows
        rows, meta = self._execute(
            f'SELECT TOP {bound} [AttributeValue] AS [status_code], [Value] AS [label], '
            f'COUNT_BIG([StringMapId]) OVER () AS [mapping_rows] FROM {qualified} '
            'WHERE [ObjectTypeCode] = ? AND [AttributeName] = ? AND [LangId] = ? '
            'ORDER BY [AttributeValue], [Value]', [object_code, column.lower(), lang_id], 'stringmap', bound)
        if not isinstance(rows, list) or meta.get('truncated'):
            raise ValueError('نتیجهٔ نگاشت وضعیت کامل نیست.')
        labels = {}
        for row in rows:
            if (not isinstance(row, dict) or type(row.get('status_code')) is not int or
                    type(row.get('mapping_rows')) is not int or row['mapping_rows'] != len(rows) or
                    row.get('label') is not None and not isinstance(row['label'], str)):
                raise ValueError('نتیجهٔ نگاشت وضعیت معتبر نیست.')
            label = (row.get('label') or '').strip()
            labels.setdefault(row['status_code'], set()).add(label)
        return {code: next(iter(values)) for code, values in labels.items()
                if len(values) == 1 and '' not in values}, lang_id

    @staticmethod
    def _status_count(rows, meta):
        if (not isinstance(meta, dict) or meta.get('query_executed') is not True or meta.get('truncated') or
                not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict) or
                type(rows[0].get('total_count')) is not int or rows[0]['total_count'] < 0):
            raise ValueError('نتیجهٔ شمارش معتبر دریافت نشد.')
        return rows[0]['total_count']

    def incident_status_summary(self, start_date=None, end_date=None, *, dimension='default'):
        column, qualified, columns = self._incident_status_contract(dimension)
        labels, lang_id = self._incident_status_labels(column)
        where, params = self._where_range(columns, start_date, end_date)
        rows, meta = self._execute(
            f'SELECT {self._qi(column)} AS [status_code], '
            f'COUNT_BIG({self._qi(columns["incident_id"])}) AS [total_count] FROM {qualified}{where} '
            f'GROUP BY {self._qi(column)} ORDER BY {self._qi(column)}', params, 'incident', self._settings.sql_agent_max_rows)
        if not isinstance(rows, list) or meta.get('truncated'):
            raise ValueError('نتیجهٔ تفکیک وضعیت کامل نیست.')
        seen, result = set(), []
        for row in rows:
            if (not isinstance(row, dict) or 'status_code' not in row or
                    row['status_code'] is not None and type(row['status_code']) is not int or
                    row['status_code'] in seen or type(row.get('total_count')) is not int or row['total_count'] < 0):
                raise ValueError('نتیجهٔ تفکیک وضعیت معتبر نیست.')
            code = row['status_code']
            seen.add(code)
            label = labels.get(code) or ('برچسب فارسی معتبر موجود نیست' if code is not None else 'کد وضعیت ثبت نشده')
            result.append({'وضعیت': label, 'کد وضعیت': code, 'تعداد تیکت': row['total_count']})
        total, total_meta = self.count_incidents(start_date, end_date)
        if not total_meta.get('query_executed') or sum(r['تعداد تیکت'] for r in result) != total:
            raise ValueError('جمع گروه‌ها با شمارش هم‌دامنه سازگار نیست؛ تغییر هم‌زمان داده نیز ممکن است.')
        return result, {**meta, 'status_column': column, 'label_language_id': lang_id,
                        'total_count': total, 'group_sum_verified': True, 'data_reads': 3,
                        'unmapped_groups': sum(r['status_code'] not in labels for r in rows)}

    def count_active_incidents(self, start_date=None, end_date=None):
        from app.services.question_router import _norm
        column, qualified, columns = self._incident_status_contract('state')
        labels, lang_id = self._incident_status_labels(column)
        active = [code for code, label in labels.items() if _norm(label) == 'فعال']
        if len(active) != 1:
            raise IncidentStatusClarification('برچسب فارسی «فعال» به یک کد وضعیت کلی معتبر و یکتا نگاشت نشد؛ کد حدس زده نشد و شمارش اجرا نشد.')
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        rows, meta = self._execute(
            f'SELECT COUNT_BIG({self._qi(columns["incident_id"])}) AS [total_count] FROM {qualified} '
            f'WHERE {self._qi(column)} = ?{date_clause}', [active[0], *date_params], 'incident', 1)
        return self._status_count(rows, meta), {**meta, 'status_column': column, 'active_status_code': active[0],
                                               'label_language_id': lang_id, 'data_reads': 2}

    def count_open_incidents(self, start_date=None, end_date=None):
        from app.sql_agent.pilot_contracts import incident_open_code
        state=incident_open_code(self._snapshot)
        _,qualified,columns=self._incident_status_contract('state')
        clause,params=self._date_clause(columns,start_date,end_date)
        rows,meta=self._execute(f'SELECT COUNT_BIG({self._qi(columns["incident_id"])}) AS [total_count] '
            f'FROM {qualified} WHERE [StateCode] = ?'+clause,[state,*params],'incident',1)
        return self._status_count(rows,meta),{**meta,'open_status_code':state,'data_reads':1}

    def list_open_incidents(self, limit=10, start_date=None, end_date=None):
        from app.sql_agent.pilot_contracts import incident_open_code
        state=incident_open_code(self._snapshot)
        _,qualified,columns=self._mapping('incident')
        clause,params=self._date_clause(columns,start_date,end_date)
        limit=min(int(limit),self._settings.sql_agent_max_rows)
        rows,meta=self._execute(f'SELECT TOP {limit} {self._select_list(columns)} FROM {qualified} '
            f'WHERE [StateCode] = ?'+clause+
            f' ORDER BY {self._qi(columns["created"])} DESC,{self._qi(columns["incident_id"])} DESC',
            [state,*params],'incident',limit)
        return rows,{**meta,'open_status_code':state,'data_reads':1}

    def incident_record(self, record_id, fields, *, ticket_number=None, detect_duplicate=False):
        """Existing record read by bound PK or exact business key; no owner JOIN.

        A business key admits two rows solely to detect ambiguity; the service
        must clarify instead of publishing either row when it is not unique.
        """
        from app.services.incident_sql import normalize_canonical_guid
        from app.sql_agent.catalog import CatalogConfigError
        spec = self._snapshot.sources.get('incident', {})
        record_id = normalize_canonical_guid(record_id)
        if not spec.get('id_column') or any(c not in spec['columns'] for c in fields):
            raise CatalogConfigError('ستون یا شناسهٔ مرجع در دامنهٔ فعال نیست.')
        key, value, bound = spec['id_column'], record_id, 1
        if detect_duplicate:
            if self._settings.sql_agent_max_rows<2:raise CatalogConfigError('سقف نتیجه برای تأیید یکتایی کافی نیست.')
            bound=2
        if ticket_number is not None:
            if ('TicketNumber' not in spec['columns'] or not isinstance(ticket_number,str)
                    or not 0 < len(ticket_number) <= 200 or self._settings.sql_agent_max_rows < 2):
                raise CatalogConfigError('شمارهٔ تیکت در دامنهٔ فعال معتبر نیست.')
            key, value, bound = 'TicketNumber', ticket_number, 2
        if not value:raise CatalogConfigError('شناسهٔ مرجع معتبر نیست.')
        _, qualified, _ = self._mapping('incident')
        projection = ', '.join(self._qi(c) for c in dict.fromkeys((spec['id_column'], key, *fields)))
        return self._execute(f'SELECT TOP {bound} {projection} FROM {qualified} WHERE {self._qi(key)} = ? '
                             f'ORDER BY {self._qi(spec["id_column"])}', [value], 'incident', bound)

    def latest_customer_incident(self, name, start_date=None, end_date=None):
        """Resolve both approved customer kinds before a bound latest read.

        Return a resolution outcome separately from execution errors. Disabled
        or incomplete relationships never authorize a name-only fallback.
        """
        resolved, details = self._resolve_customer_reference(name, require_created=True)
        if resolved is None:
            return [], details
        cid, ctype, canonical = resolved
        _, qualified, columns = self._mapping('incident')
        date_clause, date_params = self._date_clause(columns,start_date,end_date)
        sql = (f'SELECT TOP 1 {self._select_list(columns)} FROM {qualified} '
               f'WHERE {self._qi(columns["customer_id"])} = ? AND {self._qi(columns["customer_type"])} = ?'
               f'{date_clause} ORDER BY {self._qi(columns["created"])} DESC, {self._qi(columns["incident_id"])} DESC')
        rows, meta = self._execute(sql,[cid,ctype,*date_params],'incident',1)
        return rows, {**meta,**details,'context_customer':canonical,
                      'context_customer_id':cid,'context_customer_type':ctype}

    def _lookup_account_name(self, name):
        from app.sql_agent.catalog import CatalogConfigError
        from app.sql_agent.company_resolution import CANDIDATE_LIMIT, CHOICE_LIMIT, company_candidates_sql, rank_company_candidates
        from app.services.incident_sql import normalize_canonical_guid

        account = self._snapshot.sources.get('account', {})
        if not {'AccountId', 'Name'} <= set(account.get('columns', ())):
            raise CatalogConfigError('ستون‌های لازم برای شناسایی شرکت مجاز نیستند.')
        _, source, _ = self._mapping('account')
        limit = min(CANDIDATE_LIMIT, self._settings.sql_agent_max_rows)
        lookup = company_candidates_sql(source, str(name or ''), limit)
        if lookup is None:
            return None, {'resolution': 'customer_not_found'}
        rows, meta = self._execute(*lookup, 'account', limit)
        if len(rows) >= limit or meta.get('truncated'):
            return None, {'resolution': 'customer_ambiguous', 'has_more': True}
        matches = rank_company_candidates(str(name), [(row['AccountId'], row['Name']) for row in rows])
        if len(matches) != 1:
            return None, {'resolution': 'customer_ambiguous' if matches else 'customer_not_found',
                          'candidates': [{'name': label} for _, label in matches[:CHOICE_LIMIT]],
                          'has_more': len(matches) > CHOICE_LIMIT}
        key, label = matches[0]
        cid = normalize_canonical_guid(key)
        if not cid:
            raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
        return (cid, label), {'resolution': 'unique', 'lookup_count': 1}

    def _resolve_customer_reference(self, name, *, require_created=False, account_only=False):
        """Share the existing exact, two-kind resolver; no display-name fallback."""
        from app.sql_agent.catalog import CatalogConfigError
        from app.services.incident_sql import normalize_canonical_guid
        edges = [r for r in self._snapshot.relationships if r['from']=='incident'
                 and r['from_column']=='CustomerId' and r['to'] in ('account','contact')]
        if account_only:
            edges = [edge for edge in edges if edge['to']=='account']
        targets = {r['to'] for r in edges}
        if targets not in ({'account'}, {'account','contact'}) or len(edges)!=len(targets):
            return None, {'resolution':'customer_relationship_unverified'}
        if self._settings.sql_agent_max_rows < 2:
            return None, {'resolution':'customer_resolution_limit_unverified'}
        resolved_edges = []
        for edge in edges:
            target = self._snapshot.sources[edge['to']]
            label = {'account':'Name','contact':'FullName'}[edge['to']]
            poly = edge.get('polymorphic')
            if (not poly or poly.get('from_type_column')!='CustomerIdType'
                    or not str(poly.get('to_type_value','')).isdigit()
                    or edge['to_column'] != target.get('id_column') or label not in target['columns']):
                return None, {'resolution':'customer_relationship_unverified'}
            resolved_edges.append((edge,target,label,poly))
        _, qualified, columns = self._mapping('incident')
        required = ('customer_id','customer_type','incident_id') + (('created',) if require_created else ())
        if any(c not in columns for c in required):
            raise CatalogConfigError('ستون‌های لازم برای فیلتر دقیق مشتری فعال نیستند.')
        if account_only and getattr(self._settings, 'text2sql_enabled', False):
            match, details = self._lookup_account_name(name)
            return ((match[0], int(resolved_edges[0][3]['to_type_value']), match[1]) if match else None), details
        matches = []
        import re
        norm_name = str(name or '').translate(str.maketrans('يىك\\', 'ییکپ')).replace('‌', ' ').strip()
        stripped_prefix = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
        raw_variants = [name, norm_name, str(name or '').translate(str.maketrans('ییک\\', 'يىكپ'))]
        if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
            raw_variants.extend([stripped_prefix, stripped_prefix.translate(str.maketrans('ییک\\', 'يىكپ'))])
        variants = list(dict.fromkeys(raw_variants))
        for edge,target,label,poly in resolved_edges:
            _, qualified, _ = self._mapping(edge['to'])
            ph = ','.join('?' for _ in variants)
            rows, _ = self._execute(f'SELECT TOP 6 {self._qi(target["id_column"])} AS customer_id, '
                f'{self._qi(label)} AS name FROM {qualified} WHERE {self._qi(label)} IN ({ph}) ORDER BY {self._qi(target["id_column"])}',
                variants, edge['to'], 6)
            for row in rows:
                cid = normalize_canonical_guid(row.get('customer_id'))
                if not cid: raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
                if not any(m[0]==cid for m in matches):
                    matches.append((cid,int(poly['to_type_value']),row['name']))
        if not matches and len(norm_name) >= 3:
            search_candidates = [norm_name]
            if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
                search_candidates.append(stripped_prefix)
            for cand in search_candidates:
                if matches:
                    break
                escaped_name = cand.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]')
                for edge,target,label,poly in resolved_edges:
                    _, qualified, _ = self._mapping(edge['to'])
                    like_pat = f"%{escaped_name}%"
                    rows, _ = self._execute(f'SELECT TOP 6 {self._qi(target["id_column"])} AS customer_id, '
                        f'{self._qi(label)} AS name FROM {qualified} WHERE {self._qi(label)} LIKE ? ORDER BY {self._qi(target["id_column"])}',
                        [like_pat], edge['to'], 6)
                    for row in rows:
                        cid = normalize_canonical_guid(row.get('customer_id'))
                        if not cid: raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
                        if not any(m[0]==cid for m in matches):
                            matches.append((cid,int(poly['to_type_value']),row['name']))
            if not matches:
                from app.sql_agent.local_role_read import norm_compact
                target_compact = norm_compact(norm_name)
                for cand in search_candidates:
                    if matches:
                        break
                    if len(cand) >= 4 and ' ' not in cand:
                        escaped_chars = [c.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]') for c in cand]
                        spaced_pat = '%' + '%'.join(escaped_chars) + '%'
                        for edge,target,label,poly in resolved_edges:
                            _, qualified, _ = self._mapping(edge['to'])
                            rows, _ = self._execute(f'SELECT TOP 6 {self._qi(target["id_column"])} AS customer_id, '
                                f'{self._qi(label)} AS name FROM {qualified} WHERE {self._qi(label)} LIKE ? ORDER BY {self._qi(target["id_column"])}',
                                [spaced_pat], edge['to'], 6)
                            for row in rows:
                                if norm_compact(row.get('name')) == target_compact:
                                    cid = normalize_canonical_guid(row.get('customer_id'))
                                    if not cid: raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
                                    if not any(m[0]==cid for m in matches):
                                        matches.append((cid,int(poly['to_type_value']),row['name']))
        if len(matches) > 1:
            from app.sql_agent.local_role_read import norm_compact
            exact = [m for m in matches if norm_compact(m[2]) == norm_compact(norm_name)]
            if len(exact) == 1:
                matches = exact
        if len(matches)!=1:
            return None, {'resolution':'customer_ambiguous' if matches else 'customer_not_found',
                          'lookup_count':len(resolved_edges),
                          **({'candidates':[{'account_id':m[0],'name':m[2]} for m in matches[:5]],
                              'has_more':len(matches)>5}
                             if matches else {})}
        return matches[0], {'resolution':'unique','lookup_count':len(resolved_edges)}

    def count_customer_incidents(self, name, start_date=None, end_date=None, *, account_only=False, open_only=False, state_intent=None):
        from app.sql_agent.catalog import CatalogConfigError
        _, _, columns = self._mapping('incident')
        spec = self._snapshot.sources['incident']
        if (columns.get('incident_id') != spec.get('id_column') or
                spec.get('column_metadata', {}).get(columns.get('incident_id'), {}).get('is_nullable') is not False):
            raise CatalogConfigError('قرارداد ستون شناسهٔ غیرNULL برای شمارش تأیید نشده است.')
        from app.sql_agent.pilot_contracts import incident_open_code
        from app.sql_agent.incident_states import resolve
        state=resolve(self._snapshot.sources['incident'],{state_intent})[0] if state_intent else incident_open_code(self._snapshot) if open_only else None
        resolved, details = self._resolve_customer_reference(name,account_only=account_only)
        if resolved is None:
            return None, details
        cid, ctype, canonical = resolved
        _, qualified, columns = self._mapping('incident')
        date_clause, date_params = self._date_clause(columns,start_date,end_date)
        sql = (f'SELECT COUNT_BIG({self._qi(columns["incident_id"])}) AS [total_count] FROM {qualified} '
               f'WHERE {self._qi(columns["customer_id"])} = ? AND {self._qi(columns["customer_type"])} = ?'
               + (' AND [StateCode] = ?' if state is not None else '') + date_clause)
        try:
            rows, meta = self._execute(sql,[cid,ctype,*([state] if state is not None else []),*date_params],'incident',1)
            valid = (isinstance(meta,dict) and meta.get('query_executed') is True
                     and isinstance(rows,list) and len(rows)==1 and isinstance(rows[0],dict)
                     and type(rows[0].get('total_count')) is int and rows[0]['total_count']>=0)
        except (AttributeError,TypeError):
            valid = False
        if not valid:
            raise ValueError('نتیجهٔ شمارش معتبر دریافت نشد.')
        return rows[0]['total_count'], {**meta,**details,'context_customer':canonical,
                      'context_customer_id':cid,'context_customer_type':ctype}

    def list_customer_incidents(self, name, start_date=None, end_date=None, *, account_only=True, open_only=False, limit=10, state_intent=None):
        from app.sql_agent.pilot_contracts import incident_open_code
        from app.sql_agent.incident_states import resolve
        state=resolve(self._snapshot.sources['incident'],{state_intent})[0] if state_intent else incident_open_code(self._snapshot) if open_only else None
        resolved, details = self._resolve_customer_reference(name,require_created=True,account_only=account_only)
        if resolved is None:return [],details
        cid,ctype,canonical=resolved
        _,qualified,columns=self._mapping('incident')
        date_clause,date_params=self._date_clause(columns,start_date,end_date)
        limit=min(int(limit),self._settings.sql_agent_max_rows)
        sql=(f'SELECT TOP {limit} {self._select_list(columns)} FROM {qualified} '
             f'WHERE {self._qi(columns["customer_id"])} = ? AND {self._qi(columns["customer_type"])} = ?'
             + (' AND [StateCode] = ?' if state is not None else '') + date_clause +
             f' ORDER BY {self._qi(columns["created"])} DESC, {self._qi(columns["incident_id"])} DESC')
        rows,meta=self._execute(sql,[cid,ctype,*([state] if state is not None else []),*date_params],'incident',limit)
        return rows,{**meta,**details,'context_customer':canonical,'context_customer_id':cid,'context_customer_type':ctype}

    def _execute(self, sql, params, table, max_rows):
        from app.sql_agent.catalog import require_pilot_data_access
        from app.sql_agent.validator import validate_and_bound, SqlValidationError
        from app.sql_agent.trace import event, sql_shape, validation_rejected
        self._check_cancelled()
        require_pilot_data_access(self._snapshot)
        try:
            bounded = validate_and_bound(sql, snapshot=self._snapshot,
                max_rows=min(max_rows, self._settings.sql_agent_max_rows),
                max_length=self._settings.sql_agent_max_sql_length)
            if self._required_range:
                from sqlglot import parse_one, exp
                from app.sql_agent.semantic_request import validate_date_range
                tree = parse_one(bounded, read='tsql')
                target = self._snapshot.sources[self._range_source]['physical_name'].lower()
                if any(t.name.lower() == target for t in tree.find_all(exp.Table)):
                    validate_date_range(tree, 'CreatedOn', *self._required_range, parameters=params)
        except SqlValidationError as exc:
            validation_rejected(self._request_id, exc)
            raise
        event(self._request_id, 'sql_validation_passed', **sql_shape(bounded, self._snapshot))
        self._check_cancelled()
        from app.sql_agent.semantic_catalog import execute_authorized
        from app.sql_agent.sql_budget import sql_category
        with sql_category('lookup' if table in ('account','contact') else 'product'):
            result = execute_authorized(self._executor,self._snapshot,bounded,params,
                on_admit=lambda:(self._check_cancelled(),event(self._request_id,'sql_execution_started',**sql_shape(bounded,self._snapshot))))
        event(self._request_id, 'sql_execution_completed' if result.ok else 'sql_execution_failed', rows=len(result.rows))
        # An already-admitted driver call retains its existing timeout/cleanup.
        # Once it returns, cancellation wins before result parsing or any next read.
        self._check_cancelled()
        if not result.ok:
            raise PreparedReadFailure('timeout' if any(code in result.error.upper() for code in ('HYT00','HYT01','TIMEOUT')) else 'permission' if result.error_category=='permission_denied' or '42501' in result.error else 'execution') from None
        return result.rows, {'source_type':'prepared_sql', 'query_executed':True,
                            'table':table, 'row_count':len(result.rows), 'truncated':result.truncated}


    def get_latest_annotation_for_record(self, object_id: str, object_type_code: int):
        from app.services.incident_sql import normalize_canonical_guid
        from app.sql_agent.catalog import CatalogConfigError
        norm_id = normalize_canonical_guid(object_id)
        if not norm_id or type(object_type_code) is not int:
            raise CatalogConfigError("شناسهٔ رکورد یا نوع موجودیت برای استخراج یادداشت نامعتبر است.")
        spec = self._snapshot.sources.get("annotation", {})
        if not spec or not {"AnnotationId","Subject","NoteText","CreatedOn","IsDocument","ObjectId","ObjectTypeCode"} <= set(spec.get("columns", ())):
            raise CatalogConfigError("منبع یادداشت‌ها (annotation) در کاتالوگ فعال نیست.")
        _, qualified, _ = self._mapping("annotation")
        sql = (
            f"SELECT TOP 1 [AnnotationId], [Subject], [NoteText], [CreatedOn], [IsDocument] "
            f"FROM {qualified} "
            f"WHERE [ObjectId] = ? AND [ObjectTypeCode] = ? AND [CreatedOn] IS NOT NULL "
            f"ORDER BY [CreatedOn] DESC, [AnnotationId] DESC"
        )
        rows, meta = self._execute(sql, [norm_id, object_type_code], "annotation", 1)
        if not rows:
            return None, {**meta, "found": False}
        return rows[0], {**meta, "found": True}

    def get_ticket_annotations(self, ticket_no: str):
        from app.sql_agent.catalog import CatalogConfigError
        if not ticket_no or not isinstance(ticket_no, str):
            return [], {}
        _, q_inc, _ = self._mapping("incident")
        _, q_ann, _ = self._mapping("annotation")
        sql = (
            f"SELECT TOP 1 a.[AnnotationId], a.[Subject], a.[NoteText], a.[CreatedOn], a.[IsDocument] "
            f"FROM {q_ann} a "
            f"JOIN {q_inc} i ON a.[ObjectId] = i.[IncidentId] "
            f"WHERE i.[TicketNumber] = ? AND a.[ObjectTypeCode] = ? "
            f"ORDER BY a.[CreatedOn] DESC, a.[AnnotationId] DESC"
        )
        code=self._snapshot.entity_codes.get("incident")
        if type(code) is not int:raise CatalogConfigError("نوع تیکت در metadata تأیید نشده است.")
        rows, meta = self._execute(sql, [ticket_no.strip(), code], "annotation", 1)
        notes = [str(r.get("NoteText") or "").strip() for r in rows]
        return notes, {**meta, "annotation_count": len(notes)}
