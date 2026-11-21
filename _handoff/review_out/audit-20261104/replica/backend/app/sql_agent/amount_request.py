"""D3 scalar registered amounts via existing bound, authorized SQL reads."""
import re
from decimal import Decimal
from app.core.text_normalization import normalize_text
from app.services.incident_sql import normalize_canonical_guid
from app.sql_agent.catalog import CatalogConfigError, SqlAccessDenied
from app.sql_agent.validator import SqlValidationError
from app.sql_agent.executor import CatalogIncidentSqlService, PreparedReadCancelled

GUID=re.compile(r'(?<![\w-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![\w-])')


def answer_amount(question, reference, snapshot, settings, executor, request_id, cancel_event=None):
    q=normalize_text(question)
    if not re.search(r'(?<!\w)مبلغ(?!\w)',q):return None
    if not ('فرصت' in q or reference.get('entity')=='opportunity'):return None
    if re.search(r'(?<!\w)(?:بیش|بیشتر|کمتر|حداقل|حداکثر)(?!\w)|[<>]',q):
        return None  # Existing financial predicates retain semantic/AST validation.
    if any(re.search(r'(?<!\w)'+w+r'(?!\w)',q) for w in ('جمع','مجموع','میانگین','sum','avg')):
        return None  # Existing aggregation/currency guards retain their scope.
    meta=dict(source_type='record_amount',response_source='record_amount',entity='opportunity',
              route='OPPORTUNITY_AMOUNT_SQL',request_id=request_id,intent='CLARIFY',status='clarify',
              query_executed=False,llm_calls=0,data_reads=0,answer_type='single_value')
    def reply(message,reason,status='clarify',table=None):
        return dict(answer=message,kind='record_amount',sources=[],provider='system',model='template',
                    meta={**meta,'status':status,'reason':reason},table=table)
    estimated=bool(re.search(r'(?<!\w)(?:برآوردی|برآورد|تخمینی|estimatedvalue)(?!\w)',q))
    actual=bool(re.search(r'(?<!\w)(?:واقعی|actualvalue)(?!\w)',q))
    if estimated==actual:
        return reply('مبلغ برآوردی را می‌خواهید یا مبلغ واقعی؟ هیچ فیلدی به‌طور پیش‌فرض انتخاب نشد.','amount_field_ambiguous')
    field='EstimatedValue' if estimated else 'ActualValue'
    spec=snapshot.sources.get('opportunity',{})
    if (field not in spec.get('columns',()) or
            field not in spec.get('semantic',{}).get('amount_columns',{})):
        return reply('فیلد مبلغ درخواستی در منابع مجاز فعلی موجود نیست؛ مبلغ برآوردی یا پایه جایگزین نشد.',
                     'amount_column_unavailable','unsupported')
    ids=GUID.findall(q)
    remaining=GUID.sub(' ',q)
    allowed=set('مبلغ برآوردی برآورد تخمینی estimatedvalue واقعی actualvalue فرصت فرصتهای ها های فروش شناسه با این همین را رو نشان نمایش بده دهید بگو چقدر است هست چیست چیه لطفا'.split())
    if set(re.findall(r'\w+',remaining))-allowed:
        return reply('دامنه یا شرط این درخواست مبلغ قابل اثبات نیست؛ شناسهٔ همان فرصت را مشخص کنید.',
                     'amount_scope_unsupported','unsupported')
    rid=normalize_canonical_guid(ids[0]) if len(ids)==1 else None
    if not ids and reference.get('entity')=='opportunity' and reference.get('catalog_version')==snapshot.catalog_version:
        rid=normalize_canonical_guid(reference.get('id'))
    if not rid:
        return reply('فرصت مرجع یکتا مشخص نیست؛ شناسهٔ فرصت یا یک مرجع معتبر انتخاب‌شده لازم است.','amount_reference_missing')
    if settings.sql_agent_max_rows<2:
        return reply('سقف نتیجه برای احراز مرجع یکتا کافی نیست.','amount_resolution_limit','unsupported')
    service=CatalogIncidentSqlService(settings,snapshot,executor,request_id,cancel_event=cancel_event)
    _,qualified,_=service._mapping('opportunity')
    identifier=spec.get('id_column')
    if identifier not in spec['columns']:
        return reply('شناسهٔ منبع مبلغ مجاز نیست.','amount_reference_unavailable','unsupported')
    sql=f'SELECT TOP 2 {service._qi(identifier)}, {service._qi(field)} FROM {qualified} WHERE {service._qi(identifier)} = ?'
    try:
        rows,details=service._execute(sql,[rid],'opportunity',2)
        meta.update(data_reads=1,query_executed=True)
        if details.get('truncated') or len(rows)>1:raise ValueError('ambiguous_result')
        if not rows:
            meta.update(intent='DATA')
            return reply('پرس‌وجو موفق بود؛ فرصتی با این شناسه در دامنهٔ مجاز یافت نشد.','amount_record_not_found','done',
                         {'columns':[identifier,field],'rows':[]})
        if normalize_canonical_guid(rows[0].get(identifier))!=rid or field not in rows[0]:raise ValueError('invalid_projection')
        value=rows[0][field]
        if isinstance(value,Decimal):value=format(value,'f')
        if value is not None and (isinstance(value,bool) or not isinstance(value,(str,int))):raise ValueError('inexact_amount')
        if value is not None:
            number=Decimal(str(value))
            if not number.is_finite():raise ValueError('nonfinite_amount')
        info=spec.get('semantic',{}).get('amount_columns',{}).get(field,{})
        currency=info.get('currency_label','') if info.get('currency_basis')=='approved_single_currency' else ''
        label='مبلغ برآوردی' if estimated else 'مبلغ واقعی'
        rendered='ثبت نشده' if value is None else str(value)+((' '+currency) if currency else '')
        meta.update(intent='DATA',context_projection={identifier:identifier,field:field},amount_field=field,
                    currency_known=bool(currency))
        return reply(label+': '+rendered,'amount_registered_value','done',
                     {'columns':[identifier,field],'rows':[{identifier:rid,field:value}]})
    except PreparedReadCancelled:
        raise
    except (CatalogConfigError,SqlAccessDenied,SqlValidationError):
        return reply('خواندن مبلغ با قرارداد امنیتی یا منبع مجاز تطبیق نداشت.','amount_validation_failed','validation_rejected')
    except Exception:
        meta['data_reads']=1
        return reply('خواندن یا پردازش دقیق مبلغ انجام نشد؛ نتیجهٔ خالی یا مبلغ صفر اعلام نمی‌شود.',
                     'amount_execution_failed','execution_failed')
