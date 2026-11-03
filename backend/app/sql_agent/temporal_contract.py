"""Named-zone conversion; technical UTC proof remains a per-source guard."""
from datetime import datetime,time,timezone
from zoneinfo import ZoneInfo

def utc_bounds(value):
    zone=ZoneInfo('Asia/Tehran')
    def convert(day):return datetime.combine(day,time.min,zone).astimezone(timezone.utc).replace(tzinfo=None)
    return convert(value.start),convert(value.end)

def display_created(value,spec):
    if spec.get('crm_semantics',{}).get('timezone')!='UTC':return value
    if not value:return value
    try:
        raw=value if isinstance(value,datetime) else datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if raw.tzinfo is None:raw=raw.replace(tzinfo=timezone.utc)
        return raw.astimezone(ZoneInfo('Asia/Tehran')).isoformat()
    except (ValueError,TypeError):return value
