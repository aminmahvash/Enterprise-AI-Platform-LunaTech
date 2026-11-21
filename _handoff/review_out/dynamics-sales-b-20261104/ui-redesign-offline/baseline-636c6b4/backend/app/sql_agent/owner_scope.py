"""Restrictions for the existing explicit owner-test adapters, not new grants."""
from app.sql_agent.catalog import PersonalSqlGrant
import re


def owner_scope_active(principal):
    return (isinstance(getattr(principal,'sql_grant',None),PersonalSqlGrant) and
            getattr(principal,'auth_source','') in (
                'explicit_owner_single_operator','local_vite_capability','explicit_loopback_entrypoint','local_owner_session'))


PUBLIC_SQL_QUESTIONS = tuple(q+suffix for q in (
    'تعداد تیکتهای باز به تفکیک StateCode', 'تعداد تیکت‌های باز به تفکیک StateCode',
    'تیکتهای باز را به تفکیک StatusCode بشمار', 'تیکت‌های باز را به تفکیک StatusCode بشمار')
    for suffix in ('','.','؟','?'))


def inactive_source(question,snapshot):
    """An explicit metadata-only noun must not become a different active source."""
    from app.core.text_normalization import normalize_text,QUOTED_TEXT
    from app.services.question_router import QuestionRouter
    from app.sql_agent.local_role_read import incident_role
    if QuestionRouter._match_incident_company(question) is not None or incident_role(question) is not None:return None
    q=normalize_text(QUOTED_TEXT.sub(' ',question))
    for key,spec in snapshot.pending_entities.items():
        if key in snapshot.sources:continue
        for alias in (key,spec.get('physical_name',''),*spec.get('aliases_fa',())):
            if alias and re.search(r'(?<!\w)'+re.escape(normalize_text(alias))+r'(?:\s*(?:هایی|های|ها|ان|ی))?(?!\w)',q):return key
    return None


def catalog_request(question, snapshot):
    """A public, structural request; never forward free text or name literals.

    This admits existing catalog semantics, not new sources/relationships.
    Unknown words/filters stop instead of disappearing during canonicalization.
    """
    from app.sql_agent.semantic_request import parse_request, norm, contains
    from app.sql_agent.readonly_policy import policy_reason
    from app.services.timefilter import has_temporal_filter
    if policy_reason(question) or has_temporal_filter(question):return None
    req=parse_request(question,snapshot)
    if req.issue or req.unresolved_name or req.entity not in snapshot.sources or req.operation not in ('list','count'):
        return None
    spec=snapshot.sources[req.entity]
    if any(p.operator not in ('in','=') for p in req.predicates):return None
    for p in req.predicates:
        known={v['value'] for v in spec.get('option_values',{}).get(p.column,{}).get('values',())}
        if not known or any(str(v) not in {str(k) for k in known} for v in p.values):return None
    rest=norm(question)
    phrases=[req.entity,spec['physical_name'],*spec.get('semantic',{}).get('aliases_fa',()),*spec['columns']]
    phrases.extend(v['label'] for info in spec.get('option_values',{}).values() for v in info.get('values',()))
    phrases.extend(spec.get('semantic',{}).get('status_aliases',{}))
    for word in sorted(phrases,key=len,reverse=True):
        # A declared multiword alias can pluralize its noun before the next
        # word (e.g. opportunity + plural + sales). Consume the whole alias;
        # unknown words and conditions still face the closed grammar below.
        suffix=r'(?:\s*(?:هایی|های|ها|ان))?'
        phrase=r'\s+'.join(re.escape(part)+suffix for part in norm(word).split())
        rest=re.sub(r'(?<!\w)'+phrase+r'(?!\w)',' ',rest)
    words=set(('ها های تعداد کل همه تمام چند چندتا چندتاست چنتا تا چقدر شمارش بشمار را رو و با که می شود کن کنید '
               'نشان نمایش بده بدهید بگو فهرست لیست داریم دارد دارند داره دارن است هست هستند لطفا لطفاً '
               'آخرین اخرین آخر اخر جدیدترین جدید ترین اخیر نام عنوان شماره کد ستون تلفن اولویت شرح توضیحات تاست '
               'به تفکیک بر اساس براساس برای هر هرکدام گروه بندی per باز فعال').split())
    if any(t not in words and not t.isdecimal() for t in re.findall(r'\w+',rest)):return None
    if any(ch in rest for ch in ('«','»','"',"'",';','؛','%','[',']','\\','\u200b')):return None
    projection=[]
    meanings={'نام':('Name','FullName'),'عنوان':('Title','Subject'),'شماره':('TicketNumber','AccountNumber'),
              'شرح':('Description',),'توضیحات':('Description',),'تلفن':('Telephone1',)}
    for label,columns in meanings.items():
        if contains(norm(question),label):projection.extend(c for c in columns if c in spec['columns'])
    projection.extend(c for c in spec['columns'] if contains(norm(question),c))
    return dict(entity=req.entity,operation=req.operation,count_mode=req.count_mode,
                predicates=[dict(column=p.column,operator=p.operator,values=list(p.values)) for p in req.predicates],
                grouping=list(req.grouping),order_column=req.order_column,limit=req.limit,
                projection=sorted(set(projection)))


def public_sql_question(principal, question, snapshot=None):
    """P3: a closed public-question policy, not automatic PII sanitization.

    Other questions may still use existing local prepared reads. They never
    gain model egress merely by passing an entity or intent classifier.
    """
    if not owner_scope_active(principal) or principal.auth_source!='local_owner_session':return False
    if getattr(principal,'catalog_questions',False) and snapshot is not None:
        return catalog_request(question,snapshot) is not None
    # Send only these public strings. Normalization must not hide additional
    # characters/data in a string that would still be transmitted verbatim.
    return question in PUBLIC_SQL_QUESTIONS


def bounded_sales_count(request,snapshot):
    """Cost-bounded compiler admission; grants and SQL validator still apply.

    No arbitrary aggregate, JOIN, grouping, text resolver or new ACL is admitted.
    Native owner dispatch separately enforces the durable quota and <=15s.
    """
    from app.sql_agent.catalog import require_pilot_data_access
    if (request is None or request.entity not in ('opportunity','lead') or request.operation!='count'
            or request.issue or request.unresolved_name or request.grouping):return False
    try:require_pilot_data_access(snapshot)
    except PermissionError:return False
    spec=snapshot.sources.get(request.entity,{})
    key=spec.get('id_column')
    if (key not in spec.get('columns',()) or
            spec.get('column_metadata',{}).get(key,{}).get('is_nullable') is not False):return False
    for predicate in request.predicates:
        info=spec.get('option_values',{}).get(predicate.column,{})
        if (predicate.operator not in ('in','=') or not predicate.values or
                info.get('status')!='observed_metadata_unambiguous' or
                not set(predicate.values)<={v['value'] for v in info.get('values',())}):return False
    return True


def bounded_catalog_count(request,snapshot):
    """Exact single-source count in the already approved grant, no new access."""
    from app.sql_agent.catalog import require_pilot_data_access
    if (request is None or request.issue or request.unresolved_name or request.operation!='count'
            or request.grouping or request.entity not in snapshot.sources):return False
    try:require_pilot_data_access(snapshot)
    except PermissionError:return False
    spec=snapshot.sources[request.entity]
    return (not spec.get('parent_required') and spec.get('id_column') in spec['columns']
        and spec.get('column_metadata',{}).get(spec['id_column'],{}).get('is_nullable') is False
        and all(p.operator in ('in','=') for p in request.predicates))


def request_stop(request, prepared, *, bounded_sales=False, catalog_count=False):
    """D5/D7; an approved data grant is not a query-cost approval."""
    if catalog_count or bounded_sales and request is not None and request.entity in ('opportunity','lead') and request.operation=='count':
        return None
    if (prepared and prepared['method'] in ('count_incidents','count_opportunities','count_leads')
            and not prepared.get('statuses')):
        return 'full_count_cost_unverified','شمارش کل بدون معیار معتبر هزینه و اجرای امن فعلاً پشتیبانی نمی‌شود؛ هیچ شمارشی اجرا نشد.'
    if request is not None:
        if any(p.operator in ('prefix','eq','any') for p in request.predicates):
            return 'owner_scope_unsupported','حل مستقل نام رکورد یا فیلد شرکت در دامنهٔ این تست مالک نیست؛ فیلتر شرکت تیکت جداگانه حفظ می‌شود.'
        if request.operation=='count' and not request.predicates and not request.grouping:
            return 'full_count_cost_unverified','شمارش کل بدون معیار معتبر هزینه و اجرای امن فعلاً پشتیبانی نمی‌شود؛ هیچ شمارشی اجرا نشد.'
    return None


def temporal_stop(question, date_filter=None, time_filter=None,*,whole_period=False):
    """O2: no calendar/personal-timezone expansion for the owner pilot.

    Passing this gate does not establish the SQL source's time semantics.
    Today/yesterday still pass the independent source-basis check.
    """
    from app.services.timefilter import temporal_text, has_temporal_filter
    selected = date_filter not in (None, '', 'all') or (
        time_filter is not None and (getattr(time_filter, 'start', None)
            or getattr(time_filter, 'end', None)
            or getattr(time_filter, 'preset', 'all') not in (None, '', 'all')))
    if not selected and not has_temporal_filter(question):
        return None
    if whole_period:return None # Period contract approved; source/column UTC guard still applies downstream.
    text = temporal_text(question)
    allowed = re.findall(r'(?<!\w)(?:امروز|دیروز)(?!\w)', text)
    rest = re.sub(r'(?<!\w)(?:امروز|دیروز)(?!\w)', ' ', text)
    if not selected and len(allowed) == 1 and not has_temporal_filter(rest):
        return None
    return ('owner_date_scope_unsupported',
            'در این پایلوت فقط امروز یا دیروز بر اساس زمان تهران در دامنه است؛ '
            'این ماه، بازه شمسی و سایر بازه‌ها پشتیبانی نمی‌شوند. هیچ پرس‌وجویی اجرا نشد.')


PAYLOAD_MESSAGE='این مسیر هنوز برای اجرای بدون ارسال متن اصلی سؤال و نام‌ها به مدل آماده نیست؛ هیچ مدل یا پرس‌وجویی اجرا نشد.'
