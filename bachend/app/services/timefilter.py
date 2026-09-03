"""Time-range parsing for chat questions.

Two jobs live here:

- :func:`range_to_dates` turns a UI short-cut key (``today``/``7d``/``30d``/
  ``60d``/``all``) into an inclusive ``(start_date, end_date)`` pair of
  ``YYYY-MM-DD`` strings used as hard retrieval bounds.
- :func:`detect_time_range` reads a Persian question and returns the explicit
  time window the user asked for (e.g. "فروش هفته گذشته" -> last 7 days).

The explicit window expressed *in the question* always overrides whatever the
user picked in the UI, per the product requirement.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional

# UI select filter keys -> label (used by the frontend too).
RANGE_OPTIONS = {
    "today": "امروز",
    "7d": "۷ روز اخیر",
    "30d": "۳۰ روز اخیر",
    "60d": "۲ ماه اخیر",
    "all": "همهٔ داده‌ها",
}

# Normalize Arabic/Persian numerals plus "۲"/"2" style durations to ASCII.
_TRANSLATE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _norm(text: str) -> str:
    return text.translate(_TRANSLATE).lower().replace("\u200c", " ")


def _today() -> date:
    return date.today()


def range_to_dates(key: str, today: date | None = None) -> tuple[Optional[str], Optional[str]]:
    """Return inclusive ``(start_date, end_date)`` for a UI range key.

    ``None`` start means "no lower bound" (all data).
    """
    today = today or _today()
    end = today.isoformat()
    key = (key or "all").lower().strip()
    if key == "all":
        return None, None
    if key == "today":
        return today.isoformat(), end
    days = {"7d": 7, "30d": 30, "60d": 60}.get(key)
    if days is None:
        if key.endswith("d"):
            try:
                days = int(key[:-1])
            except ValueError:
                days = None
    if days is None:
        return None, None
    start = (today - timedelta(days=days - 1)).isoformat()
    return start, end


def detect_time_range(question: str, today: date | None = None) -> tuple[Optional[str], Optional[str]]:
    """Detect an explicit time window from a Persian question.

    Returns inclusive ``(start_date, end_date)`` strings, or ``(None, None)``
    when no explicit window is present (so the caller falls back to the UI
    filter).
    """
    if not question or not question.strip():
        return None, None
    today = today or _today()
    q = _norm(question)
    end = today.isoformat()

    # ----- Specific day ----------
    if re.search(r"\bامروز\b", q):
        return today.isoformat(), end
    if "دیروز" in q:
        y = today - timedelta(days=1)
        return y.isoformat(), y.isoformat()

    # ----- Named relative windows (specific overrides generic) ----
    # "دو ماه اخیر / گذشته / قبل" -> 60 days back (inclusive).
    if re.search(r"(دو\s*ماه|۲\s*ماه|2\s*ماه)", q):
        return (today - timedelta(days=59)).isoformat(), end
    if re.search(r"(سه\s*ماه|۳\s*ماه|3\s*ماه)", q):
        return (today - timedelta(days=89)).isoformat(), end
    if re.search(r"(یک\s*ماه|۱\s*ماه|1\s*ماه|یکماه)", q):
        return (today - timedelta(days=29)).isoformat(), end
    if re.search(r"(هفته\s*(گذشته|قبل|پیش)|هفته\s*اخیر|۷\s*روز|7\s*روز|هفت\s*روز|یک\s*هفته|ی هفته)", q):
        return (today - timedelta(days=6)).isoformat(), end
    if regex_n := re.search(r"([0-9]{1,3})\s*روز\s*(اخیر|گذشته|قبل|پیش)", q):
        n = min(int(regex_n.group(1)), 999)
        return (today - timedelta(days=n - 1)).isoformat(), end
    if "این هفته" in q:
        return (today - timedelta(days=6)).isoformat(), end
    if "ماه گذشته" in q or "ماه قبل" in q or "ماه پیش" in q or "ماه اخیر" in q:
        return (today - timedelta(days=29)).isoformat(), end
    if "این ماه" in q:
        month_start = today.replace(day=1)
        return month_start.isoformat(), end
    if "امسال" in q or "این سال" in q:
        return today.replace(month=1, day=1).isoformat(), end

    return None, None
