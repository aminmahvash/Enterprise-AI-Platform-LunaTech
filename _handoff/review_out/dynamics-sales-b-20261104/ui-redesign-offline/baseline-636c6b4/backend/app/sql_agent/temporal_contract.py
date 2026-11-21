"""Named-zone conversion; Dynamics CRM datetimes are UTC, converted from Asia/Tehran."""
from datetime import datetime, date, time, timezone, timedelta
from zoneinfo import ZoneInfo
from app.services.timefilter import _gregorian_to_jalali, _jalali_to_gregorian

def calculate_temporal_bounds(period, *, now=None, n_days=None, gregorian=False, utc=True):
    """Calculate half-open temporal interval based on Asia/Tehran wall-clock and convert to UTC for SQL.

    Allowed intervals:
    - today: نیمه‌شب امروز تا اکنون
    - yesterday: نیمه‌شب دیروز تا نیمه‌شب امروز
    - this_week: شنبهٔ جاری، نیمه‌شب تا اکنون
    - last_week: شنبهٔ قبل، نیمه‌شب تا شنبهٔ جاری، نیمه‌شب
    - this_month: اول ماه شمسی جاری تا اکنون
    - last_month: اول ماه شمسی قبل تا اول ماه شمسی جاری
    - this_year: اول فروردین سال شمسی جاری تا اکنون
    - recent_days: نیمه‌شب N−1 روز قبل تا اکنون
    """
    if now is None:
        instant = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        instant = now.replace(tzinfo=timezone.utc)
    else:
        instant = now.astimezone(timezone.utc)

    zone = ZoneInfo('Asia/Tehran')
    tehran_dt = instant.astimezone(zone)
    today = tehran_dt.date()

    p = (period or '').lower().strip()
    if p in ('today', 'امروز'):
        start_t = datetime.combine(today, time.min, tzinfo=zone)
        end_t = tehran_dt
    elif p in ('yesterday', 'دیروز'):
        start_t = datetime.combine(today - timedelta(days=1), time.min, tzinfo=zone)
        end_t = datetime.combine(today, time.min, tzinfo=zone)
    elif p in ('this_week', 'week', 'این هفته', 'این هقته', 'هفته جاری', 'هفته کنونی'):
        days_since_sat = (today.weekday() - 5) % 7
        sat = today - timedelta(days=days_since_sat)
        start_t = datetime.combine(sat, time.min, tzinfo=zone)
        end_t = tehran_dt
    elif p in ('last_week', 'هفته قبل', 'هفته گذشته', 'هفته پیش'):
        days_since_sat = (today.weekday() - 5) % 7
        sat = today - timedelta(days=days_since_sat)
        start_t = datetime.combine(sat - timedelta(days=7), time.min, tzinfo=zone)
        end_t = datetime.combine(sat, time.min, tzinfo=zone)
    elif p in ('this_month', 'month', 'این ماه', 'ماه جاری', 'ماه کنونی'):
        if gregorian:
            start_t = datetime.combine(date(today.year, today.month, 1), time.min, tzinfo=zone)
            end_t = tehran_dt
        else:
            jy, jm, jd = _gregorian_to_jalali(today.year, today.month, today.day)
            start_greg = _jalali_to_gregorian(jy, jm, 1)
            start_t = datetime.combine(start_greg, time.min, tzinfo=zone)
            end_t = tehran_dt
    elif p in ('last_month', 'ماه قبل', 'ماه گذشته', 'ماه پیش'):
        if gregorian:
            prev_y, prev_m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
            start_t = datetime.combine(date(prev_y, prev_m, 1), time.min, tzinfo=zone)
            end_t = datetime.combine(date(today.year, today.month, 1), time.min, tzinfo=zone)
        else:
            jy, jm, jd = _gregorian_to_jalali(today.year, today.month, today.day)
            prev_jy, prev_jm = (jy - 1, 12) if jm == 1 else (jy, jm - 1)
            start_greg = _jalali_to_gregorian(prev_jy, prev_jm, 1)
            end_greg = _jalali_to_gregorian(jy, jm, 1)
            start_t = datetime.combine(start_greg, time.min, tzinfo=zone)
            end_t = datetime.combine(end_greg, time.min, tzinfo=zone)
    elif p in ('this_year', 'year', 'امسال', 'سال جاری', 'سال کنونی'):
        if gregorian:
            start_t = datetime.combine(date(today.year, 1, 1), time.min, tzinfo=zone)
            end_t = tehran_dt
        else:
            jy, jm, jd = _gregorian_to_jalali(today.year, today.month, today.day)
            start_greg = _jalali_to_gregorian(jy, 1, 1)
            start_t = datetime.combine(start_greg, time.min, tzinfo=zone)
            end_t = tehran_dt
    elif p in ('recent_days', 'days') or (isinstance(n_days, int) and n_days > 0):
        n = max(1, int(n_days or 1))
        start_t = datetime.combine(today - timedelta(days=n - 1), time.min, tzinfo=zone)
        end_t = tehran_dt
    else:
        raise ValueError('TEMPORARY_PERIOD_UNSUPPORTED')

    if utc:
        start_val = start_t.astimezone(timezone.utc).replace(tzinfo=None)
        end_val = end_t.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        start_val = start_t.replace(tzinfo=None)
        end_val = end_t.replace(tzinfo=None)

    class Bounds(tuple):
        @property
        def start_tehran(self): return start_t
        @property
        def end_tehran(self): return end_t
        @property
        def start_utc(self): return start_t.astimezone(timezone.utc).replace(tzinfo=None)
        @property
        def end_utc(self): return end_t.astimezone(timezone.utc).replace(tzinfo=None)

    return Bounds((start_val, end_val))

def temporary_incident_bounds(period, *, now=None, n_days=None, gregorian=False, utc=True):
    return calculate_temporal_bounds(period, now=now, n_days=n_days, gregorian=gregorian, utc=utc)

def utc_bounds(value):
    zone = ZoneInfo('Asia/Tehran')
    def convert(day): return datetime.combine(day, time.min, zone).astimezone(timezone.utc).replace(tzinfo=None)
    return convert(value.start), convert(value.end)

def format_temporal_display(value, is_date_only=False):
    """Render a datetime or DateOnly value.
    - Database datetime fields are UTC and must be converted to Asia/Tehran for display in Solar Hijri (Shamsi).
    - DateOnly fields are NOT timezone-converted.
    """
    if value is None:
        return ""
    if is_date_only:
        if isinstance(value, str):
            try:
                y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
                jy, jm, jd = _gregorian_to_jalali(y, m, d)
                return f"{jy:04d}/{jm:02d}/{jd:02d}"
            except Exception:
                return str(value)[:10]
        if isinstance(value, (datetime, date)):
            jy, jm, jd = _gregorian_to_jalali(value.year, value.month, value.day)
            return f"{jy:04d}/{jm:02d}/{jd:02d}"
        return str(value)[:10]

    if isinstance(value, str):
        cleaned = value.strip()
        if 'T' in cleaned or (' ' in cleaned and ':' in cleaned):
            try:
                iso_str = cleaned.replace('Z', '+00:00')
                dt = datetime.fromisoformat(iso_str)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                value = dt
            except Exception:
                return cleaned
        else:
            return cleaned

    if isinstance(value, datetime):
        raw = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        tehran_dt = raw.astimezone(ZoneInfo('Asia/Tehran'))
        jy, jm, jd = _gregorian_to_jalali(tehran_dt.year, tehran_dt.month, tehran_dt.day)
        return f"{jy:04d}/{jm:02d}/{jd:02d} {tehran_dt.strftime('%H:%M')}"
    if isinstance(value, date):
        jy, jm, jd = _gregorian_to_jalali(value.year, value.month, value.day)
        return f"{jy:04d}/{jm:02d}/{jd:02d}"
    return str(value)

def display_created(value, spec):
    if spec.get('temporary_raw_day', {}).get('enabled'):
        return value
    if spec.get('crm_semantics', {}).get('timezone') != 'UTC':
        return value
    if not value:
        return value
    try:
        raw = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if raw.tzinfo is None:
            raw = raw.replace(tzinfo=timezone.utc)
        return raw.astimezone(ZoneInfo('Asia/Tehran')).isoformat()
    except (ValueError, TypeError):
        return value

