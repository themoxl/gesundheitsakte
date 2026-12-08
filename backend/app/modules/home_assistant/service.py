"""Read models and narrowly scoped actions for Home Assistant.

This does not expose the general export API. Snapshots contain latest
confirmed observations and counts; complete records remain in the health app.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.ai.service import config_for
from app.core.observations.models import Observation, ObservationCode
from app.core.reminders.models import Reminder
from app.core.reminders.service import complete, reminder_counts
from app.core.settings.service import get_setting
from app.db import utcnow
from app.errors import conflict, not_found
from app.i18n import normalize_lang
from app.modules.home_assistant.auth import HaAccess
from app.modules.home_assistant.schemas import (
    HaAiMode,
    HaCategory,
    HaReminder,
    HaReminderCompleted,
    HaSensor,
    HaSnapshot,
    HaStatus,
)
from app.plugins import Registry

_CATEGORY_SCOPE: dict[HaCategory, str] = {
    "vitals": "ha.vitals",
    "labs": "ha.labs",
    "reminders": "ha.reminders",
    "records": "ha.records",
    "journal": "ha.journal",
}
_RECORD_TYPES = (
    ("allergies", "allergy", "Allergieeinträge", "Allergy entries", "/allergies"),
    ("conditions", "condition", "Diagnoseeinträge", "Condition entries", "/conditions"),
    ("medications", "medication", "Medikationseinträge", "Medication entries", "/medications"),
    ("immunizations", "immunization", "Impfungen", "Immunizations", "/immunizations"),
    ("procedures", "procedure", "Eingriffe", "Procedures", "/procedures"),
    ("checkups", "checkup_entry", "Vorsorgeeinträge", "Checkup entries", "/checkups"),
    ("ecg", "ecg_exam", "EKG-Untersuchungen", "ECG examinations", "/ecg"),
    ("imaging", "imaging_study", "Bilduntersuchungen", "Imaging studies", "/imaging"),
    ("episodes", "episode", "Krankheitsepisoden", "Illness episodes", "/episodes"),
    ("documents", "document", "Dokumente", "Documents", "/documents"),
    ("notes", "note", "Notizen", "Notes", "/notes"),
    ("pharmacy", "pharmacy_item", "Persönliche Apothekeneinträge", "Personal pharmacy entries", "/pharmacy"),
    ("profile_insurance", "profile_insurance", "Versicherungseinträge", "Insurance entries", "/profile"),
    ("profile_care", "profile_care_member", "Betreuungseinträge", "Care entries", "/profile"),
    ("profile_passes", "profile_pass", "Ausweise und Nachweise", "Passes and certificates", "/profile"),
    ("emergency", "emergency_profile", "Notfallprofile", "Emergency profiles", "/emergency"),
)
_UNITS = {"mm[Hg]": "mmHg", "Cel": "°C", "kg/m2": "kg/m²", "1": ""}


def ha_status(session: Session, access: HaAccess) -> HaStatus:
    ai_mode: HaAiMode = "disabled"
    if "ha.ai" in access.capabilities and get_setting(session, "thea.enabled", access.user.id) is not False:
        provider = config_for(session, "thea")
        ai_mode = "off" if provider is None else "local" if provider.is_local else "cloud_required"
    return HaStatus(
        person_id=access.person.id,
        person_label=access.person.display_name,
        data_version=access.person.data_version,
        capabilities=list(access.capabilities),
        ai_mode=ai_mode,
    )


def _unit(value: str | None) -> str | None:
    return (_UNITS.get(value, value) or None) if value is not None else None


def observation_value(observation: Observation) -> tuple[float | str | None, str | None]:
    """Never confuse a bound (`<0.5`) or qualitative result with an exact number.

    Preserve the verified observation's written numeric/qualitative result;
    only exact vital values use the already stored canonical value & unit.
    """
    if observation.value_num is not None and math.isfinite(observation.value_num):
        if observation.comparator:
            return f"{observation.comparator}{observation.value_num:g}", _unit(observation.unit)
        if (
            observation.category == "vital-signs"
            and observation.value_canonical is not None
            and math.isfinite(observation.value_canonical)
            and observation.unit_canonical is not None
        ):
            return observation.value_canonical, _unit(observation.unit_canonical)
        return observation.value_num, _unit(observation.unit)
    return observation.value_text or None, None


def _observation_path(session: Session, registry: Registry, observation: Observation, code: str) -> str:
    if observation.category == "laboratory":
        return f"/labs/{quote(code, safe='')}?observation={quote(observation.id, safe='')}"
    # Use the existing vital measurement resolver rather than duplicating panel/group rules.
    target = registry.resolve_entity(session, "vital_measurement", observation.id)
    if target is not None and target.person_id == observation.person_id and target.url:
        return target.url
    return "/vitals"


def _measurement_sensors(
    session: Session, registry: Registry, person_id: str, category: HaCategory, lang: str
) -> list[HaSensor]:
    storage_category = "laboratory" if category == "labs" else "vital-signs"
    # Select only the latest verified observation for each catalog parameter in SQL.
    ranked = (
        select(
            Observation.id.label("id"),
            func.row_number()
            .over(
                partition_by=Observation.code,
                order_by=(Observation.effective_at.desc(), Observation.created_at.desc(), Observation.id.desc()),
            )
            .label("position"),
        )
        .where(
            Observation.person_id == person_id,
            Observation.category == storage_category,
            Observation.code.is_not(None),
            Observation.verified_at.is_not(None),
        )
        .subquery()
    )
    rows = session.execute(
        select(Observation, ObservationCode)
        .join(ranked, ranked.c.id == Observation.id)
        .join(ObservationCode, ObservationCode.id == Observation.code)
        .where(ranked.c.position == 1, ObservationCode.category == storage_category)
        .order_by(ObservationCode.sort_order, ObservationCode.id)
    )
    prefix = "lab" if category == "labs" else "vital"
    sensors: list[HaSensor] = []
    for observation, code in rows:
        value, unit = observation_value(observation)
        label = (code.names or {}).get(lang) or (code.names or {}).get("de") or code.id
        sensors.append(
            HaSensor(
                id=f"{prefix}_{code.id}",
                label=str(label),
                category=category,
                value=value,
                unit=unit,
                at=observation.effective_at,
                path=_observation_path(session, registry, observation, code.id),
            )
        )
    return sensors


def _reminder_path(reminder_id: str) -> str:
    return f"/reminders?reminder={quote(reminder_id, safe='')}"


def _reminders(
    session: Session, person_id: str, lang: str, now: datetime, include_reminders: bool
) -> tuple[list[HaSensor], list[HaReminder]]:
    counts = reminder_counts(session, [person_id], now)
    labels = {
        "open": ("Offene Erinnerungen", "Open reminders"),
        "due_soon": ("Bald fällige Erinnerungen", "Reminders due soon"),
        "overdue": ("Überfällige Erinnerungen", "Overdue reminders"),
    }
    sensors = [
        HaSensor(
            id=f"reminders_{key}",
            label=label[0 if lang == "de" else 1],
            category="reminders",
            value=counts[key],
            path="/reminders",
        )
        for key, label in labels.items()
    ]
    reminders = list(
        session.scalars(
            select(Reminder)
            .where(Reminder.person_id == person_id, Reminder.status == "open")
            .order_by(Reminder.due_at, Reminder.id)
            .limit(100 if include_reminders else 1)
        )
    )
    next_due = reminders[0] if reminders else None
    sensors.append(
        HaSensor(
            id="reminders_next_due",
            label="Nächste Erinnerung" if lang == "de" else "Next reminder",
            category="reminders",
            value=next_due.due_at.isoformat() if next_due else None,
            at=next_due.due_at if next_due else None,
            path=_reminder_path(next_due.id) if next_due else "/reminders",
        )
    )
    return sensors, [
        HaReminder(
            id=row.id, title=row.title, due_at=row.due_at, source_module=row.source_module, path=_reminder_path(row.id)
        )
        for row in reminders
        if include_reminders
    ]


def _record_sensors(session: Session, registry: Registry, person_id: str, lang: str) -> list[HaSensor]:
    """Counts only. The entity registry avoids dependencies on medical record modules."""
    sensors: list[HaSensor] = []
    for slug, entity_name, de, en, path in _RECORD_TYPES:
        entity = registry.entity_types.get(entity_name)
        if entity is None or entity.model is None or not entity.person_attr:
            continue
        count = (
            session.scalar(
                select(func.count())
                .select_from(entity.model)
                .where(getattr(entity.model, entity.person_attr) == person_id)
            )
            or 0
        )
        sensors.append(
            HaSensor(id=f"records_{slug}", label=de if lang == "de" else en, category="records", value=count, path=path)
        )
    return sensors


def _journal_sensors(session: Session, registry: Registry, person_id: str, lang: str, now: datetime) -> list[HaSensor]:
    entity = registry.entity_types.get("journal_event")
    if entity is None or entity.model is None or not entity.person_attr:
        return []
    model = entity.model
    base = select(func.count()).select_from(model).where(getattr(model, entity.person_attr) == person_id)
    total = session.scalar(base) or 0
    recent = session.scalar(base.where(model.start_at >= now - timedelta(days=7), model.start_at <= now)) or 0
    return [
        HaSensor(
            id="journal_events_total",
            category="journal",
            value=total,
            path="/journal",
            label="Journaleinträge" if lang == "de" else "Journal entries",
        ),
        HaSensor(
            id="journal_events_last_7_days",
            category="journal",
            value=recent,
            path="/journal",
            label="Journalereignisse (7 Tage)" if lang == "de" else "Journal events (7 days)",
        ),
    ]


def ha_snapshot(
    session: Session,
    registry: Registry,
    access: HaAccess,
    categories: list[HaCategory] | None = None,
    include_reminders: bool = False,
) -> HaSnapshot:
    status = ha_status(session, access)
    now = utcnow()
    lang = normalize_lang(get_setting(session, "language", access.user.id))
    allowed = {
        category
        for category, scope in _CATEGORY_SCOPE.items()
        if scope in access.capabilities and (categories is None or category in categories)
    }
    sensors: list[HaSensor] = []
    reminders: list[HaReminder] = []
    for category in ("vitals", "labs"):
        if category in allowed:
            sensors += _measurement_sensors(session, registry, access.person.id, category, lang)
    if "reminders" in allowed:
        reminder_sensors, reminders = _reminders(session, access.person.id, lang, now, include_reminders)
        sensors += reminder_sensors
    if "records" in allowed:
        sensors += _record_sensors(session, registry, access.person.id, lang)
    if "journal" in allowed:
        sensors += _journal_sensors(session, registry, access.person.id, lang, now)
    return HaSnapshot.model_validate(
        {**status.model_dump(by_alias=False), "generated_at": now, "sensors": sensors, "reminders": reminders}
    )


def complete_reminder(session: Session, access: HaAccess, reminder_id: str) -> HaReminderCompleted:
    """Claim the reminder atomically so concurrent retries cannot create duplicate recurrence tasks."""
    reminder = session.get(Reminder, reminder_id)
    if reminder is None or reminder.person_id != access.person.id:
        raise not_found("reminder")
    if reminder.status == "done":
        return HaReminderCompleted(id=reminder.id, path=_reminder_path(reminder.id))
    if reminder.status not in ("open", "snoozed"):
        raise conflict("ha_reminder_not_open", "Reminder cannot be completed in its current state")
    claimed = session.scalar(
        update(Reminder)
        .where(
            Reminder.id == reminder.id, Reminder.person_id == access.person.id, Reminder.status.in_(("open", "snoozed"))
        )
        .values(status="done", done_at=None)
        .returning(Reminder.id)
    )
    if claimed is None:
        session.refresh(reminder)
        if reminder.status != "done":
            raise conflict("ha_reminder_not_open", "Reminder cannot be completed in its current state")
    else:
        # Set the done timestamp and schedule any recurring next occurrence via core logic.
        # This is task completion only, not a medication intake record.
        complete(session, reminder)
        session.commit()
    return HaReminderCompleted(id=reminder.id, path=_reminder_path(reminder.id))
