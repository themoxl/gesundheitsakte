"""Tolerant timestamp parsing for integration payloads (ISO 8601, ``2026-01-01 08:00:00 +0100``, epoch)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.i18n import DISPLAY_TZ

_FORMATS = ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M %z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S")


def parse_timestamp(value: Any) -> datetime | None:
    """Aware datetime or ``None``. Naive values are read as Europe/Berlin; numbers as epoch (s or ms)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=DISPLAY_TZ)
    if isinstance(value, int | float):
        seconds = float(value) / 1000 if value > 10_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        moment = None
        for fmt in _FORMATS:
            try:
                moment = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=DISPLAY_TZ)
