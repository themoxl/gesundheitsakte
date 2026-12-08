"""Services of the medications module (no commits - endpoints and the capture core commit)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.providers.models import Provider
from app.db import utcnow
from app.i18n import DISPLAY_TZ
from app.modules.medcommon.codes import normalize_pzn
from app.modules.medcommon.schedule import daily_amount, schedule_label
from app.modules.medcommon.supply import (
    compute_reach,
    delete_medication_supply,
    get_supply,
    lead_days_setting,
    upsert_medication_supply,
)
from app.modules.medcommon.units import bmp_unit_text
from app.modules.medications.models import AtcCode, DoseSchedule, Medication
from app.modules.medications.schemas import (
    DoseScheduleRead,
    Ingredient,
    MedicationDetail,
    MedicationRead,
    ReachRead,
    ScheduleInput,
)


def today_local() -> date:
    return datetime.now(DISPLAY_TZ).date()


def schedule_label_of(schedule: DoseSchedule) -> str:
    if schedule.kind == "text":
        return schedule.text or ""
    return schedule_label(schedule.morning, schedule.midday, schedule.evening, schedule.night)


def daily_amount_of(schedule: DoseSchedule | None) -> float | None:
    if schedule is None or schedule.kind != "structured":
        return None
    return daily_amount(schedule.morning, schedule.midday, schedule.evening, schedule.night, schedule.weekday)


def schedule_read(schedule: DoseSchedule) -> DoseScheduleRead:
    return DoseScheduleRead(
        id=schedule.id,
        medication_id=schedule.medication_id,
        kind=schedule.kind,  # type: ignore[arg-type]
        morning=schedule.morning,
        midday=schedule.midday,
        evening=schedule.evening,
        night=schedule.night,
        text=schedule.text,
        unit=schedule.unit,
        unit_code=schedule.unit_code,
        weekday=schedule.weekday,
        valid_from=schedule.valid_from,
        valid_to=schedule.valid_to,
        label=schedule_label_of(schedule),
        daily_amount=daily_amount_of(schedule),
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def set_schedule(
    session: Session, medication: Medication, data: ScheduleInput, *, default_from: date | None = None
) -> DoseSchedule:
    """Add a schedule row; the previous open row is closed the day before (history for "seit …")."""
    valid_from = data.valid_from or default_from or today_local()
    current = medication.current_schedule
    if current is not None and current.valid_to is None:
        if current.valid_from >= valid_from:
            # same day (or a correction back in time): replace instead of creating overlapping history
            session.delete(current)
            medication.schedules.remove(current)
        else:
            current.valid_to = valid_from
    unit = _clean(data.unit) or bmp_unit_text(data.unit_code)
    schedule = DoseSchedule(
        person_id=medication.person_id,
        medication_id=medication.id,
        kind=data.kind,
        morning=_clean(data.morning),
        midday=_clean(data.midday),
        evening=_clean(data.evening),
        night=_clean(data.night),
        text=_clean(data.text),
        unit=unit,
        unit_code=_clean(data.unit_code),
        weekday=data.weekday,
        valid_from=valid_from,
    )
    medication.schedules.append(schedule)
    session.add(schedule)
    session.flush()
    return schedule


def same_schedule(schedule: DoseSchedule | None, data: ScheduleInput) -> bool:
    if schedule is None:
        return False
    pairs = (
        (schedule.kind, data.kind),
        (schedule.morning, _clean(data.morning)),
        (schedule.midday, _clean(data.midday)),
        (schedule.evening, _clean(data.evening)),
        (schedule.night, _clean(data.night)),
        (schedule.text, _clean(data.text)),
        (schedule.weekday, data.weekday),
        ((schedule.unit or "").casefold(), (_clean(data.unit) or bmp_unit_text(data.unit_code) or "").casefold()),
    )
    return all(a == b for a, b in pairs)


def sync_supply(session: Session, medication: Medication) -> None:
    """Write the supply read model (medcommon) after every change of the medication or its schedule."""
    schedule = medication.current_schedule
    upsert_medication_supply(
        session,
        medication_id=medication.id,
        person_id=medication.person_id,
        name=medication.name,
        status=medication.status,
        as_needed=medication.as_needed,
        pzn=medication.pzn,
        daily_amount=daily_amount_of(schedule),
        dose_unit=schedule.unit if schedule else None,
        schedule_label=schedule_label_of(schedule) if schedule else None,
        schedule_since=schedule.valid_from if schedule else None,
    )


def remove_supply(session: Session, medication_id: str) -> None:
    delete_medication_supply(session, medication_id)


def reach_of(session: Session, medication: Medication, lead_days: int | None = None) -> ReachRead | None:
    supply = get_supply(session, medication.id)
    if supply is None:
        return None
    reach = compute_reach(supply, lead_days if lead_days is not None else lead_days_setting(session))
    return ReachRead(**reach.__dict__)


def _labels(session: Session, medications: Sequence[Medication]) -> tuple[dict[str, str], dict[str, str]]:
    provider_ids = {m.prescriber_id for m in medications if m.prescriber_id}
    atc_codes = {m.atc for m in medications if m.atc}
    providers = (
        {p.id: p.name for p in session.scalars(select(Provider).where(Provider.id.in_(provider_ids)))}
        if provider_ids
        else {}
    )
    atc = (
        {a.code: a.name for a in session.scalars(select(AtcCode).where(AtcCode.code.in_(atc_codes)))}
        if atc_codes
        else {}
    )
    return providers, atc


def medication_reads(session: Session, medications: Sequence[Medication]) -> list[MedicationRead]:
    providers, atc = _labels(session, medications)
    lead = lead_days_setting(session)
    out: list[MedicationRead] = []
    for medication in medications:
        data = MedicationRead.model_validate(medication)
        schedule = medication.current_schedule
        data.schedule = schedule_read(schedule) if schedule else None
        data.reach = reach_of(session, medication, lead)
        data.prescriber_label = providers.get(medication.prescriber_id or "") or medication.prescriber_name
        data.atc_name = atc.get(medication.atc or "")
        out.append(data)
    return out


def medication_detail(session: Session, medication: Medication) -> MedicationDetail:
    base = medication_reads(session, [medication])[0]
    detail = MedicationDetail(**base.model_dump(by_alias=False))
    detail.schedules = [schedule_read(s) for s in sorted(medication.schedules, key=lambda s: s.valid_from)]
    return detail


def person_medications(session: Session, person_id: str, statuses: Iterable[str] | None = None) -> list[Medication]:
    query = select(Medication).where(Medication.person_id == person_id)
    if statuses:
        query = query.where(Medication.status.in_(list(statuses)))
    return list(session.scalars(query.order_by(Medication.as_needed, Medication.sort_order, Medication.name)))


def apply_fields(medication: Medication, fields: dict[str, Any]) -> None:
    for key, value in fields.items():
        if key == "ingredients" and value is not None:
            value = [Ingredient.model_validate(i).model_dump() for i in value]
        elif key == "pzn":
            value = normalize_pzn(value) if isinstance(value, str) else None
        setattr(medication, key, value)


def last_changed_at(medications: Sequence[Medication]) -> datetime | None:
    stamps: list[datetime] = []
    for medication in medications:
        stamps.append(medication.updated_at)
        stamps.extend(s.updated_at for s in medication.schedules)
    return max(stamps) if stamps else None


def touch(medication: Medication) -> None:
    medication.updated_at = utcnow()
