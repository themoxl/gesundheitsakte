"""Partial dates ("2019", "2019-03", "2019-03-12") as printed in letters: onset/resolution are often only
known to the year or month. Stored as ISO strings; ``partial_start`` gives the first day for sorting and
the timeline. Kept inside the module on purpose (modules never import each other)."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated

from pydantic import BeforeValidator

_ISO = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?$")
_GERMAN = re.compile(r"^(?:(\d{1,2})\.)?(\d{1,2})[./](\d{4})$")  # 12.03.2019 | 03.2019 | 03/2019


def normalize_partial(value: object) -> str | None:
    """Accept ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD`` and German ``MM.YYYY`` / ``DD.MM.YYYY``; else ValueError."""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    year: int
    month: int | None = None
    day: int | None = None
    if match := _ISO.match(text):
        year = int(match.group(1))
        month = int(match.group(2)) if match.group(2) else None
        day = int(match.group(3)) if match.group(3) else None
    elif match := _GERMAN.match(text):
        day = int(match.group(1)) if match.group(1) else None
        month, year = int(match.group(2)), int(match.group(3))
    else:
        raise ValueError("partial date must be YYYY, YYYY-MM or YYYY-MM-DD")
    if not 1800 <= year <= 2200:
        raise ValueError("year out of range")
    if month is None:
        return f"{year:04d}"
    if not 1 <= month <= 12:
        raise ValueError("invalid month")
    if day is None:
        return f"{year:04d}-{month:02d}"
    return date(year, month, day).isoformat()  # raises ValueError for 2019-02-30


PartialDate = Annotated[str | None, BeforeValidator(normalize_partial)]


def partial_start(value: str | None) -> date | None:
    """First day of the period: ``"2019"`` -> 2019-01-01, ``"2019-03"`` -> 2019-03-01."""
    if not value:
        return None
    parts = [int(p) for p in value.split("-")]
    return date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)


def is_future(value: str | None, today: date) -> bool:
    start = partial_start(value)
    return start is not None and start > today


def format_partial(value: str | None, lang: str = "de") -> str:
    """``"2019-03"`` -> ``"03/2019"`` (de) / ``"2019-03"`` (en); full dates as ``12.03.2019``."""
    if not value:
        return ""
    parts = value.split("-")
    if lang != "de":
        return value
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[1]}/{parts[0]}"
    return f"{parts[2]}.{parts[1]}.{parts[0]}"
