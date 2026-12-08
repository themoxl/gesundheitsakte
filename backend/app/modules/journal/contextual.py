"""Descriptive statistics around a documented event; no inference from pulse to activity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.observations.models import Observation
from app.core.thea.contract import TheaEntityRef, TheaFact, TheaSource
from app.db import utcnow
from app.i18n import DISPLAY_TZ, format_number
from app.modules.journal.models import JournalEvent
from app.schemas import ApiModel

WindowKey = Literal["before", "during", "after"]
METRIC_CODES = (
    "heart_rate",
    "heart_rate_resting",
    "bp_systolic",
    "bp_diastolic",
    "body_temperature",
    "oxygen_saturation",
    "respiratory_rate",
    "body_weight",
)
LABELS = {
    "de": (
        "Puls",
        "Ruhepuls",
        "Systolischer Blutdruck",
        "Diastolischer Blutdruck",
        "Temperatur",
        "Sauerstoffsättigung",
        "Atemfrequenz",
        "Gewicht",
    ),
    "en": (
        "Heart rate",
        "Resting heart rate",
        "Systolic blood pressure",
        "Diastolic blood pressure",
        "Temperature",
        "Oxygen saturation",
        "Respiratory rate",
        "Weight",
    ),
}
WINDOW_LABELS = {
    "de": {"before": "vor", "during": "während", "after": "nach"},
    "en": {"before": "before", "during": "during", "after": "after"},
}


class JournalMetricStats(ApiModel):
    code: str
    unit: str
    count: int
    mean: float
    min: float
    max: float


class JournalWindowRead(ApiModel):
    key: WindowKey
    start_at: datetime
    end_at: datetime
    metrics: list[JournalMetricStats]


class JournalContextRead(ApiModel):
    event_id: str
    windows: list[JournalWindowRead]


def _shift(at: datetime, delta: timedelta) -> datetime:
    try:
        return at + delta
    except OverflowError:
        return (datetime.min if delta < timedelta(0) else datetime.max).replace(tzinfo=UTC)


def _metrics(session: Session, person_id: str, start: datetime, end: datetime) -> list[JournalMetricStats]:
    if start >= end:
        return []
    rows = session.execute(
        select(
            Observation.code,
            Observation.unit_canonical,
            func.count(),
            func.avg(Observation.value_canonical),
            func.min(Observation.value_canonical),
            func.max(Observation.value_canonical),
        )
        .where(
            Observation.person_id == person_id,
            Observation.category == "vital-signs",
            Observation.code.in_(METRIC_CODES),
            Observation.verified_at.is_not(None),
            Observation.value_canonical.is_not(None),
            Observation.unit_canonical.is_not(None),
            Observation.comparator.is_(None),
            Observation.effective_precision == "datetime",
            Observation.effective_at >= start,
            Observation.effective_at < end,
        )
        .group_by(Observation.code, Observation.unit_canonical)
    )
    result = [
        JournalMetricStats(code=code, unit=unit, count=count, mean=mean, min=low, max=high)
        for code, unit, count, mean, low, high in rows
        if code in METRIC_CODES and unit is not None and mean is not None and low is not None and high is not None
    ]
    return sorted(result, key=lambda metric: (METRIC_CODES.index(metric.code), metric.unit))


def event_context(session: Session, event: JournalEvent, now: datetime | None = None) -> JournalContextRead:
    """Half-open intervals, as recorded. Points have no invented duration. After is capped at now."""
    if event.end_at is None or event.end_at <= event.start_at:
        return JournalContextRead(event_id=event.id, windows=[])
    duration = event.end_at - event.start_at
    after_end = min(now or utcnow(), _shift(event.end_at, duration))
    ranges: list[tuple[WindowKey, datetime, datetime]] = [
        ("before", _shift(event.start_at, -duration), event.start_at),
        ("during", event.start_at, event.end_at),
    ]
    if after_end > event.end_at:
        ranges.append(("after", event.end_at, after_end))
    return JournalContextRead(
        event_id=event.id,
        windows=[
            JournalWindowRead(
                key=key, start_at=start, end_at=end, metrics=_metrics(session, event.person_id, start, end)
            )
            for key, start, end in ranges
        ],
    )


def event_context_facts(session: Session, event: JournalEvent, lang: str, max_facts: int = 5) -> list[TheaFact]:
    """Use recorded means from exact event windows, prioritising pulse while keeping units separate."""
    windows = event_context(session, event).windows
    language = "en" if lang == "en" else "de"
    labels: dict[str, str] = dict(zip(METRIC_CODES, LABELS[language], strict=True))
    pairs = [(window, metric) for window in windows for metric in window.metrics]
    pairs.sort(key=lambda pair: (METRIC_CODES.index(pair[1].code), ("during", "before", "after").index(pair[0].key)))
    out: list[TheaFact] = []
    for window, metric in pairs[: max(0, max_facts)]:
        qid = f"Q{len(out) + 1}"
        when = WINDOW_LABELS[language][window.key]
        start = window.start_at.astimezone(DISPLAY_TZ).isoformat(timespec="minutes")
        end = window.end_at.astimezone(DISPLAY_TZ).isoformat(timespec="minutes")
        if language == "de":
            label = f"{labels[metric.code]}: Mittelwert {when} dem dokumentierten Ereignis"
            locator = f"Bestätigte Messwerte {start} bis {end}; n={metric.count}"
        else:
            label = f"{labels[metric.code]}: mean {when} the recorded event"
            locator = f"Verified measurements {start} to {end}; n={metric.count}"
        out.append(
            TheaFact(
                id=qid,
                label=label,
                value=format_number(metric.mean, language),
                unit=metric.unit,
                at=window.start_at,
                source=TheaSource(
                    id=qid,
                    kind="derived",
                    ref=TheaEntityRef(
                        type="journal_event", id=event.id, label=event.title, url=f"/journal?event={event.id}"
                    ),
                    locator=locator,
                ),
            )
        )
    return out
