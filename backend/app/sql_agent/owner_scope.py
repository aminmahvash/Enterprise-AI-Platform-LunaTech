"""Restrictions for the existing explicit owner-test adapters, not new grants."""
from app.sql_agent.catalog import PersonalSqlGrant


def owner_scope_active(principal):
    return (isinstance(getattr(principal,'sql_grant',None),PersonalSqlGrant) and
            getattr(principal,'auth_source','') in (
                'explicit_owner_single_operator','local_vite_capability','explicit_loopback_entrypoint'))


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


PAYLOAD_MESSAGE='این مسیر هنوز برای اجرای بدون ارسال متن اصلی سؤال و نام‌ها به مدل آماده نیست؛ هیچ مدل یا پرس‌وجویی اجرا نشد.'
