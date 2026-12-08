"""Reading and writing vital-sign measurements on top of the core ``observation`` table.

A *measurement* is what the user sees as one entry: a single observation (weight, temperature ...) or a
blood-pressure panel (systolic + diastolic + optional pulse sharing ``group_id``). Its id is the
``group_id`` for panels and the observation id otherwise.

==============================================  ==========================================================
``record_measurement(session, ...)``            validate (catalog typo guard), dedupe (any source: same code,
                                                same second, same canonical value), write; caller commits
``list_measurements`` / ``get_measurement``     grouped read access for tables and details
``series(...)``                                 chart data: raw points or day/week/month mean/min/max/n
``overview(...)``                               latest measurement + count per type
``window_stats(...)``                           mean and count since a point in time (Thea, summary)
==============================================  ==========================================================

No clinical thresholds: the only limits used are the catalog's ``plausible`` typo guards.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.observations.models import Observation, ObservationCode
from app.core.observations.service import normalize_unit, upsert_observation
from app.core.observations.units import convert
from app.db import new_id, utcnow
from app.i18n import DISPLAY_TZ
from app.modules.vitals.types import (
    DIASTOLIC,
    HEART_RATE,
    SYSTOLIC,
    VITAL_CODES,
    VITAL_TYPES,
    VitalType,
    type_for_code,
)

CATEGORY = "vital-signs"
RAW_POINT_LIMIT = 10_000
Bucket = Literal["raw", "day", "week", "month"]


def to_seconds(value: datetime) -> datetime:
    """Aware UTC datetime truncated to whole seconds (naive input is treated as UTC)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def zone(name: str | None) -> tzinfo:
    if not name:
        return DISPLAY_TZ
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return DISPLAY_TZ


# --- writing ---------------------------------------------------------------------------------------
@dataclass
class Prepared:
    key: str
    code: ObservationCode
    value: float
    unit: str
    canonical: float


@dataclass
class WriteOutcome:
    measurement_id: str | None = None
    created: list[Observation] = field(default_factory=list)
    duplicates: list[Observation] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # "missing:systolic", "implausible:pulse", ... (no values)

    @property
    def status(self) -> Literal["created", "duplicate", "rejected"]:
        if self.created:
            return "created"
        if self.duplicates:
            return "duplicate"
        return "rejected"


class MeasurementError(ValueError):
    """Invalid measurement input; ``code`` is a stable snake_case error code."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}{(': ' + detail) if detail else ''}")
        self.code = code
        self.detail = detail


def prepare_value(session: Session, code: ObservationCode, key: str, value: float, unit: str | None) -> Prepared:
    """Normalise the unit, compute the canonical value and apply the catalog typo guard."""
    if value != value or value in (float("inf"), float("-inf")):  # NaN / inf
        raise MeasurementError("invalid_value", key)
    unit_norm = normalize_unit(session, unit) or code.canonical_unit or ""
    canonical_unit = code.canonical_unit or unit_norm
    canonical = convert(float(value), unit_norm, canonical_unit) if unit_norm else float(value)
    if canonical is None:
        raise MeasurementError("unit_not_convertible", key)
    if (code.plausible_min is not None and canonical < code.plausible_min) or (
        code.plausible_max is not None and canonical > code.plausible_max
    ):
        raise MeasurementError("implausible_value", key)
    return Prepared(key=key, code=code, value=float(value), unit=unit_norm, canonical=round(canonical, 6))


def find_same_measurement(
    session: Session, person_id: str, code: str, at: datetime, canonical: float
) -> Observation | None:
    """Cross-source dedupe: same person, code, second and canonical value means the same measurement."""
    tolerance = max(abs(canonical) * 1e-6, 1e-6)
    return session.scalar(
        select(Observation)
        .where(
            Observation.person_id == person_id,
            Observation.code == code,
            Observation.effective_at == to_seconds(at),
            Observation.value_canonical >= canonical - tolerance,
            Observation.value_canonical <= canonical + tolerance,
        )
        .limit(1)
    )


def record_measurement(
    session: Session,
    *,
    person_id: str,
    vtype: VitalType,
    at: datetime,
    values: dict[str, float | None],
    units: dict[str, str | None] | None = None,
    source: str,
    source_ref: str | None = None,
    device: str | None = None,
    note: str | None = None,
    context: dict[str, Any] | None = None,
    created_by: str | None = None,
    group_id: str | None = None,
    verified: bool = True,
) -> WriteOutcome:
    """Validate and write one measurement. Required components that are missing or implausible reject the
    whole measurement; an optional component (pulse) is dropped with an error entry. Caller commits."""
    outcome = WriteOutcome()
    at = to_seconds(at)
    units = units or {}
    prepared: list[Prepared] = []
    for component in vtype.components:
        raw = values.get(component.key)
        if raw is None:
            if component.required:
                outcome.errors.append(f"missing:{component.key}")
            continue
        code = session.get(ObservationCode, component.code)
        if code is None:
            outcome.errors.append(f"unknown_code:{component.key}")
            if component.required:
                continue
            continue
        try:
            prepared.append(prepare_value(session, code, component.key, float(raw), units.get(component.key)))
        except (MeasurementError, TypeError, ValueError) as exc:
            reason = exc.code if isinstance(exc, MeasurementError) else "invalid_value"
            outcome.errors.append(f"{reason}:{component.key}")
    required = {c.key for c in vtype.components if c.required}
    failed_required = {e.split(":", 1)[1] for e in outcome.errors} & required
    if failed_required or not prepared:
        return outcome

    existing: dict[str, Observation] = {}
    for item in prepared:
        same = find_same_measurement(session, person_id, item.code.id, at, item.canonical)
        if same is not None:
            existing[item.key] = same
    if vtype.is_panel:
        group_id = group_id or next((o.group_id for o in existing.values() if o.group_id), None) or new_id()
    verified_at = utcnow() if verified else None
    for item in prepared:
        if item.key in existing:
            outcome.duplicates.append(existing[item.key])
            continue
        ref = source_ref
        if source_ref and vtype.is_panel:
            ref = f"{source_ref}:{item.key}"[:200]
        observation, created = upsert_observation(
            session,
            {
                "person_id": person_id,
                "category": CATEGORY,
                "code": item.code.id,
                "value_num": item.value,
                "unit": item.unit,
                "value_canonical": item.canonical,
                "unit_canonical": item.code.canonical_unit,
                "effective_at": at,
                "group_id": group_id if vtype.is_panel else None,
                "context_json": context or None,
                "note": note if item.key == vtype.primary.key else None,
                "source": source,
                "source_ref": ref,
                "device": device,
                "verified_at": verified_at,
                "created_by": created_by,
            },
        )
        (outcome.created if created else outcome.duplicates).append(observation)
    if vtype.is_panel:
        outcome.measurement_id = group_id
    else:
        first = (outcome.created or outcome.duplicates or [None])[0]
        outcome.measurement_id = first.id if first is not None else None
    return outcome


def record_component(
    session: Session,
    *,
    person_id: str,
    code_id: str,
    value: float,
    unit: str | None,
    at: datetime,
    source: str,
    source_ref: str | None = None,
    group_id: str | None = None,
    device: str | None = None,
    note: str | None = None,
    context: dict[str, Any] | None = None,
    created_by: str | None = None,
) -> tuple[Observation | None, Literal["created", "duplicate", "rejected"], str | None]:
    """Write one observation of a vital code (e.g. one Home Assistant sensor that is part of a BP panel).
    Returns ``(observation, status, error_code)``. Caller commits."""
    code = session.get(ObservationCode, code_id)
    if code is None or code_id not in VITAL_CODES:
        return None, "rejected", "unknown_code"
    try:
        item = prepare_value(session, code, "value", float(value), unit)
    except MeasurementError as exc:
        return None, "rejected", exc.code
    except (TypeError, ValueError):
        return None, "rejected", "invalid_value"
    at = to_seconds(at)
    same = find_same_measurement(session, person_id, code_id, at, item.canonical)
    if same is not None:
        return same, "duplicate", None
    observation, created = upsert_observation(
        session,
        {
            "person_id": person_id,
            "category": CATEGORY,
            "code": code_id,
            "value_num": item.value,
            "unit": item.unit,
            "value_canonical": item.canonical,
            "unit_canonical": code.canonical_unit,
            "effective_at": at,
            "group_id": group_id,
            "context_json": context or None,
            "note": note,
            "source": source,
            "source_ref": source_ref,
            "device": device,
            "verified_at": utcnow(),
            "created_by": created_by,
        },
    )
    return observation, ("created" if created else "duplicate"), None


# --- reading ---------------------------------------------------------------------------------------
@dataclass
class Measurement:
    id: str
    person_id: str
    vtype: VitalType
    at: datetime
    observations: dict[str, Observation]  # component key -> observation

    @property
    def primary(self) -> Observation:
        return self.observations.get(self.vtype.primary.key) or next(iter(self.observations.values()))

    @property
    def values(self) -> dict[str, float | None]:
        return {
            c.key: (self.observations[c.key].value_canonical if c.key in self.observations else None)
            for c in self.vtype.components
        }

    @property
    def verified(self) -> bool:
        return all(o.verified_at is not None for o in self.observations.values())


def _panel_measurements(session: Session, anchors: list[Observation]) -> list[Measurement]:
    bp = VITAL_TYPES["bp"]
    groups = [o.group_id for o in anchors if o.group_id]
    members: dict[str, dict[str, Observation]] = {}
    if groups:
        rows = session.scalars(
            select(Observation).where(Observation.group_id.in_(groups), Observation.code.in_([DIASTOLIC, HEART_RATE]))
        )
        for row in rows:
            key = "diastolic" if row.code == DIASTOLIC else "pulse"
            members.setdefault(row.group_id or "", {})[key] = row
    out = []
    for anchor in anchors:
        observations = {"systolic": anchor, **(members.get(anchor.group_id or "", {}) if anchor.group_id else {})}
        out.append(
            Measurement(
                id=anchor.group_id or anchor.id,
                person_id=anchor.person_id,
                vtype=bp,
                at=anchor.effective_at,
                observations=observations,
            )
        )
    return out


def _range(query: Any, date_from: date | None, date_to: date | None, tz: tzinfo = DISPLAY_TZ) -> Any:
    if date_from:
        query = query.where(Observation.effective_at >= datetime.combine(date_from, time.min, tzinfo=tz))
    if date_to and date_to != date.max:
        query = query.where(
            Observation.effective_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
        )
    return query


def list_measurements(
    session: Session,
    person_id: str,
    vtype: VitalType,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[Measurement], int]:
    anchor_code = SYSTOLIC if vtype.is_panel else vtype.code
    query = _range(
        select(Observation).where(Observation.person_id == person_id, Observation.code == anchor_code),
        date_from,
        date_to,
    )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(session.scalars(query.order_by(Observation.effective_at.desc()).limit(limit).offset(offset)))
    if vtype.is_panel:
        return _panel_measurements(session, rows), total
    return [
        Measurement(id=o.id, person_id=o.person_id, vtype=vtype, at=o.effective_at, observations={"value": o})
        for o in rows
    ], total


def get_measurement(session: Session, measurement_id: str) -> Measurement | None:
    rows = list(
        session.scalars(
            select(Observation).where(Observation.group_id == measurement_id, Observation.code.in_(VITAL_CODES))
        )
    )
    if rows:
        anchor = next((o for o in rows if o.code == SYSTOLIC), None)
        if anchor is not None:
            return _panel_measurements(session, [anchor])[0]
        bp = VITAL_TYPES["bp"]
        observations = {("diastolic" if o.code == DIASTOLIC else "pulse"): o for o in rows}
        first = rows[0]
        return Measurement(
            id=measurement_id, person_id=first.person_id, vtype=bp, at=first.effective_at, observations=observations
        )
    observation = session.get(Observation, measurement_id)
    if observation is None or observation.code not in VITAL_CODES:
        return None
    vtype = type_for_code(observation.code)
    if vtype is None:
        return None
    if vtype.is_panel:
        if observation.group_id:
            return get_measurement(session, observation.group_id)
        key = "systolic" if observation.code == SYSTOLIC else "diastolic"
        return Measurement(
            id=observation.id,
            person_id=observation.person_id,
            vtype=vtype,
            at=observation.effective_at,
            observations={key: observation},
        )
    return Measurement(
        id=observation.id,
        person_id=observation.person_id,
        vtype=vtype,
        at=observation.effective_at,
        observations={"value": observation},
    )


def latest_measurement(
    session: Session,
    person_id: str,
    vtype: VitalType,
    *,
    verified_only: bool = True,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Measurement | None:
    anchor_code = SYSTOLIC if vtype.is_panel else vtype.code
    query = _range(
        select(Observation).where(Observation.person_id == person_id, Observation.code == anchor_code),
        date_from,
        date_to,
    )
    if verified_only:
        query = query.where(Observation.verified_at.is_not(None))
    row = session.scalar(query.order_by(Observation.effective_at.desc()).limit(1))
    if row is None:
        return None
    if vtype.is_panel:
        return _panel_measurements(session, [row])[0]
    return Measurement(
        id=row.id, person_id=row.person_id, vtype=vtype, at=row.effective_at, observations={"value": row}
    )


def count_measurements(session: Session, person_id: str, vtype: VitalType, since: datetime | None = None) -> int:
    anchor_code = SYSTOLIC if vtype.is_panel else vtype.code
    query = (
        select(func.count())
        .select_from(Observation)
        .where(Observation.person_id == person_id, Observation.code == anchor_code)
    )
    if since is not None:
        query = query.where(Observation.effective_at >= since)
    return session.scalar(query) or 0


@dataclass
class TypeOverview:
    vtype: VitalType
    count: int
    latest: Measurement | None


def overview(session: Session, person_id: str) -> list[TypeOverview]:
    return [
        TypeOverview(
            vtype=vtype,
            count=count_measurements(session, person_id, vtype),
            latest=latest_measurement(session, person_id, vtype),
        )
        for vtype in sorted(VITAL_TYPES.values(), key=lambda t: t.order)
    ]


# --- statistics and series -------------------------------------------------------------------------
@dataclass
class WindowStats:
    count: int
    means: dict[str, float]  # component key -> mean (canonical unit)
    observation_ids: list[str]
    first_at: datetime | None
    last_at: datetime | None


def _component_rows(
    session: Session,
    person_id: str,
    vtype: VitalType,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    verified_only: bool = True,
) -> list[tuple[str, str, datetime, float, str | None]]:
    """``(component key, observation id, effective_at, canonical value, group_id)`` oldest first."""
    query = select(
        Observation.code, Observation.id, Observation.effective_at, Observation.value_canonical, Observation.group_id
    ).where(
        Observation.person_id == person_id,
        Observation.code.in_(vtype.codes),
        Observation.value_canonical.is_not(None),
    )
    if verified_only:
        query = query.where(Observation.verified_at.is_not(None))
    if start is not None:
        query = query.where(Observation.effective_at >= start)
    if end is not None:
        query = query.where(Observation.effective_at < end)
    keys = {c.code: c.key for c in vtype.components}
    out = []
    for code, obs_id, at, value, group in session.execute(query.order_by(Observation.effective_at)):
        if code is None or value is None or (vtype.is_panel and code == HEART_RATE and not group):
            continue  # BP charts only show the pulse measured together with the blood pressure
        out.append((keys[code], obs_id, as_utc(at), float(value), group))
    return out


def window_stats(session: Session, person_id: str, vtype: VitalType, since: datetime) -> WindowStats:
    rows = _component_rows(session, person_id, vtype, start=since)
    per: dict[str, list[float]] = {}
    for key, _id, _at, value, _group in rows:
        per.setdefault(key, []).append(value)
    primary_rows = [r for r in rows if r[0] == vtype.primary.key]
    return WindowStats(
        count=len(primary_rows),
        means={k: statistics.fmean(v) for k, v in per.items() if v},
        observation_ids=[r[1] for r in primary_rows],
        first_at=primary_rows[0][2] if primary_rows else None,
        last_at=primary_rows[-1][2] if primary_rows else None,
    )


def period_stats(
    session: Session, person_id: str, vtype: VitalType, date_from: date | None, date_to: date | None
) -> WindowStats:
    """SQL-aggregated verified chart values for a historical period, without loading every wearable sample."""
    conditions = [
        Observation.person_id == person_id,
        Observation.code.in_(vtype.codes),
        Observation.value_canonical.is_not(None),
        Observation.verified_at.is_not(None),
    ]
    if date_from:
        conditions.append(Observation.effective_at >= datetime.combine(date_from, time.min, tzinfo=DISPLAY_TZ))
    if date_to and date_to != date.max:
        conditions.append(
            Observation.effective_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=DISPLAY_TZ)
        )
    if vtype.is_panel:
        conditions.append(or_(Observation.code != HEART_RATE, Observation.group_id.is_not(None)))
    rows = session.execute(
        select(
            Observation.code,
            func.count(),
            func.avg(Observation.value_canonical),
            func.min(Observation.effective_at),
            func.max(Observation.effective_at),
        )
        .where(*conditions)
        .group_by(Observation.code)
    ).all()
    keys = {component.code: component.key for component in vtype.components}
    means = {keys[code]: float(mean) for code, _count, mean, _first, _last in rows if code in keys and mean is not None}
    primary = next((row for row in rows if row[0] == vtype.primary.code), None)
    if primary is None:
        return WindowStats(count=0, means=means, observation_ids=[], first_at=None, last_at=None)
    ids = list(
        session.scalars(
            select(Observation.id)
            .where(*conditions, Observation.code == vtype.primary.code)
            .order_by(Observation.effective_at.desc(), Observation.id.desc())
            .limit(50)
        )
    )
    return WindowStats(
        count=primary[1], means=means, observation_ids=list(reversed(ids)), first_at=primary[3], last_at=primary[4]
    )


@dataclass
class SeriesPoint:
    t: datetime
    v: float
    min: float | None = None
    max: float | None = None
    n: int = 1
    id: str | None = None  # measurement id (raw points only)


@dataclass
class SeriesComponent:
    key: str
    code: str
    points: list[SeriesPoint]


def bucket_start(at: datetime, bucket: Bucket, tz: tzinfo) -> datetime:
    local = at.astimezone(tz).date()
    if bucket == "week":
        local = local - timedelta(days=local.weekday())
    elif bucket == "month":
        local = local.replace(day=1)
    return datetime.combine(local, time.min, tzinfo=tz).astimezone(UTC)


def series(
    session: Session,
    person_id: str,
    vtype: VitalType,
    *,
    bucket: Bucket = "raw",
    date_from: date | None = None,
    date_to: date | None = None,
    tz: tzinfo = DISPLAY_TZ,
) -> tuple[list[SeriesComponent], bool]:
    """Chart data in canonical units. Returns ``(components, truncated)``; only verified values."""
    start = datetime.combine(date_from, time.min, tzinfo=tz) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz) if date_to else None
    rows = _component_rows(session, person_id, vtype, start=start, end=end)
    truncated = False
    components: list[SeriesComponent] = []
    for component in vtype.components:
        mine = [r for r in rows if r[0] == component.key]
        if bucket == "raw":
            if len(mine) > RAW_POINT_LIMIT:
                mine = mine[-RAW_POINT_LIMIT:]
                truncated = True
            points = [
                SeriesPoint(t=at, v=round(value, 3), id=(group if vtype.is_panel and group else obs_id))
                for _key, obs_id, at, value, group in mine
            ]
        else:
            buckets: dict[datetime, list[float]] = {}
            for _key, _id, at, value, _group in mine:
                buckets.setdefault(bucket_start(at, bucket, tz), []).append(value)
            points = [
                SeriesPoint(t=t, v=round(statistics.fmean(vals), 2), min=min(vals), max=max(vals), n=len(vals))
                for t, vals in sorted(buckets.items())
            ]
        components.append(SeriesComponent(key=component.key, code=component.code, points=points))
    return components, truncated
