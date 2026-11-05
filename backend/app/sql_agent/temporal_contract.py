"""Named-zone conversion; technical UTC proof remains a per-source guard."""
from datetime import datetime,date,time,timezone
from zoneinfo import ZoneInfo

def temporary_incident_bounds(period,*,now=None):
    """Owner-selected Tehran wall-clock calendar, not source timezone proof."""
    from datetime import timedelta
    if period not in ('today','yesterday','this_month','month','this_year','year'):
        raise ValueError('TEMPORARY_PERIOD_UNSUPPORTED')
    instant=now or datetime.now(timezone.utc)
    if instant.tzinfo is None:raise ValueError('AWARE_NOW_REQUIRED')
    tehran_dt=instant.astimezone(ZoneInfo('Asia/Tehran'))
    day=tehran_dt.date()
    if period=='today':
        return datetime.combine(day,time.min),datetime.combine(day+timedelta(days=1),time.min)
    if period=='yesterday':
        day-=timedelta(days=1)
        return datetime.combine(day,time.min),datetime.combine(day+timedelta(days=1),time.min)
    if period in ('this_month','month'):
        start_month=datetime(day.year,day.month,1,0,0,0)
        end_month=datetime(day.year+1,1,1,0,0,0) if day.month==12 else datetime(day.year,day.month+1,1,0,0,0)
        return start_month,end_month
    if period in ('this_year','year'):
        start_year=datetime(day.year,1,1,0,0,0)
        end_year=datetime(day.year+1,1,1,0,0,0)
        return start_year,end_year

def utc_bounds(value):
    zone=ZoneInfo('Asia/Tehran')
    def convert(day):return datetime.combine(day,time.min,zone).astimezone(timezone.utc).replace(tzinfo=None)
    return convert(value.start),convert(value.end)

def format_temporal_display(value, is_date_only=False):
    """Temporary time rule:
    - Database datetime fields are UTC and must be converted to Asia/Tehran for display.
    - DateOnly fields are NOT converted.
    """
    if value is None:return ""
    if is_date_only or (isinstance(value, date) and not isinstance(value, datetime)):
        return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]
    if isinstance(value, datetime):
        raw=value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return raw.astimezone(ZoneInfo('Asia/Tehran')).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, str):
        cleaned=value.strip()
        if not is_date_only and ('T' in cleaned or (' ' in cleaned and ':' in cleaned)):
            try:
                iso_str=cleaned.replace('Z','+00:00')
                dt=datetime.fromisoformat(iso_str)
                if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(ZoneInfo('Asia/Tehran')).strftime("%Y-%m-%d %H:%M")
            except Exception:
                return value
        return cleaned[:10] if is_date_only else cleaned
    return str(value)

def display_created(value,spec):
    if spec.get('temporary_raw_day',{}).get('enabled'):return value
    if spec.get('crm_semantics',{}).get('timezone')!='UTC':return value
    if not value:return value
    try:
        raw=value if isinstance(value,datetime) else datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if raw.tzinfo is None:raw=raw.replace(tzinfo=timezone.utc)
        return raw.astimezone(ZoneInfo('Asia/Tehran')).isoformat()
    except (ValueError,TypeError):return value
