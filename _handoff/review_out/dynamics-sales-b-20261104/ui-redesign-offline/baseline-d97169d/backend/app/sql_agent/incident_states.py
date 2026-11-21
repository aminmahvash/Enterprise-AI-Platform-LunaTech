"""Question-side state intent and installation-metadata resolution; no I/O."""
import re
from app.core.text_normalization import normalize_text
from app.sql_agent.catalog import CatalogConfigError

ALIASES = {
    'open': ('باز', 'بازها', 'فعال'),
    'closed': ('بسته', 'بسته ها', 'حل شده'),
    'cancelled': ('لغو', 'لغو شد', 'لغو شده', 'لغوشده', 'کنسل شده'),
}
LABELS = {
    'open': ('فعال', 'باز', 'active', 'open'),
    'closed': ('حل شده', 'بسته', 'resolved', 'closed'),
    'cancelled': ('لغو شد', 'لغو شده', 'کنسل شده', 'canceled', 'cancelled'),
}

def requested(question):
    q = normalize_text(re.sub(r'«[^»]*»|"[^"]*"', ' ', question or ''))
    return {key for key, words in ALIASES.items() if any(
        re.search(r'(?<!\w)' + re.escape(word) + r'(?!\w)', q) for word in words)}

def resolve(spec, intents):
    if not intents:
        return ()
    info = spec.get('option_values', {}).get('StateCode', {})
    if 'StateCode' not in spec.get('columns', ()) or info.get('status') != 'observed_metadata_unambiguous':
        raise CatalogConfigError('نگاشت وضعیت کلی تیکت در metadata تأیید نشده است.')
    result = []
    for intent in sorted(intents):
        labels = set(LABELS[intent])
        codes = {v['value'] for v in info.get('values', ())
                 if normalize_text(v['label']).lower() in labels and type(v['value']) is int}
        if len(codes) != 1:
            raise CatalogConfigError('برچسب وضعیت در metadata همین نصب یکتا نیست؛ هیچ داده‌ای خوانده نشد.')
        result.extend(codes)
    return tuple(sorted(set(result)))
