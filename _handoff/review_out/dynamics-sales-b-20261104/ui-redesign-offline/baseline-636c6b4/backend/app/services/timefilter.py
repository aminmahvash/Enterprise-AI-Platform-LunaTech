"""Authoritative Tehran-aware date-range resolution for incident chat.

Date semantics (Phase 3, documented choice): textual ``N روز اخیر`` means N
calendar days including today (``[today-N+1, tomorrow)`` half-open), e.g.
«3 روز اخیر» on 2026-09-20 covers 09-18/19/20. SQL predicates always use the
half-open form; user-facing display renders the inclusive end date. UI
dropdown presets (``7d``/``30d``/...) keep their established pinned
``[today-N, tomorrow)`` policy and are out of scope here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from app.core.text_normalization import normalize_text, quote_aware_detection


TEHRAN = ZoneInfo("Asia/Tehran")
_TRANSLATE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

RANGE_OPTIONS = {
    "7d": "۱ هفته اخیر",
    "30d": "۱ ماه اخیر",
    "90d": "۳ ماه اخیر",
    "365d": "۱ سال اخیر",
    "all": "همه بازه‌ها",
}


@dataclass(frozen=True)
class EffectiveRange:
    """Half-open ``[start, end)`` range used directly by SQL predicates."""

    start: date | None
    end: date | None
    label: str = ""
    explicit: bool = False
    empty: bool = False
    needs_clarification: bool = False

    @property
    def start_iso(self) -> str | None:
        return self.start.isoformat() if self.start else None

    @property
    def end_iso(self) -> str | None:
        return self.end.isoformat() if self.end else None

    def display(self) -> str:
        if not self.start or not self.end:
            return ""
        # Render the inclusive end date: the stored end is exclusive, so the
        # last covered calendar day is end - 1. This keeps «3 روز اخیر»
        # showing exactly three dates instead of an apparent four-day span.
        inclusive_end = self.end - timedelta(days=1)
        suffix = f" ({self.label})" if self.label else ""
        return f"بازه مؤثر: {self.start.isoformat()} تا {inclusive_end.isoformat()}{suffix}"


def tehran_today() -> date:
    return datetime.now(TEHRAN).date()


def _norm(text: str) -> str:
    return normalize_text(text)


def temporal_text(question):
    q = _norm(question)
    q = quote_aware_detection(q)
    q = re.sub(r'(?<!\w)(?:شرکت|مشتری)\s+(?:امروز|دیروز|فردا)(?!\w)', '', q)
    if re.search(r'چیست|یعنی|مفهوم|تعریف',q) and not re.search(r'فهرست|نمایش|نشان|بشمار|چند|تعداد',q):
        return ''
    return q


def has_temporal_filter(question):
    q = temporal_text(question)
    return bool(re.search(r'(?<!\w)(?:امروز|دیروز|فردا|پریروز|امسال|اخیرا|اخیراً|'
        r'(?:این|هفته|ماه|سال|روز)\s+(?:هفته|ماه|سال|اخیر|گذشته|پیش|قبل)|'
        r'\d+\s*روز\s*(?:اخیر|گذشته|قبل|پیش)|در این مدت)(?!\w)|\b20\d{2}(?:-\d{2}-\d{2})?\b',q))


def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_days = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy, gy = 979, gy - 1600
    else:
        jy, gy = 0, gy - 621
    gy2 = gy + 1 if gm > 2 else gy
    days = 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 - 80 + gd + g_days[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def _jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33 + 3) // 4) + jd
    days += (jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = gy % 4 == 0 and (gy % 100 != 0 or gy % 400 == 0)
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    for length in month_days:
        if gd <= length:
            break
        gd -= length
        gm += 1
    return date(gy, gm, gd)


# Named Persian months, 1-indexed. Single source of truth for named-month
# resolution and for excluding date/month words from entity candidates.
JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)


def _canon_month(name: str) -> str:
    return name.replace("آ", "ا").replace("ي", "ی").replace("ك", "ک")


# Matching is done on a canonical form (آ→ا, ي→ی, ك→ک) so «آبان»/«ابان» and
# «شهريور»/«شهریور» compare equal.
_JALALI_MONTH_INDEX = {_canon_month(m): i + 1 for i, m in enumerate(JALALI_MONTHS)}
_JALALI_MONTH_DISPLAY = {i + 1: m for i, m in enumerate(JALALI_MONTHS)}
# بعد — مرز کلمه در دو طرف (\b با حروف فارسی درست کار می‌کند):
_JALALI_MONTH_RE = re.compile(r"\b(?:" + "|".join(re.escape(_canon_month(m)) for m in JALALI_MONTHS) + r")\b")
_JALALI_MONTH_ALT = "|".join(re.escape(_canon_month(m)) for m in JALALI_MONTHS)


_MONTH_COMPOUND_RE = re.compile(
    r"\b(" + "|".join(re.escape(_canon_month(m)) for m in JALALI_MONTHS) + r")ماه\b"
)


def _month_norm(text: str) -> str:
    """Normalize for month-name matching (digits, ZWNJ, ي/ك, leading آ)."""
    t = (
        (text or "")
        .translate(_TRANSLATE)
        .lower()
        .replace("\u200c", " ")
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("آ", "ا")
    )
    return _MONTH_COMPOUND_RE.sub(r"\1 ماه", t)


def _next_month(year: int, month: int) -> tuple[int, int]:
    if month >= 12:
        return year + 1, 1
    return year, month + 1


def _rolling_month_count(q: str) -> int | None:
    """Number of calendar months in a rolling «N ماه» phrase, or ``None``.

    Covers «N ماه [اخیر/گذشته]», «این N ماه»، and a bare «ماه اخیر» (N=1). A
    named-month phrase («در ماه شهریور») and «این ماه» (no number, no اخیر) are
    excluded so they fall through to the other branches.
    """
    m = re.search(
        r"(?:این[\s\u200c]*|اینا[\s\u200c]*)?(\d{1,2})[\s\u200c]*ماه"
        r"(?![\s\u200c]*(?:" + _JALALI_MONTH_ALT + r"))",
        q,
    )
    if m and m.group(1):
        return max(1, min(int(m.group(1)), 24))
    if re.search(r"ماه[\s\u200c]*اخیر", q):
        return 1
    return None


def jalali_month_range(question: str, today: date | None = None) -> EffectiveRange | None:
    """Resolve questions naming Persian months to a half-open range.

    Handles «از اول X تا امروز», «در ماه X», «X گذشته», «از X تا Y» and
    «N ماه اخیر». Month boundaries use the existing Jalali rules (31/30/29-30)
    via :func:`_jalali_to_gregorian`. Returns ``None`` when no month is named.
    """
    today = today or tehran_today()
    q = _month_norm(question)
    tomorrow = today + timedelta(days=1)
    jy, jm, _jd = _gregorian_to_jalali(today.year, today.month, today.day)

    # Rolling N-calendar-month window: «۳ ماه اخیر», «این ۳ ماه», «ماه اخیر».
    # One canonical calendar formula (start at the first of month N-1 back).
    rolling = _rolling_month_count(q)
    if rolling:
        months = max(1, min(rolling, 24))
        start_year, start_month = jy, jm
        for _ in range(months - 1):
            start_year, start_month = start_year, start_month - 1
            if start_month < 1:
                start_year, start_month = start_year - 1, 12
        start = _jalali_to_gregorian(start_year, start_month, 1)
        return EffectiveRange(start, tomorrow, f"{months} ماه", explicit=True)

    ordered = list(_JALALI_MONTH_RE.finditer(q))
    if not ordered:
        return None

    explicit_year_match = re.search(r"\b(1[34]\d{2})\b", q)
    explicit_year = int(explicit_year_match.group(1)) if explicit_year_match else None

    def month_start(year: int, mi: int) -> date:
        return _jalali_to_gregorian(year, mi, 1)

    def to_year(mi: int) -> int:
        if explicit_year is not None:
            return explicit_year
        # A month that has not happened yet in the current Jalali year must be
        # last year's (e.g. «از اول دی تا امروز» in شهریور).
        return jy if mi <= jm else jy - 1

    # "از اول X تا امروز/کنون/الان" or "از X تا امروز".
    if re.search(r"تا[\s\u200c]*(?:امروز|امشب|الان|حالا|کنون|الآن)", q):
        mi = _JALALI_MONTH_INDEX[ordered[-1].group(0)]
        start = month_start(to_year(mi), mi)
        return EffectiveRange(start, tomorrow, f"{_JALALI_MONTH_DISPLAY[mi]} تا امروز", explicit=True)

    # Explicit month structures:
    # 1) "در [ماه] X" (excluding entity prefixes "در شرکت X", "در گروه X", "در سازمان X")
    # 2) "X ماه" / "X‌ماه" / "Xماه"
    in_month = re.search(
        r"(?:(?<!شرکت )(?<!گروه )(?<!سازمان )\bدر\s*(?:ماه\s*)?(" + _JALALI_MONTH_ALT + r")\b)"
        r"|(?:\b(" + _JALALI_MONTH_ALT + r")\s*ماه\b)",
        q,
    )
    if in_month:
        raw_m = in_month.group(1) or in_month.group(2)
        mi = _JALALI_MONTH_INDEX[raw_m]
        start = month_start(to_year(mi), mi)
        ny, nm = _next_month(to_year(mi), mi)
        end = month_start(ny, nm)
        return EffectiveRange(start, end, f"ماه {_JALALI_MONTH_DISPLAY[mi]}", explicit=True)

    # "از X تا Y" (two named months in the same sentence).
    if len(ordered) >= 2:
        xi = _JALALI_MONTH_INDEX[ordered[0].group(0)]
        yi = _JALALI_MONTH_INDEX[ordered[1].group(0)]
        start = month_start(to_year(xi), xi)
        end_year = to_year(xi) if yi >= xi else to_year(xi) + 1
        end = month_start(end_year, yi)
        return EffectiveRange(start, end, f"{_JALALI_MONTH_DISPLAY[xi]} تا {_JALALI_MONTH_DISPLAY[yi]}", explicit=True)

    # "X گذشته" / "X سال گذشته" -> a past occurrence of month X.
    if re.search(r"(?:سال[\s\u200c]*)?گذشته", q):
        mi = _JALALI_MONTH_INDEX[ordered[0].group(0)]
        year = jy if mi < jm else jy - 1
        start = month_start(year, mi)
        ny, nm = _next_month(year, mi)
        end = month_start(ny, nm)
        return EffectiveRange(start, end, f"{_JALALI_MONTH_DISPLAY[mi]} گذشته", explicit=True)

    # «از X» با یک ماهِ واحد و بدون «تا» -> به‌طور ضمنی «تا امروز».
    # بعد:
    if re.search(r"(?:^|\s)از(?:\s|$)", q) and len(ordered) == 1:
        mi = _JALALI_MONTH_INDEX[ordered[0].group(0)]
        start = month_start(to_year(mi), mi)
        return EffectiveRange(start, tomorrow, f"{_JALALI_MONTH_DISPLAY[mi]} تا امروز", explicit=True)

    return None


def ui_range(key: str | None, today: date | None = None) -> EffectiveRange:
    today = today or tehran_today()
    key = (key or "all").strip().lower()
    if key in {"", "all"}:
        return EffectiveRange(None, None)
    days = {"7d": 7, "30d": 30, "90d": 90, "365d": 365}.get(key)
    if days is None:
        return EffectiveRange(None, None)
    return EffectiveRange(today - timedelta(days=days), today + timedelta(days=1), RANGE_OPTIONS[key])


def text_range(question: str, today: date | None = None, *, week_start: int = 5,whole_period: bool = False) -> EffectiveRange:
    """Resolve the product's fixed Persian textual range contract."""
    today = today or tehran_today()
    if type(week_start) is not int or week_start not in range(7):
        raise ValueError("Invalid week start")
    q = temporal_text(question)
    tomorrow = today + timedelta(days=1)
    # Named-months ranges («از اول شهریور تا امروز») must win over a bare
    # «امروز»/«دیروز» token embedded inside the phrase.
    named_month = jalali_month_range(q, today)
    if named_month and named_month.start:
        return named_month
    if re.search(r"\bامروز\b", q):
        return EffectiveRange(today, tomorrow, "امروز", explicit=True)
    if re.search(r'(?<!\w)دیروز(?!\w)', q):
        return EffectiveRange(today - timedelta(days=1), today, "دیروز", explicit=True)
    # Specific rolling phrases must precede the calendar-period checks.
    if re.search(r"(?:یک|1)\s*هفته|هفته\s*اخیر|7\s*روز\s*(?:اخیر|گذشته)", q):
        return EffectiveRange(today - timedelta(days=7), tomorrow, "۱ هفته اخیر", explicit=True)
    if re.search(r"(?:یک|1)\s*ماه\s*(?:اخیر|گذشته)?|این\s+یک\s+ماه|ماه\s*اخیر", q):
        return EffectiveRange(today - timedelta(days=30), tomorrow, "۱ ماه اخیر", explicit=True)
    if "این هفته" in q:
        # Python Monday=0 ... Saturday=5.
        week_first = today - timedelta(days=(today.weekday() - week_start) % 7)
        return EffectiveRange(week_first, week_first+timedelta(days=7) if whole_period else tomorrow, "این هفته", explicit=True)
    if "این ماه" in q:
        jy, jm, _jd = _gregorian_to_jalali(today.year, today.month, today.day)
        ny,nm=_next_month(jy,jm)
        return EffectiveRange(_jalali_to_gregorian(jy, jm, 1), _jalali_to_gregorian(ny,nm,1) if whole_period else tomorrow, "این ماه", explicit=True)
    match = re.search(r"([0-9]{1,3})\s*روز\s*(?:اخیر|گذشته|قبل|پیش)", q)
    if match:
        days = max(1, min(int(match.group(1)), 999))
        # N calendar days including today: [today-N+1, tomorrow).
        return EffectiveRange(today - timedelta(days=days - 1), tomorrow, f"{days} روز اخیر", explicit=True)
    if "امسال" in q or "این سال" in q:
        return EffectiveRange(today.replace(month=1, day=1), tomorrow, "امسال", explicit=True)
    year_match = re.search(r"\b(20\d{2})\b", q)
    if year_match:
        year = int(year_match.group(1))
        return EffectiveRange(date(year, 1, 1), date(year + 1, 1, 1), f"سال {year}", explicit=True)
    return EffectiveRange(None, None, needs_clarification=has_temporal_filter(question))


def resolve_effective_range(
    question: str,
    key: str | None,
    today: date | None = None,
    custom_start: date | str | None = None,
    custom_end: date | str | None = None,
    *, week_start: int = 5,whole_period: bool = False,
) -> EffectiveRange:
    today = today or tehran_today()
    textual = text_range(question, today, week_start=week_start,whole_period=whole_period)
    if textual.needs_clarification:
        return textual
    if custom_start and custom_end:
        try:
            cs = custom_start if isinstance(custom_start, date) else date.fromisoformat(str(custom_start)[:10])
            ce_inclusive = custom_end if isinstance(custom_end, date) else date.fromisoformat(str(custom_end)[:10])
            ce_exclusive = ce_inclusive + timedelta(days=1)
            selected = EffectiveRange(cs, ce_exclusive, f"{cs.isoformat()} تا {ce_inclusive.isoformat()}", explicit=True)
        except Exception:
            selected = ui_range(key, today)
    else:
        selected = ui_range(key, today)
    q = _norm(question)
    if textual.start and selected.start:
        start = max(textual.start, selected.start)
        end = min(textual.end, selected.end)
        label = textual.label if (start, end) == (textual.start, textual.end) else f"اشتراک {textual.label} و {selected.label}"
        return EffectiveRange(start, end, label, explicit=True, empty=start >= end)
    if textual.start:
        return textual
    if selected.start:
        return selected
    if "در این مدت" in q:
        return EffectiveRange(None, None, needs_clarification=True)
    return EffectiveRange(None, None)


# Compatibility helpers for SQL-RAG callers, whose metadata bounds are inclusive.
def range_to_dates(key: str, today: date | None = None) -> tuple[str | None, str | None]:
    value = ui_range(key, today)
    if not value.start or not value.end:
        return None, None
    return value.start_iso, (value.end - timedelta(days=1)).isoformat()


def detect_time_range(question: str, today: date | None = None) -> tuple[str | None, str | None]:
    value = text_range(question, today)
    if not value.start or not value.end:
        return None, None
    return value.start_iso, (value.end - timedelta(days=1)).isoformat()
