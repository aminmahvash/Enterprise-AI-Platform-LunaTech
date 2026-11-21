"""Metadata answers from the same authorized snapshot; never a data query."""
from app.sql_agent.catalog import require_pilot_data_access
from app.sql_agent.semantic_request import norm,contains

def status_union_note(question,snapshot):
    if snapshot.owner_decisions.get('combined_statuses')!='union':return ''
    from app.sql_agent.semantic_request import entities
    keys=entities(question,snapshot)
    if len(keys)!=1:return ''
    spec=snapshot.sources[keys[0]];labels=[]
    for column,info in spec.get('option_values',{}).items():
        if column not in ('StateCode','StatusCode') or info.get('status')!='observed_metadata_unambiguous':continue
        labels.extend((item['value'],item['label']) for item in info.get('values',()) if contains(question,item['label']))
    labels.extend((min(alias['values']),name) for name,alias in spec.get('semantic',{}).get('status_aliases',{}).items() if alias.get('values') and contains(question,name))
    names=list(dict.fromkeys(name for _,name in sorted(labels)))
    return '«'+' و '.join(names)+'» را به معنی «'+' یا '.join(names)+'» در نظر گرفتم.' if len(names)>1 else ''


def catalog_response(snapshot,route,question,entity,rid):
    require_pilot_data_access(snapshot)
    status='done';reason='';source='catalog_concept'
    if route=='OWNER_FIELD':
        status='unsupported';reason='owner_field_unavailable';source='catalog_policy'
        answer='نام/شرکت سرنخ و نام مالک را با هم خواسته‌اید؛ ستون و مسیر معتبر حل نام مالک در سقف خواندن فعلی این منبع وجود ندارد. مالک حدس زده نشد و پرس‌وجوی ناقص اجرا نشد.'
    elif route=='CAPABILITIES':
        source='catalog_capabilities'
        items=[]
        for key in snapshot.chat_entities or snapshot.sources:
            if key not in snapshot.sources or key in ('stringmap','annotation'):continue
            spec=snapshot.sources[key];semantic=spec.get('semantic',{})
            operations=[{'list':'فهرست محدود','count':'شمارش دقیق','group':'گروه‌بندی مجاز'}.get(x,x) for x in semantic.get('operations',())]
            items.append('• '+semantic.get('label_fa',key)+' — '+('، '.join(operations) or 'فقط عملیات مصوب این منبع'))
        answer='قابل پرسش در مجوز اجرایی همین نشست:\n'+'\n'.join(items)
        if 'annotation' in snapshot.sources:answer+='\n• آخرین یادداشت رکورد جاریِ اثبات‌شده، از مسیر SQL و بدون محتوای فایل پیوست.'
        pending=[s.get('label_fa') or s.get('semantic',{}).get('label_fa') or next(iter(s.get('aliases_fa',())),k) for k,s in snapshot.pending_entities.items()]
        answer+='\nهنوز پشتیبانی اجرایی نشده/خارج از مجوز فعلی برنامه: '+('، '.join(pending) if pending else 'منبع تکمیلی ثبت‌شده‌ای نداریم')+'.'
        answer+='\nوجود metadata، دسترسی SELECT را ثابت نمی‌کند؛ وضعیت SELECT منابع غیرفعال از این پاسخ احراز نمی‌شود. سایر حوزه‌ها خارج از دامنه MVP فروش و تیکت‌اند. شناخت منبع نیز پشتیبانی از همه سؤال‌ها یا JOINهای آن نیست.'
    else:
        spec=snapshot.sources.get(entity,{})
        definitions=[]
        for column,info in spec.get('option_values',{}).items():
            if column not in spec.get('columns',()) or info.get('status')!='observed_metadata_unambiguous':continue
            for option in info.get('values',()):
                if contains(question,option['label']):definitions.append(f'«{option["label"]}» برچسب ثبت‌شدهٔ {column} با کد {option["value"]} برای همین موجودیت است.')
        answer=(' '.join(definitions)+' این برچسب به‌تنهایی اثبات فروش قطعی، دریافت وجه یا تعریف مالی سازمان نیست.' if definitions else
            'تعریف معتبر و مشخصی برای این مفهوم در کاتالوگ فعلی ثبت نشده است؛ تعریف سازمانی قطعی ساخته نشد.')
        if not definitions:status='clarify';reason='concept_definition_missing'
    return dict(answer=answer,kind='clarification' if status!='done' else 'general',sources=[dict(type='authorized_catalog',entity=entity)] if entity else [],provider='system',model='catalog',
        meta=dict(status=status,reason=reason,source_type=source,response_source=source,route=route,entity=entity,query_executed=False,request_id=rid))
