"""Expiry dates of packages.

* Codes carry ``YYMMDD``; ``DD = 00`` means "only the month is known" -> last day of that month with
  precision ``month`` (IFA PPN spec / GS1 General Specifications AI 17).
* Two-digit years use the GS1 sliding window (−49 … +50 years around the current year).
* The *effective* expiry is the earlier of the printed date and ``opened_at + use_within_days`` (the
  "nach Anbruch … verwenden" period printed on the package, entered by the user).
* States: ``expired`` (effective expiry before today), ``soon`` (within :data:`SOON_MONTHS` months),
  ``ok``, ``unknown`` (no date). The 3-month window is a display convention of this app (task spec), not a
  medical threshold; the app never says whether a package is "still usable".
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Literal

ExpiryPrecision = Literal["day", "month"]
ExpiryState = Literal["ok", "soon", "expired", "unknown"]
SOON_MONTHS = 3


class ExpiryError(ValueError):
    pass


def last_day_of_month(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def century_year(yy: int, today: date) -> int:
    """GS1 sliding window: the year closest to ``today`` within −49 … +50 years."""
    current = today.year
    year = current - current % 100 + yy
    if year - current > 50:
        year -= 100
    elif current - year > 49:
        year += 100
    return year


def parse_yymmdd(text: str, today: date) -> tuple[date, ExpiryPrecision]:
    """``"270331"`` -> (2027-03-31, day); ``"270300"`` -> (2027-03-31, month)."""
    if not re.fullmatch(r"\d{6}", text or ""):
        raise ExpiryError("expected YYMMDD")
    yy, mm, dd = int(text[:2]), int(text[2:4]), int(text[4:])
    if not 1 <= mm <= 12:
        raise ExpiryError("month out of range")
    year = century_year(yy, today)
    if dd == 0:
        return last_day_of_month(year, mm), "month"
    try:
        return date(year, mm, dd), "day"
    except ValueError as exc:
        raise ExpiryError("day out of range") from exc


_MONTH_YEAR = re.compile(r"(?<!\d)(0?[1-9]|1[0-2])\s*[./\-]\s*((?:19|20)\d{2}|\d{2})(?!\d)")
_DAY_MONTH_YEAR = re.compile(r"(?<!\d)(0?[1-9]|[12]\d|3[01])\.\s*(0?[1-9]|1[0-2])\.\s*((?:19|20)\d{2}|\d{2})(?!\d)")
_ISO = re.compile(r"(?<!\d)((?:19|20)\d{2})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?(?!\d)")


def parse_expiry_text(text: str | None, today: date) -> tuple[date, ExpiryPrecision] | None:
    """Printed expiry as read from a package ("Verw. bis 03/2027", "EXP 2027-03", "31.03.2027", "03.27").

    Returns ``None`` if nothing date-like is found. Month-only dates become the last day of the month.
    """
    if not text:
        return None
    value = text.strip()
    match = _ISO.search(value)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if match.group(3):
            return date(year, month, int(match.group(3))), "day"
        return last_day_of_month(year, month), "month"
    match = _DAY_MONTH_YEAR.search(value)
    if match:
        day, month, year_text = int(match.group(1)), int(match.group(2)), match.group(3)
        year = int(year_text) if len(year_text) == 4 else century_year(int(year_text), today)
        try:
            return date(year, month, day), "day"
        except ValueError:
            return None
    match = _MONTH_YEAR.search(value)
    if match:
        month, year_text = int(match.group(1)), match.group(2)
        year = int(year_text) if len(year_text) == 4 else century_year(int(year_text), today)
        return last_day_of_month(year, month), "month"
    return None


def effective_expiry(
    expiry: date | None, opened_at: date | None = None, use_within_days: int | None = None
) -> tuple[date | None, Literal["printed", "opened"] | None]:
    """Earlier of printed expiry and ``opened_at + use_within_days``; second value says which applies."""
    after_opening = opened_at + timedelta(days=use_within_days) if opened_at and use_within_days else None
    if expiry is None and after_opening is None:
        return None, None
    if after_opening is not None and (expiry is None or after_opening < expiry):
        return after_opening, "opened"
    return expiry, "printed"


def expiry_state(effective: date | None, today: date, soon_months: int = SOON_MONTHS) -> ExpiryState:
    if effective is None:
        return "unknown"
    if effective < today:
        return "expired"
    if effective <= add_months(today, soon_months):
        return "soon"
    return "ok"
