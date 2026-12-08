"""Demo data for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data."""

from __future__ import annotations

import datetime
from datetime import timedelta

from sqlalchemy.orm import Session

from app.modules.allergies.models import Allergy


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional allergies for the demo family. Does not commit."""
    rows: list[Allergy] = []

    def add(person_key: str, **fields: object) -> None:
        person_id = persons.get(person_key)
        if person_id is not None:
            rows.append(Allergy(person_id=person_id, origin="manual", **fields))

    add(
        "mara",
        substance="Penicillin",
        category="medication",
        reaction="Hautausschlag am ganzen Körper",
        severity="mittel",
        verification="physician_confirmed",
        since=str(today.year - 20),
        recorded_on=today - timedelta(days=700),
        provider_text="Hausarztpraxis Beispielstadt (fiktiv)",
    )
    add(
        "mara",
        substance="Hausstaubmilben",
        category="environment",
        reaction="Niesen, juckende Augen",
        verification="self_observed",
        since=str(today.year - 6),
    )
    add(
        "jonas",
        substance="Birkenpollen",
        category="environment",
        reaction="Heuschnupfen",
        severity="Grad II laut Pass",
        verification="allergy_pass",
        recorded_on=today - timedelta(days=1500),
        provider_text="Allergologie am Park (fiktiv)",
        note="Prick-Test positiv",
    )
    add(
        "jonas",
        substance="Haselnuss",
        category="food",
        reaction="Kribbeln im Mund",
        verification="self_observed",
        status="inactive",
    )
    add(
        "lina",
        substance="Erdnuss",
        category="food",
        reaction="Quaddeln, Schwellung der Lippen",
        severity="schwer",
        verification="physician_confirmed",
        since=f"{today.year - 5}-{today.month:02d}",
        recorded_on=today - timedelta(days=1800),
        provider_text="Kinderarztpraxis Sonnenschein (fiktiv)",
    )
    session.add_all(rows)
    session.flush()
