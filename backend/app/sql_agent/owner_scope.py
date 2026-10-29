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


def public_sql_question(principal, question):
    """P3: a closed public-question policy, not automatic PII sanitization.

    Other questions may still use existing local prepared reads. They never
    gain model egress merely by passing an entity or intent classifier.
    """
    if not owner_scope_active(principal) or principal.auth_source!='local_owner_session':return False
    # Send only these public strings. Normalization must not hide additional
    # characters/data in a string that would still be transmitted verbatim.
    return question in PUBLIC_SQL_QUESTIONS


def request_stop(request, prepared):
    """D5/D7; an approved data grant is not a query-cost approval."""
    if (prepared and prepared['method'] in ('count_incidents','count_opportunities','count_leads')
            and not prepared.get('statuses')):
        return 'full_count_cost_unverified','شمارش کل بدون معیار معتبر هزینه و اجرای امن فعلاً پشتیبانی نمی‌شود؛ هیچ شمارشی اجرا نشد.'
    if request is not None:
        if any(p.operator in ('prefix','eq','any') for p in request.predicates):
            return 'owner_scope_unsupported','حل مستقل نام رکورد یا فیلد شرکت در دامنهٔ این تست مالک نیست؛ فیلتر شرکت تیکت جداگانه حفظ می‌شود.'
        if request.operation=='count' and not request.predicates and not request.grouping:
            return 'full_count_cost_unverified','شمارش کل بدون معیار معتبر هزینه و اجرای امن فعلاً پشتیبانی نمی‌شود؛ هیچ شمارشی اجرا نشد.'
    return None


def temporal_stop(question, date_filter=None, time_filter=None):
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
    text = temporal_text(question)
    allowed = re.findall(r'(?<!\w)(?:امروز|دیروز)(?!\w)', text)
    rest = re.sub(r'(?<!\w)(?:امروز|دیروز)(?!\w)', ' ', text)
    if not selected and len(allowed) == 1 and not has_temporal_filter(rest):
        return None
    return ('owner_date_scope_unsupported',
            'در این پایلوت فقط امروز یا دیروز بر اساس زمان تهران در دامنه است؛ '
            'این ماه، بازه شمسی و سایر بازه‌ها پشتیبانی نمی‌شوند. هیچ پرس‌وجویی اجرا نشد.')


PAYLOAD_MESSAGE='این مسیر هنوز برای اجرای بدون ارسال متن اصلی سؤال و نام‌ها به مدل آماده نیست؛ هیچ مدل یا پرس‌وجویی اجرا نشد.'
