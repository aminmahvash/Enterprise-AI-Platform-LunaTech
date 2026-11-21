"""Owner decisions constrain existing sources; they grant no source access."""
from app.core.text_normalization import normalize_text


def incident_open_code(snapshot):
    """D1: open is StateCode 0, only while the observed state map agrees."""
    spec = snapshot.sources.get('incident', {})
    info = spec.get('option_values', {}).get('StateCode', {})
    approved=spec.get('semantic_catalog',{}).get('open_values')
    if approved:
        values=[v['value'] for v in info.get('values',()) if normalize_text(v['label'])=='فعال']
        if len(approved)==1 and tuple(values)==tuple(approved):return approved[0]
    labels = {v['value']: normalize_text(v['label']) for v in info.get('values', ())}
    if ('StateCode' not in spec.get('columns', ()) or len(info.get('values', ())) != 3 or
            info.get('status') != 'observed_metadata_unambiguous' or
            labels != {0: 'فعال', 1: 'حل شده', 2: 'لغو شد'}):
        from app.sql_agent.catalog import CatalogConfigError
        raise CatalogConfigError('نگاشت وضعیت کلی تیکت با قرارداد مصوب باز تطبیق ندارد؛ هیچ پرس‌وجویی اجرا نشد.')
    return 0
