"""Synthetic journal events for the demo family (never real data)."""

from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.i18n import DISPLAY_TZ
from app.modules.journal.models import JournalEvent


def seed_demo(session: Session, persons: dict[str, str], today: date) -> None:
    for who, kind, title, days_ago, hour, duration, description in (
        ("mara", "sport", "Fahrradtour (Demo)", 5, 16, 45, "Fiktiver Ausflug im Park."),
        ("mara", "sleep", "Nachtschlaf (Demo)", 4, 22, 450, None),
        ("mara", "coffee", "Kaffee (Demo)", 3, 10, 0, None),
        ("jonas", "sport", "Spaziergang (Demo)", 5, 18, 30, "Fiktive Bewegungseinheit."),
    ):
        person_id = persons.get(who)
        if person_id is None:
            continue
        start = datetime.combine(today - timedelta(days=days_ago), time(hour), tzinfo=DISPLAY_TZ)
        session.add(
            JournalEvent(
                person_id=person_id,
                kind=kind,
                title=title,
                start_at=start,
                end_at=start + timedelta(minutes=duration) if duration else None,
                description=description,
                source="manual",
                tags=["demo"],
            )
        )
