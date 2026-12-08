"""Value normalisation for comparing extracted values with golden values.

Golden values are written as printed on the document ("13,1", "< 0,6", "12.03.2026" or ISO dates).
Extracted values may use a decimal point, numbers instead of strings, ISO dates or slightly different unit
spellings. Nothing here interprets medical meaning - it only makes spellings comparable.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from typing import Any

from rapidfuzz import fuzz

FUZZY_THRESHOLD = 85.0
_COMPARATORS = {"<=": "<=", ">=": ">=", "≤": "<=", "≥": ">=", "<": "<", ">": ">", "=": ""}
_NUMBER_RE = re.compile(r"^[+-]?(\d+([.,]\d+)?|[.,]\d+)$")
_DE_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$|^(\d{1,2})/(\d{4})$")
_DASHES = str.maketrans({"–": "-", "—": "-", "‐": "-", "−": "-", " ": " "})


def norm_key(key: str) -> str:
    """``"raw_name"``, ``"rawName"``, ``"Raw Name"`` -> ``"rawname"``."""
    return re.sub(r"[^a-z0-9]", "", key.casefold())


def is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == [] or value == {}


def norm_text(value: Any) -> str:
    """Case-, whitespace- and dash-insensitive text."""
    text = unicodedata.normalize("NFKC", str(value)).translate(_DASHES).casefold()
    text = re.sub(r"\s+", "", text)
    return text.strip(".:;,*")


def parse_number(value: Any) -> tuple[str, float] | None:
    """``"< 0,6"`` -> ``("<", 0.6)``; ``13.1`` -> ``("", 13.1)``; non-numbers -> ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return "", float(value)
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value).replace(" ", "").replace(" ", "")
    comparator = ""
    for symbol in ("<=", ">=", "≤", "≥", "<", ">", "="):
        if text.startswith(symbol):
            comparator = _COMPARATORS[symbol]
            text = text[len(symbol) :]
            break
    if not _NUMBER_RE.match(text):
        return None
    return comparator, float(text.replace(",", "."))


def parse_range(value: Any) -> tuple[float, float] | None:
    """``"12,0 – 15,4"`` -> ``(12.0, 15.4)``; anything else -> ``None``."""
    if not isinstance(value, str):
        return None
    parts = [p for p in unicodedata.normalize("NFKC", value).translate(_DASHES).replace(" ", "").split("-")]
    if len(parts) != 2:
        return None
    low, high = parse_number(parts[0]), parse_number(parts[1])
    if low is None or high is None or low[0] or high[0]:
        return None
    return low[1], high[1]


def parse_date(value: Any) -> str | None:
    """Normalise dates to ``YYYY-MM-DD`` (or ``YYYY-MM`` for month precision); ``None`` if not a date."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    text = value.strip()
    match = _DE_DATE_RE.match(text)
    if match:
        day, month, year = (int(g) for g in match.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    match = _ISO_DATE_RE.match(text)
    if match:
        rest = text[10:]
        if rest and not re.match(r"^([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$", rest):
            return None
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            return None
    match = _MONTH_RE.match(text)
    if match:
        year, month = (match.group(1), match.group(2)) if match.group(1) else (match.group(4), match.group(3))
        if 1 <= int(month) <= 12:
            return f"{int(year):04d}-{int(month):02d}"
    return None


def norm_unit(value: Any) -> str:
    """Unit spellings: case, spaces, micro sign, UCUM brackets (``mm[Hg]`` = ``mmHg``)."""
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = text.replace("µ", "u").replace("μ", "u").replace("[", "").replace("]", "")
    text = re.sub(r"\s+", "", text)
    return text.replace("²", "2").replace("^", "")


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().casefold() in {"true", "ja", "yes", "1"}:
        return True
    if isinstance(value, str) and value.strip().casefold() in {"false", "nein", "no", "0"}:
        return False
    return None


def _as_list(value: Any) -> list[str] | None:
    if isinstance(value, list):
        return sorted(norm_text(v if not isinstance(v, dict) else next(iter(v.values()), "")) for v in value)
    return None


def values_equal(expected: Any, predicted: Any, mode: str = "exact") -> bool:
    """Compare one golden value with one extracted value.

    ``mode``: ``exact`` (normalised equality; numbers, dates, booleans and lists understood), ``fuzzy``
    (token set ratio >= 85 on normalised text) or ``unit``.
    """
    if is_empty(expected) or is_empty(predicted):
        return is_empty(expected) and is_empty(predicted)
    if mode == "unit":
        return norm_unit(expected) == norm_unit(predicted)
    if isinstance(expected, bool):
        return _as_bool(predicted) is expected
    if isinstance(expected, list):
        if isinstance(predicted, str):
            predicted = [p for p in re.split(r"[,;/]", predicted) if p.strip()]
        expected_list, predicted_list = _as_list(expected), _as_list(predicted)
        return expected_list is not None and expected_list == predicted_list
    expected_date = parse_date(expected) if isinstance(expected, str) else None
    if expected_date is not None:
        predicted_date = parse_date(predicted)
        if predicted_date is None:
            return False
        # a full date matches a month-only expectation of the same month
        return predicted_date == expected_date or (len(expected_date) == 7 and predicted_date[:7] == expected_date)
    expected_number = parse_number(expected)
    if expected_number is not None:
        predicted_number = parse_number(predicted)
        return predicted_number is not None and (
            predicted_number[0] == expected_number[0] and abs(predicted_number[1] - expected_number[1]) < 1e-9
        )
    expected_range = parse_range(expected)
    if expected_range is not None:
        return parse_range(predicted) == expected_range
    if mode == "fuzzy":
        return similarity(expected, predicted) >= FUZZY_THRESHOLD
    return norm_text(expected) == norm_text(predicted)


def similarity(expected: Any, predicted: Any) -> float:
    """0..100 similarity for item matching (exact numbers/dates -> 100 or 0)."""
    if values_equal(expected, predicted):
        return 100.0
    if parse_number(expected) is not None or (isinstance(expected, str) and parse_date(expected) is not None):
        return 0.0
    a = unicodedata.normalize("NFKC", str(expected)).translate(_DASHES).casefold()
    b = unicodedata.normalize("NFKC", str(predicted)).translate(_DASHES).casefold()
    return float(fuzz.token_set_ratio(a, b))
