"""Authoritative Tehran-aware date-range resolution for incident chat."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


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
        # Product examples display the exclusive upper bound.
        suffix = f" ({self.label})" if self.label else ""
        return f"بازه مؤثر: {self.start.isoformat()} تا {self.end.isoformat()}{suffix}"


def tehran_today() -> date:
    return datetime.now(TEHRAN).date()


def _norm(text: str) -> str:
    return (text or "").translate(_TRANSLATE).lower().replace("\u200c", " ")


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


def ui_range(key: str | None, today: date | None = None) -> EffectiveRange:
    today = today or tehran_today()
    key = (key or "all").strip().lower()
    if key in {"", "all"}:
        return EffectiveRange(None, None)
    days = {"7d": 7, "30d": 30, "90d": 90, "365d": 365}.get(key)
    if days is None:
        return EffectiveRange(None, None)
    return EffectiveRange(today - timedelta(days=days), today + timedelta(days=1), RANGE_OPTIONS[key])


def text_range(question: str, today: date | None = None) -> EffectiveRange:
    """Resolve the product's fixed Persian textual range contract."""
    today = today or tehran_today()
    q = _norm(question)
    tomorrow = today + timedelta(days=1)
    if re.search(r"\bامروز\b", q):
        return EffectiveRange(today, tomorrow, "امروز", explicit=True)
    if "دیروز" in q:
        return EffectiveRange(today - timedelta(days=1), today, "دیروز", explicit=True)
    # Specific rolling phrases must precede the calendar-period checks.
    if re.search(r"(?:یک|1)\s*هفته|هفته\s*اخیر|7\s*روز\s*(?:اخیر|گذشته)", q):
        return EffectiveRange(today - timedelta(days=7), tomorrow, "۱ هفته اخیر", explicit=True)
    if re.search(r"(?:یک|1)\s*ماه\s*(?:اخیر|گذشته)?|این\s+یک\s+ماه|ماه\s*اخیر", q):
        return EffectiveRange(today - timedelta(days=30), tomorrow, "۱ ماه اخیر", explicit=True)
    if "این هفته" in q:
        # Python Monday=0 ... Saturday=5.
        saturday = today - timedelta(days=(today.weekday() - 5) % 7)
        return EffectiveRange(saturday, tomorrow, "این هفته", explicit=True)
    if "این ماه" in q:
        jy, jm, _jd = _gregorian_to_jalali(today.year, today.month, today.day)
        return EffectiveRange(_jalali_to_gregorian(jy, jm, 1), tomorrow, "این ماه", explicit=True)
    match = re.search(r"([0-9]{1,3})\s*روز\s*(?:اخیر|گذشته|قبل|پیش)", q)
    if match:
        days = max(1, min(int(match.group(1)), 999))
        return EffectiveRange(today - timedelta(days=days), tomorrow, f"{days} روز اخیر", explicit=True)
    if "امسال" in q or "این سال" in q:
        return EffectiveRange(today.replace(month=1, day=1), tomorrow, "امسال", explicit=True)
    year_match = re.search(r"\b(20\d{2})\b", q)
    if year_match:
        year = int(year_match.group(1))
        return EffectiveRange(date(year, 1, 1), date(year + 1, 1, 1), f"سال {year}", explicit=True)
    return EffectiveRange(None, None)


def resolve_effective_range(question: str, key: str | None, today: date | None = None) -> EffectiveRange:
    today = today or tehran_today()
    textual = text_range(question, today)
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
