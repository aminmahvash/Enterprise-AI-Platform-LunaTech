"""Named-zone conversion; technical UTC proof remains a per-source guard."""
from datetime import datetime,time,timezone
from zoneinfo import ZoneInfo

def temporary_incident_bounds(period,*,now=None):
    """Owner-selected Tehran wall-clock calendar, not source timezone proof."""
    from datetime import timedelta
    if period not in ('today','yesterday'):raise ValueError('TEMPORARY_PERIOD_UNSUPPORTED')
    instant=now or datetime.now(timezone.utc)
    if instant.tzinfo is None:raise ValueError('AWARE_NOW_REQUIRED')
    day=instant.astimezone(ZoneInfo('Asia/Tehran')).date()
    if period=='yesterday':day-=timedelta(days=1)
    return datetime.combine(day,time.min),datetime.combine(day+timedelta(days=1),time.min)

def utc_bounds(value):
    zone=ZoneInfo('Asia/Tehran')
    def convert(day):return datetime.combine(day,time.min,zone).astimezone(timezone.utc).replace(tzinfo=None)
    return convert(value.start),convert(value.end)

def display_created(value,spec):
    if spec.get('temporary_raw_day',{}).get('enabled'):return value
    if spec.get('crm_semantics',{}).get('timezone')!='UTC':return value
    if not value:return value
    try:
        raw=value if isinstance(value,datetime) else datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if raw.tzinfo is None:raw=raw.replace(tzinfo=timezone.utc)
        return raw.astimezone(ZoneInfo('Asia/Tehran')).isoformat()
    except (ValueError,TypeError):return value
