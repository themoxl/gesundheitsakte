"""Demo data for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data."""

from __future__ import annotations

import datetime
from datetime import timedelta

from sqlalchemy.orm import Session

from app.db import utcnow
from app.modules.conditions.models import Condition


def _year(today: datetime.date, years_ago: int) -> str:
    return str(today.year - years_ago)


def _month(today: datetime.date, months_ago: int) -> str:
    total = today.year * 12 + today.month - 1 - months_ago
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional conditions for the demo family. Does not commit."""
    now = utcnow()
    rows: list[Condition] = []

    def add(person_key: str, **fields: object) -> None:
        person_id = persons.get(person_key)
        if person_id is None:
            return
        status_since = fields.pop("status_since_days", None)
        condition = Condition(person_id=person_id, origin="manual", **fields)
        if isinstance(status_since, int):
            condition.created_at = now - timedelta(days=status_since)
            condition.status_changed_at = condition.created_at
        rows.append(condition)

    add(
        "mara",
        display_text="Asthma bronchiale, allergisch",
        icd10_code="J45.0 G",
        status="active",
        onset=_year(today, 17),
        recorded_on=today - timedelta(days=200),
        provider_text="Lungenpraxis Beispielstadt (fiktiv)",
    )
    add(
        "mara",
        display_text="Migräne ohne Aura",
        icd10_code="G43.0 G",
        status="active",
        onset=_year(today, 11),
        recorded_on=today - timedelta(days=420),
        provider_text="Neurologie am Markt (fiktiv)",
    )
    add(
        "mara",
        display_text="V.a. Laktoseintoleranz",
        icd10_code="K90.4 V",
        status="suspected",
        recorded_on=today - timedelta(days=430),
        status_since_days=430,
        provider_text="Hausarztpraxis Beispielstadt (fiktiv)",
    )
    add(
        "jonas",
        display_text="Essentielle Hypertonie",
        icd10_code="I10.90 G",
        status="active",
        onset=_month(today, 30),
        recorded_on=today - timedelta(days=90),
        provider_text="Hausarztpraxis Beispielstadt (fiktiv)",
    )
    add(
        "jonas",
        display_text="Lumbago",
        icd10_code="M54.5",
        status="resolved",
        onset=_month(today, 20),
        resolved=_month(today, 18),
        recorded_on=today - timedelta(days=600),
    )
    add(
        "lina",
        display_text="Atopisches Ekzem",
        icd10_code="L20.8 G",
        status="active",
        onset=_year(today, 8),
        recorded_on=today - timedelta(days=150),
        provider_text="Kinderarztpraxis Sonnenschein (fiktiv)",
    )
    add(
        "lina",
        display_text="Akute Mittelohrentzündung",
        icd10_code="H66.0",
        status="resolved",
        onset=_month(today, 14),
        resolved=_month(today, 14),
        recorded_on=today - timedelta(days=425),
    )
    add(
        "paul",
        display_text="Pseudokrupp",
        icd10_code="J38.5",
        status="resolved",
        onset=_month(today, 8),
        resolved=_month(today, 8),
        recorded_on=today - timedelta(days=240),
        provider_text="Kinderarztpraxis Sonnenschein (fiktiv)",
    )
    session.add_all(rows)
    session.flush()
