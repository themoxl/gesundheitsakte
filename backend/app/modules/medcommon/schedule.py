"""Dose schedule as printed on a Medikationsplan (BMP): morgens - mittags - abends - zur Nacht.

Values are kept as written ("1", "1/2", "½", "0,5"). :func:`daily_amount` sums them for the
"Reichweite" (days of supply); free-text schedules, ranges ("1-2") and as-needed medication have no daily
amount. This is arithmetic on what was prescribed, never a dosing suggestion.
"""

from __future__ import annotations

import re
from fractions import Fraction

_UNICODE_FRACTIONS = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
_NUMBER = re.compile(r"^\d+(?:[.,]\d+)?$")
_FRACTION = re.compile(r"^(\d+)/(\d+)$")
_MIXED = re.compile(r"^(\d+)\s+(\d+)/(\d+)$")
SLOTS = ("morning", "midday", "evening", "night")


def parse_dose(text: str | None) -> Fraction | None:
    """``"1/2"`` -> 1/2, ``"0,5"`` -> 1/2, ``"1 ½"`` -> 3/2, ``""``/``None`` -> 0. Unparsable -> ``None``."""
    if text is None:
        return Fraction(0)
    value = text.strip()
    for char, replacement in _UNICODE_FRACTIONS.items():
        value = value.replace(char, f" {replacement}")
    value = re.sub(r"\s+", " ", value).strip()
    if value in ("", "-", "0"):
        return Fraction(0)
    if _NUMBER.match(value):
        return Fraction(value.replace(",", "."))
    match = _FRACTION.match(value)
    if match and int(match.group(2)) != 0:
        return Fraction(int(match.group(1)), int(match.group(2)))
    match = _MIXED.match(value)
    if match and int(match.group(3)) != 0:
        return int(match.group(1)) + Fraction(int(match.group(2)), int(match.group(3)))
    return None


def schedule_label(morning: str | None, midday: str | None, evening: str | None, night: str | None) -> str:
    """``"1-0-1/2-0"`` (empty slots as ``0``)."""
    return "-".join((v or "0").strip() or "0" for v in (morning, midday, evening, night))


def daily_amount(
    morning: str | None,
    midday: str | None,
    evening: str | None,
    night: str | None,
    weekday: int | None = None,
) -> float | None:
    """Sum of the four slots (per day; with a weekday = once a week -> divided by 7). ``None`` if a slot is
    not a plain number or everything is zero."""
    total = Fraction(0)
    for value in (morning, midday, evening, night):
        parsed = parse_dose(value)
        if parsed is None:
            return None
        total += parsed
    if total <= 0:
        return None
    if weekday:
        total /= 7
    return float(total)
