"""Bounded, catalog-backed request semantics shared by dispatch and SQL checks.

This module grants no source or relationship. Unknown business meanings stop
before generation. SQL safety remains the responsibility of validator.py.
"""
from dataclasses import asdict, dataclass
import json
import re
from collections.abc import Mapping
from app.core.text_normalization import normalize_text, original_fragment, original_span

GROUPING_PATTERN = re.compile(r'(?<!\w)(?:به تفکیک|بر اساس|براساس|برای هر|هرکدام|گروه بندی|per)(?!\w)\s*(.*)')


def norm(text):
    return normalize_text(text)


def contains(text, word):
    return re.search(r'(?<!\w)' + re.escape(norm(word)) + r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)', text) is not None


def is_count_request(question):
    q = norm(question)
    if any(contains(q, w) for w in ('تعداد','چند','چندتا','چند تا','چنتا','چندتاست','شمارش','بشمار')):
        return True
    return contains(q, 'چقدر') and not any(contains(q,w) for w in ('مبلغ','ارزش','هزینه','پول','جمع','مجموع'))


def response_count_unverified(question):
    """No approved actor/reply definition exists in this owner's active catalog."""
    q=re.sub(r'«[^»]*»|"[^"]*"|\'[^\']*\'',' ',norm(question))
    return bool(is_count_request(q) and re.search(r'(?<!\w)تیکت(?:\s*(?:ها|های|هایی|ای))?(?!\w)',q)
        and re.search(r'(?<!\w)(?:جواب|پاسخ)\s*(?:داده|داد)(?!\w)',q))


def entities(question, snapshot):
    q = norm(question)
    found = []
    for key, spec in snapshot.sources.items():
        semantics = spec.get('semantic', {})
        aliases = (key, spec['physical_name'], *semantics.get('aliases_fa', ()))
        hits = [m.start() for a in aliases for m in re.finditer(
            r'(?<!\w)' + re.escape(norm(a)) + r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)', q)]
        if hits:
            found.append((min(hits), key))
    return tuple(key for _, key in sorted(found))


def definition_entity(question,snapshot):
    """Closed concept-only forms; no record references, filters or names."""
    q=norm(question).strip(' ؟?!.،,')
    for key,spec in snapshot.sources.items():
        for alias in (key,spec['physical_name'],*spec.get('semantic',{}).get('aliases_fa',())):
            if re.fullmatch(r'(?:(?:مفهوم|جدول|موجودیت)\s+)?'+re.escape(norm(alias))+
                    r'\s+(?:چیست|چیه|یعنی چه|یعنی چی|را توضیح بده|رو توضیح بده)',q):
                return key
    return None


@dataclass(frozen=True)
class Predicate:
    column: str
    operator: str
    values: tuple


@dataclass(frozen=True)
class SemanticRequest:
    entity: str = ''
    operation: str = ''
    predicates: tuple = ()
    grouping: tuple = ()
    order_column: str = ''
    limit: int | None = None
    issue: str = ''
    message: str = ''
    slot: str = ''
    unresolved_name: str = ''
    date_column: str = ''
    start_date: str = ''
    end_date: str = ''
    sort_by: str = ''

    @property
    def count_mode(self):
        return ('grouped' if self.grouping else 'total') if self.operation == 'count' else ''

    def prompt(self):
        """Only request constraints and approved identifiers; no result/history."""
        return '\nREQUEST_CONTRACT=' + json.dumps(dict(entity=self.entity, operation=self.operation, count_mode=self.count_mode,
            predicates=[asdict(p) for p in self.predicates],
            grouping=self.grouping, order_column=self.order_column, limit=self.limit,
            date_column=self.date_column, start_date=self.start_date, end_date=self.end_date,sort_by=self.sort_by), ensure_ascii=False)


def parse_request(question, snapshot):
    surface = normalize_text(question, lowercase=False)
    q = norm(question)
    targets = entities(q, snapshot)
    if not targets:
        for key, spec in snapshot.pending_entities.items():
            if any(contains(q,a) for a in (key,*spec.get('aliases_fa',()))):
                return SemanticRequest(entity=key,issue='entity_unsupported',message=spec['message_fa'])
        return SemanticRequest()
    key = targets[0]
    account_list=(key=='account' and len(targets)==1 and not is_count_request(q) and
                  any(contains(q,w) for w in ('فهرست','لیست','نمایش','نشان')))
    if snapshot.chat_entities and key not in snapshot.chat_entities and not account_list:
        return SemanticRequest(key,issue='entity_unsupported',message='این موجودیت در کاتالوگ این دور فقط برای پیش‌نویس یا وابستگی تیکت است؛ خواندن مستقل آن فعال نیست.')
    spec = snapshot.sources[key]
    semantic = spec.get('semantic', {})
    columns = {c.lower():c for c in spec['columns']}
    count = is_count_request(q)
    operation = 'count' if count else 'list'
    if (any(contains(q,w) for w in ('جمع مبلغ','مجموع مبلغ','جمع','مجموع')) or
            contains(q,'چقدر') and any(contains(q,w) for w in ('مبلغ','ارزش','هزینه','پول'))):
        operation = 'sum'
    def stop(code, message, slot=''):
        return SemanticRequest(key, operation, issue=code, message=message, slot=slot)
    # An unconfigured financial measure is not a person's/company's name.
    # Keep the established out-of-schema clarification without executing COUNT.
    if contains(q, 'سود'):
        return stop('metric_unsupported', 'این داده در CRM موجود نیست')
    if spec.get('parent_required') and not any(r['from']==key or r['to']==key for r in snapshot.relationships):
        return stop('relationship_unsupported','این منبع فقط همراه مرجع مرتبط مجاز است؛ رابطهٔ لازم در دامنهٔ فعلی فعال نیست.')
    # A role is not a display-name column. No CustomerIdName/OwnerIdName
    # fallback or invented polymorphic relationship can resolve an identity.
    roles = semantic.get('roles', {})
    role_match = re.search(r'(?<!\w)(مالک|مسئول|مشتری)(?!\w)(?:\s+.+|$)', q)
    target_spans = [m.span() for a in (key,spec['physical_name'],*semantic.get('aliases_fa',()))
        for m in re.finditer(r'(?<!\w)'+re.escape(norm(a))+r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)',q)]
    first_target_end = min(target_spans)[1]
    if role_match and role_match.start() >= first_target_end:
        role = roles.get(role_match[1])
        if not role or not role.get('relationship') or not any(
                r.get('name') == role['relationship'] for r in snapshot.relationships):
            return stop('relationship_unsupported','نقش مشخص شد، اما رابطه و حل هویت این نقش در دامنهٔ مجاز فعال نیست؛ هیچ فیلتر یا شمارش کلی جایگزین نشد.')
        # No approved generic resolver exists yet. Explicitly stop rather
        # than interpreting a possibly duplicate display name as an identity.
        return stop('resolver_unsupported','رابطه موجود است، اما حل یکتای نام برای این نقش در مسیر عمومی هنوز پشتیبانی نمی‌شود؛ هیچ خواندنی انجام نشد.')
    if len(targets) > 1:
        return stop('relationship_unsupported','این سؤال به چند موجودیت مربوط است؛ رابطه و دامنهٔ مجاز آن باید مشخص باشد. هیچ JOIN حدسی اجرا نشد.')
    if contains(q,'من'):
        return stop('identity_scope_unverified','نگاشت کاربر گفتگو به رکورد CRM برای «من» تأیید نشده است؛ دادهٔ همهٔ کاربران جایگزین نشد.')
    if operation == 'sum':
        amounts = semantic.get('amount_columns', {})
        if not amounts or any(v.get('currency_basis') != 'approved_single_currency' for v in amounts.values()):
            return stop('currency_unverified','ستون مبلغ و مبنای ارز/تبدیل برای جمع در این منبع تأیید نشده است؛ جمع چند ارز اجرا نشد.')
    predicates = []
    consumed = []
    unquoted=re.sub(r'«[^»]*»|"[^"]*"|\'[^\']*\'|‹[^›]*›|“[^”]*”',lambda m:' '*len(m[0]),q)
    important=key=='incident' and contains(unquoted,'مهم')
    if important:consumed.extend(m.span() for m in re.finditer(r'(?<!\w)مهم(?!\w)',unquoted))
    sort_by=''
    sorting=re.search(r'(?:را\s+)?(?:(?:بر اساس|براساس)\s+اولویت\s+(?:مرتب کن(?:ید)?|مرتب بده|مرتب سازی کن)|به ترتیب\s+اولویت(?:\s+(?:نشان بده|نمایش بده))?)(?!\w)',unquoted)
    if sorting:
        if 'prioritycode' not in columns:
            return stop('sort_unverified','فیلد اولویت در کاتالوگ فعال نیست؛ مرتب‌سازی جایگزین نشد.','sort')
        sort_by='priority';consumed.append(sorting.span())
    # Explicit title/name filters refer to this entity's own fields, not a
    # related customer. Honorifics and user text are never rewritten.
    name_column = semantic.get('name_column')
    prefix = re.search(r'(نام|عنوان)(?:شان|ش|\s*ها)?\s+با\s+(?:حرف\s+|عبارت\s+)?(.+?)\s+شروع(?:\s|$)',surface,re.I)
    exact = re.search(r'(?:با نام|یا نام)\s+[«\"](.+?)[»\"]',surface,re.I)
    if prefix or exact:
        match = prefix or exact
        col = semantic.get('title_column') if prefix and prefix[1]=='عنوان' else name_column
        if not col or col.lower() not in columns:
            return stop('column_unsupported','ستون نام/عنوان لازم در منبع فعال مجاز نیست.')
        # Grammar uses normalized text; literal boundaries map to original.
        start,end = match.span(2 if prefix else 1)
        trim = ' «»\"\'' if prefix else ''
        while start<end and surface[start] in trim:start+=1
        while end>start and surface[end-1] in trim:end-=1
        value = original_span(question,start,end,lowercase=False)
        if not value:
            return stop('text_filter_ambiguous','مقدار اصلی نام قابل تفکیک نیست؛ هیچ فیلتر جایگزین نشد.')
        if prefix and any(c in value for c in '%_['):
            return stop('text_filter_ambiguous','مقدار فیلتر متنی شامل نویسهٔ ویژه است؛ مقدار دقیق را روشن کنید.')
        predicates.append(Predicate(columns[col.lower()], 'prefix' if prefix else 'eq', (value,)))
        consumed.append(match.span())
    grouping = ()
    grouping_text=q
    if sorting:grouping_text=q[:sorting.start()]+' '*len(sorting[0])+q[sorting.end():]
    group = GROUPING_PATTERN.search(grouping_text)
    if group:
        dimension = re.sub(r'\s+(?:را\s+)?(?:بشمار|بگو|نشان بده|نمایش بده)$','',group[1]).strip(' ؟?،,.')
        binding = spec.get('crm_semantics',{}).get('grouping_columns',{}).get(dimension)
        if binding is None and dimension in columns:
            binding = columns[dimension]
        if binding is None and dimension=='وضعیت':
            options = [columns[c] for c in ('statecode','statuscode') if c in columns]
            if len(options)==1:
                binding=options[0]
        if not binding or binding.lower() not in columns:
            return stop('grouping_ambiguous','وضعیت کلی را می‌خواهید (StateCode؛ مانند فعال یا حل‌شده) یا دلیل و جزئیات وضعیت (StatusCode)؟ می‌توانید فقط «وضعیت کلی» یا «دلیل وضعیت» را پاسخ دهید.','dimension')
        grouping = (spec['physical_name'],columns[binding.lower()])
        consumed.append(group.span())
    # Status labels are scoped to this entity's observed metadata. Local
    # vocabulary from another entity is never a business definition.
    status_text = q
    for start,end in sorted(consumed, reverse=True):
        status_text=status_text[:start]+' '*(end-start)+status_text[end:]
    matched = []
    if key == 'incident' and contains(status_text, 'باز'):
        from app.sql_agent.pilot_contracts import incident_open_code
        from app.sql_agent.catalog import CatalogConfigError
        try:
            matched.append(Predicate('StateCode','in',(incident_open_code(snapshot),)))
            consumed.extend(m.span() for m in re.finditer(r'(?<!\w)باز(?!\w)',status_text))
        except CatalogConfigError as exc:
            return stop('status_unverified',str(exc),'status')
    if key=='incident':
        from app.sql_agent.incident_states import requested,resolve
        intents=requested(status_text)-{'open'}
        if intents:
            try:matched.append(Predicate('StateCode','in',resolve(spec,intents)))
            except Exception:return stop('status_unverified','وضعیت تیکت در metadata یکتا نیست.','status')
            for word in ('بسته','لغو','لغوشده'):
                consumed.extend(m.span() for m in re.finditer(r'(?<!\w)'+word+r'(?!\w)',status_text))
    for column, info in spec.get('option_values',{}).items():
        if column.lower() not in columns or info.get('status')!='observed_metadata_unambiguous':
            continue
        values = [v['value'] for v in info.get('values',()) if contains(status_text,v['label'])]
        if values:
            matched.append(Predicate(column,'in',tuple(sorted(set(values)))))
            if column.lower() in ('statecode', 'statuscode'):
                for item in info.get('values', ()):
                    if item['value'] in values:
                        # Only a suffix attached to an already installation-
                        # verified status. Explicit names are masked in
                        # status_text; unknown names and negation stay intact.
                        pattern = (r'(?<!\w)' + re.escape(norm(item['label'])) +
                                   r'(?!\w)\s+شده(?:\s+(?:است|اند))?(?!\w)')
                        consumed.extend(m.span() for m in re.finditer(pattern, status_text))
    for alias, binding in semantic.get('status_aliases',{}).items():
        if key=='incident' and norm(alias)=='باز':continue # The verified entity-scoped contract above wins.
        if contains(status_text,alias):
            column=binding['column']; values=tuple(binding['values'])
            if column not in spec['columns']:
                return stop('status_unverified','نگاشت وضعیت در ستون‌های فعال موجود نیست.')
            matched.append(Predicate(column,'in',values))
    if matched:
        by_column = {}
        for item in matched:
            by_column.setdefault(item.column,set()).update(item.values)
        if {'StateCode','StatusCode'}.issubset(by_column):
            return stop('status_ambiguous','برچسب وضعیت به چند ستون مربوط است؛ ستون وضعیت را صریح مشخص کنید.','status')
        predicates.extend(Predicate(c,'in',tuple(sorted(v))) for c,v in by_column.items())
    elif (not re.search(r'\b(?:statecode|statuscode)\s*=\s*\d+',q)
          and any(contains(status_text,w) for w in ('فعال','باز','بسته','برنده','پرداخت شده','منقضی','حل شده','تبدیل شده'))):
        return stop('status_unverified','تعریف این وضعیت برای همین موجودیت در metadata/قرارداد مصوب موجود نیست؛ وضعیت یا کد معتبر را مشخص کنید.','status')
    for field,operator,value in re.findall(r'\b([a-z][a-z0-9_]*)\s*(=|>=|<=|>|<)\s*(\d+(?:\.\d+)?)',q):
        if field not in columns:
            return stop('column_unsupported','ستون فیلتر صریح در منابع فعال مجاز نیست.')
        predicates.append(Predicate(columns[field],operator,(value,)))
    amount = re.search(r'مبلغ\s+(بیش از|کمتر از|حداقل|حداکثر)\s+(\d+(?:\.\d+)?)',q)
    if amount:
        candidates=semantic.get('amount_columns',{})
        if len(candidates)!=1 or any(v.get('currency_basis')!='approved_single_currency' for v in candidates.values()):
            return stop('currency_unverified','مبنای مبلغ و ارز این فیلتر تأیید نشده است؛ شرط حذف نشد.')
        predicates.append(Predicate(next(iter(candidates)),{'بیش از':'>','کمتر از':'<','حداقل':'>=','حداکثر':'<='}[amount[1]],(amount[2],)))
        if exact and contains(q,'یا'):
            alternatives=tuple(p for p in predicates if p.operator!='in')
            if len(alternatives)!=2:
                return stop('filter_unsupported','گروه‌بندی منطقی شرط‌های این سؤال روشن نیست؛ شرط‌ها حذف نشدند.')
            predicates=[p for p in predicates if p.operator=='in']+[Predicate('','any',alternatives)]
    # Residual filter clauses cannot be delegated without a provable contract.
    # Remove only constraints already represented above and known projection
    # words; an unknown qualifier is NOT permission to read the whole source.
    remainder=q
    spans=list(consumed)
    if amount:spans.append(amount.span())
    spans.extend(m.span() for m in re.finditer(r'\b[a-z][a-z0-9_]*\s*(?:=|>=|<=|>|<)\s*\d+(?:\.\d+)?',q))
    for start,end in sorted(spans,reverse=True):remainder=remainder[:start]+' '*(end-start)+remainder[end:]
    for alias in (key,spec['physical_name'],*semantic.get('aliases_fa',())):
        remainder=re.sub(r'(?<!\w)'+re.escape(norm(alias))+r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)',' ',remainder)
    for info in spec.get('option_values',{}).values():
        for item in info.get('values',()):
            remainder=re.sub(r'(?<!\w)'+re.escape(norm(item['label']))+r'(?!\w)',' ',remainder)
    for alias in semantic.get('status_aliases',{}):
        remainder=re.sub(r'(?<!\w)'+re.escape(norm(alias))+r'(?!\w)',' ',remainder)
    remainder=re.sub(r'(?<!\w)(?:کدام|کدامیک|هایی|هستند|هست|تعداد|کل|همه|تمام|چند|چندتا|تاست|شمارش|بشمار|را|و|یا|با|که|می|شود|کن|نشان|نمایش|بده|بگو|فهرست|لیست|داریم|است|نام|عنوان|شماره|کد|حساب|ستون|تلفن|اولویت|آخرین|اخرین|جدیدترین)(?!\w)',' ',remainder)
    remainder=re.sub(r'[\s؟?،,.0-9]+',' ',remainder).strip()
    remainder=re.sub(r'(?<!\w)(?:در|تاریخ|از|تا|این|هفته|ماه|روز|سال|اخیر|گذشته|امروز|دیروز|ثبت|ایجاد)(?!\w)',' ',remainder).strip()
    has_clause=re.search(r'(?<!\w)(?:با|که|دارای|بدون|شامل|در)(?!\w)',q)
    if (has_clause and remainder
            and not all(token in columns for token in remainder.split())):
        if first_target_end<=q.find(remainder)<has_clause.start():
            return SemanticRequest(key,operation,issue='role_ambiguous',message='نام ذکرشده چه نقشی دارد: مالک، مشتری مرتبط یا نام خود رکورد؟ تمام شرط‌های سؤال حفظ می‌شوند.',slot='role',unresolved_name=original_fragment(question,remainder))
        return stop('filter_unsupported','بخشی از شرط سؤال در قرارداد قابل اثبات نیست؛ هیچ شرطی حذف و خواندن عمومی جایگزین نشد.')
    # Calendar dates still use the existing timezone guard. Choosing a
    # different date role must not silently become a CreatedOn filter.
    if any(contains(q,w) for w in ('سررسید','صدور','بسته شدن','بسته شدن فرصت')):
        return stop('date_role_unverified','فیلد و مبنای زمانی این نوع تاریخ در قرارداد فعلی تأیید نشده است؛ تاریخ ایجاد جایگزین نشد.')
    latest = any(contains(q,w) for w in ('آخرین','اخرین','جدیدترین','آخر'))
    order = semantic.get('created_column','') if latest else ''
    if latest and order.lower() not in columns:
        return stop('date_role_unverified','ستون مجاز و تأییدشده برای ترتیب آخرین رکورد در دسترس نیست.')
    limit_match = re.search(r'(?:آخرین|اخرین|نمایش|فهرست)\s+(\d+)',q)
    if not limit_match:
        subjects='|'.join(re.escape(norm(a)) for a in (key,spec['physical_name'],*semantic.get('aliases_fa',())))
        limit_match=re.search(r'(?<!\w)(\d+)\s+(?:تا\s+)?(?:'+subjects+r')(?!\w)',q)
    limit = int(limit_match[1]) if limit_match else None
    if limit is None:
        cardinals=dict(zip(('یک','دو','سه','چهار','پنج','شش','هفت','هشت','نه','ده'),range(1,11)))
        match=re.search(r'(?:آخرین|اخرین|فهرست|نمایش)\s+('+'|'.join(cardinals)+r')(?!\w)',q)
        if match:limit=cardinals[match[1]]
    if latest and limit is None and operation=='list':
        plural=False
        for alias in (key,spec['physical_name'],*semantic.get('aliases_fa',())):
            for match in re.finditer(r'(?<!\w)'+re.escape(norm(alias))+r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)',q):
                plural |= bool(re.search(r'(?:ها|های|ان|ین)(?:\s+crm)?$',match[0]) or match[0]=='اشخاص')
        if not plural:limit=1
    if limit is not None and (limit<=0 or limit>200):
        return stop('limit_unsupported','تعداد نمایش باید بین ۱ و سقف مجاز نتیجه باشد.')
    # A bare name after an entity/status is genuinely role-ambiguous. This
    # conservative check never treats grouping or calendar words as names.
    tail = q
    if key=='opportunity':
        tail=re.sub(r'(?<!\w)فرصت(?:\s*(?:ها|های))?\s+فروش(?!\w)',lambda m:' '*len(m.group()),tail)
    for start,end in sorted(consumed,reverse=True):
        tail=tail[:start]+' '*(end-start)+tail[end:]
    for alias in sorted((key,spec['physical_name'],*semantic.get('aliases_fa',())),key=len,reverse=True):
        tail=re.sub(r'(?<!\w)'+re.escape(norm(alias))+r'(?:\s*(?:هایی|های|ها|ان))?(?!\w)',' ',tail)
    for info in spec.get('option_values',{}).values():
        for value in info.get('values',()):
            tail=re.sub(r'(?<!\w)'+re.escape(norm(value['label']))+r'(?!\w)',' ',tail)
    for alias in semantic.get('status_aliases',{}):
        tail=re.sub(r'(?<!\w)'+re.escape(norm(alias))+r'(?!\w)',' ',tail)
    from app.core.text_normalization import strip_terminal_request_operator
    tail=strip_terminal_request_operator(tail.strip(' ؟?،,.'))
    bare = re.sub(r'(?<!\w)(?:فعال|باز|بسته|برنده|های|ها)(?!\w)',' ',tail).strip()
    bare=re.sub(r'(?<!\w)(?:کدام|کدامیک|هایی|که|تعداد|کل|همه|تمام|چند|چندتا|چنتا|چندتاست|تاست|شمارش|بشمار|را|و|یا|فهرست|لیست|کن|نشان|نمایش|بده|بگو|داریم|دارد|دارند|داره|دارن|است|هست|هستند|چقدر|تا|آخرین|اخرین|آخر|جدیدترین)(?!\w)',' ',bare)
    bare=' '.join(bare.split()).strip(' ؟?،,.0123456789')
    if limit is not None:
        bare=re.sub(r'(?<!\w)(?:یک|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده)(?!\w)',' ',bare)
    for word in ('ستون','نام','عنوان','شماره','کد','با','حساب','وضعیت','تلفن','اولویت',*columns):
        bare=re.sub(r'(?<!\w)'+re.escape(word)+r'(?!\w)',' ',bare)
    bare=' '.join(bare.split())
    if bare and not any(p.operator!='in' for p in predicates) and not grouping and not (prefix or exact) and not any(contains(bare,w) for w in (
            'تاریخ','مبلغ','امروز','دیروز','هفته','ماه','روز','سال','ثبت','پاسخ')):
        if any(contains(bare,w) for w in ('که','شامل','دارای','بدون')):
            return stop('filter_unsupported','صورت این شرط در قرارداد محدود فعلی قابل اثبات نیست؛ شرط حذف نشد و خواندن عمومی جایگزین نشد.')
        # Technical keywords (e.g. لایسنس, سامانه, پشتیبانی) are subject/title text filters, not ambiguous person names
        if any(contains(bare, w) for w in ('لایسنس', 'لایسنسها', 'سامانه', 'نرم افزار', 'پشتیبانی', 'سفارشی')):
            return SemanticRequest(key, operation, (Predicate('Title', 'like', (f"%{bare}%",)),), grouping, order, limit, sort_by=sort_by)
        return SemanticRequest(key,operation,issue='role_ambiguous',message='این نام چه نقشی دارد: نام خود رکورد، مالک یا مشتری مرتبط؟ شرط‌های سؤال حفظ می‌شوند.',slot='role',unresolved_name=original_fragment(question,bare))
    if important:
        return SemanticRequest(key,operation,tuple(predicates),grouping,order,limit,
            issue='priority_confirmation',message='منظورتان تیکت‌های با اولویت بالاست؟ سایر شرط‌های همین درخواست حفظ می‌شوند.',slot='priority_confirmation',sort_by=sort_by)
    return SemanticRequest(key,operation,tuple(predicates),grouping,order,limit,sort_by=sort_by)


def validate_semantics(sql, request, snapshot, *, allow_list_for_mixed_count=False):
    """Require predicates in the root WHERE, through Boolean implication.

    Subquery/OR/literal tricks cannot stand in for an obligatory constraint.
    The existing structural validator still checks all sources and joins.
    """
    if not request.entity:
        return
    from sqlglot import parse_one, exp
    from app.sql_agent.validator import SqlValidationError
    tree=parse_one(sql,read='tsql')
    def reject():
        raise SqlValidationError('SQL همهٔ قیود قرارداد درخواست را حفظ نکرده است.',rule_code='REQUEST_CONSTRAINT_REQUIRED')
    spec=snapshot.sources[request.entity]
    source=(tree.args.get('from_') or tree.args.get('from')) if isinstance(tree,exp.Select) else None
    table=source.this if source else None
    if not isinstance(table,exp.Table) or table.name.lower()!=spec['physical_name'].lower():
        reject()
    alias=table.alias_or_name.lower()
    def column(node,name):
        return isinstance(node,exp.Column) and node.name.lower()==name.lower() and node.table.lower() in ('',alias)
    def code_domain(node,name):
        if isinstance(node,(exp.Where,exp.Paren)):return code_domain(node.this,name)
        if isinstance(node,(exp.And,exp.Or)):
            a,b=(code_domain(n,name) for n in (node.this,node.expression))
            if isinstance(node,exp.Or):return None if a is None or b is None else a|b
            return b if a is None else a if b is None else a&b
        if not isinstance(node,(exp.EQ,exp.In)) or not column(node.this,name):return None
        values=node.expressions if isinstance(node,exp.In) else [node.expression]
        if not values or any(not isinstance(v,exp.Literal) or v.is_string or not str(v.this).isdigit() for v in values):return None
        return {int(v.this) for v in values}
    def implies(node,p):
        if isinstance(node,(exp.Where,exp.Paren)):
            return implies(node.this,p)
        if p.operator=='any':
            if isinstance(node,exp.And):return any(implies(n,p) for n in (node.this,node.expression))
            if not isinstance(node,exp.Or):return False
            a,b=p.values
            return ((implies(node.this,a) and implies(node.expression,b))
                    or (implies(node.this,b) and implies(node.expression,a)))
        if isinstance(node,(exp.And,exp.Or)):
            parts=[implies(n,p) for n in (node.this,node.expression)]
            return any(parts) if isinstance(node,exp.And) else all(parts)
        if p.operator in ('like', 'contains'):
            return (isinstance(node,exp.Like) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0])
        if p.operator=='prefix':
            return (isinstance(node,exp.Like) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0]+'%'
                and (p.values[0].isascii() or isinstance(node.expression,exp.National)))
        if p.operator in ('eq', '='):
            if isinstance(node, (exp.EQ, exp.In)) and column(node.this, p.column):
                val = str(p.values[0]).lower()
                if isinstance(node, exp.EQ) and isinstance(node.expression, (exp.Literal, exp.National)):
                    return str(node.expression.this).lower() == val
                if isinstance(node, exp.In) and len(node.expressions) == 1:
                    return str(node.expressions[0].this).lower() == val
        if p.operator=='in':
            if not isinstance(node,(exp.EQ,exp.In)) or not column(node.this,p.column):return False
            values=node.expressions if isinstance(node,exp.In) else [node.expression]
            return (all(isinstance(v,exp.Literal) and not v.is_string and str(v.this).isdigit() for v in values)
                    and {int(v.this) for v in values}==set(p.values))
        comparison={'=':exp.EQ,'>':exp.GT,'<':exp.LT,'>=':exp.GTE,'<=':exp.LTE}.get(p.operator)
        if comparison:
            return (isinstance(node,comparison) and column(node.this,p.column)
                    and isinstance(node.expression,exp.Literal) and not node.expression.is_string
                    and node.expression.this==p.values[0])
        return False
    for predicate in request.predicates:
        if predicate.operator=='in':
            if code_domain(tree.args.get('where'),predicate.column)!=set(predicate.values):reject()
        elif not implies(tree.args.get('where'),predicate):reject()
    if request.date_column:
        validate_date_range(tree, request.date_column, request.start_date, request.end_date)
    if request.operation=='count':
        measures=[p.this if isinstance(p,exp.Alias) else p for p in tree.expressions]
        counts=[p for p in measures if isinstance(p,exp.Count)]
        if not counts and not allow_list_for_mixed_count:
            reject()
        if request.count_mode=='total':
            if tree.args.get('group') or counts and (len(counts)!=1 or len(measures)!=1):reject()
        else:
            # The same outer, untransformed dimension must determine the
            # result, including during repair. Never infer a grouping intent.
            from app.sql_agent.agent import SqlAgent
            if not SqlAgent._matches_grouping(tree,request.grouping) or len(counts)!=1:reject()
        for projection in tree.expressions:
            value=projection.this if isinstance(projection,exp.Alias) else projection
            if isinstance(value,exp.Count):
                argument=value.this
                if isinstance(argument,exp.Distinct):
                    argument=argument.expressions[0] if len(argument.expressions)==1 else None
                if not isinstance(argument,exp.Star) and not column(argument,spec.get('id_column','')):
                    reject()
    if request.operation=='sum':
        amounts=spec.get('semantic',{}).get('amount_columns',{})
        projected=[p.this if isinstance(p,exp.Alias) else p for p in tree.expressions]
        if (len(amounts)!=1 or tree.args.get('joins') or
                not any(isinstance(p,exp.Sum) and column(p.this,next(iter(amounts))) for p in projected)):
            reject()
    if request.limit and request.operation not in ('count', 'sum'):
        limit=tree.args.get('limit')
        if not limit or not isinstance(limit.expression,exp.Literal) or not str(limit.expression.this).isdigit() or int(limit.expression.this)>request.limit:
            reject()
    scalar = tree.expressions and all(e.find(exp.AggFunc) for e in tree.expressions) and not tree.args.get('group')
    if request.order_column and not scalar:
        order=tree.args.get('order')
        first=order.expressions[0] if order and order.expressions else None
        desc_expected = False if getattr(request, 'sort_by', '') in ('created_asc', 'oldest', 'amount_asc', 'asc') else True
        if first is None or not column(first.this,request.order_column) or bool(first.args.get('desc')) != desc_expected:
            reject()
    if request.sort_by and request.entity == 'incident':
        from app.sql_agent.incident_natural import order_sql,policy_for
        expected=parse_one('SELECT 1 ORDER BY '+order_sql(request,policy_for(snapshot)),read='tsql').args['order']
        if not tree.args.get('order') or tree.args['order'].sql(normalize=True)!=expected.sql(normalize=True):reject()


def validate_date_range(tree, column_name, start, end, *, parameters=None):
    """Prove both half-open boundaries in the root WHERE, not SQL text."""
    from sqlglot import exp
    from app.sql_agent.validator import SqlValidationError
    if parameters is not None and tree is not None:
        values = iter(parameters)
        def bind(node):
            if isinstance(node, exp.Placeholder):
                try:
                    value = next(values)
                except StopIteration:
                    raise SqlValidationError('پارامتر بازهٔ زمانی ناقص است.',rule_code='DATE_RANGE_REQUIRED') from None
                return exp.Literal.string(value.isoformat() if hasattr(value,'isoformat') else str(value))
            return node
        tree = tree.transform(bind, copy=True)
        sentinel = object()
        if next(values, sentinel) is not sentinel:
            raise SqlValidationError('پارامتر SQL با بازهٔ درخواست تطبیق ندارد.',rule_code='DATE_RANGE_REQUIRED')
    source = tree.args.get('from_') or tree.args.get('from') if isinstance(tree,exp.Select) else None
    table = source.this if source else None
    alias = table.alias_or_name.lower() if isinstance(table,exp.Table) else ''
    def implies(node, kind, value):
        if isinstance(node,(exp.Where,exp.Paren)):return implies(node.this,kind,value)
        if isinstance(node,exp.And):return any(implies(n,kind,value) for n in (node.this,node.expression))
        if isinstance(node,exp.Or):return all(implies(n,kind,value) for n in (node.this,node.expression))
        return (isinstance(node,kind) and isinstance(node.this,exp.Column)
            and node.this.name.lower()==column_name.lower() and node.this.table.lower() in ('',alias)
            and isinstance(node.expression,(exp.Literal,exp.National)) and node.expression.this==value)
    if (not alias or not start or not end or not implies(tree.args.get('where'),exp.GTE,start)
            or not implies(tree.args.get('where'),exp.LT,end)):
        raise SqlValidationError('بازهٔ زمانی اجباری در شرط اصلی SQL حفظ نشده است.',rule_code='DATE_RANGE_REQUIRED')


def validate_temporal_sources(sql, request, snapshot):
    """Date authorization belongs to the validated physical source, not NLP.

    Only the existing single-source creation-date contract is supported here.
    Unknown/derived sources and unapproved time bases cannot supply a default.
    This is called for every query before the whole batch may execute.
    """
    if not (request.start_date or request.end_date):return
    from sqlglot import parse_one, exp
    from app.sql_agent.validator import SqlValidationError
    tree = parse_one(sql, read='tsql')
    tables = list(tree.find_all(exp.Table))
    def reject():
        raise SqlValidationError('مبنای زمانی منابع SQL تأیید نشده است؛ هیچ بازه‌ای حذف نشد.',
                                 rule_code='DATE_CONFIGURATION_UNVERIFIED')
    if (not isinstance(tree, exp.Select) or len(tables)!=1 or tree.args.get('joins')
            or tree.args.get('with_') or tree.args.get('with')):reject()
    spec = next((s for s in snapshot.sources.values()
                 if s['physical_name'].lower()==tables[0].name.lower()), None)
    if spec is None:reject()
    column = spec.get('semantic', {}).get('created_column')
    if (column!='CreatedOn' or column not in spec['columns']
            or spec.get('crm_semantics', {}).get('timezone')!='UTC'):reject()
    validate_date_range(tree, column, request.start_date, request.end_date)


def valid_count_results(queries, results, request):
    """Check scalar/grouped result shape; SQL success alone is insufficient."""
    if request.operation!='count':return True
    from sqlglot import parse_one,exp
    if len(queries)!=len(results):return False
    seen_count=False
    for sql,result in zip(queries,results):
        tree=parse_one(sql,read='tsql')
        projections=[p.this if isinstance(p,exp.Alias) else p for p in tree.expressions]
        positions=[i for i,p in enumerate(projections) if isinstance(p,exp.Count)]
        if not positions:
            if request.order_column and len(queries)==2:continue  # Validated count + latest batch.
            return False
        seen_count=True
        if (type(result.rows) is not list or len(result.columns)!=len(projections)
                or len(set(result.columns))!=len(result.columns)):
            return False
        if request.count_mode=='total' and (tree.args.get('group') or len(projections)!=1 or len(result.rows)!=1):
            return False
        for row in result.rows:
            if not isinstance(row,Mapping) or set(row)!=set(result.columns):return False
            for index in positions:
                count=row[result.columns[index]]
                if type(count) is not int or count<0:return False
    return seen_count

