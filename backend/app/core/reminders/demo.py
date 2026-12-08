"""Demo reminders for the fictional family "Familie Beispiel" (purely invented, no real data)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.core.reminders.models import Reminder
from app.db import new_id

# (person key, title, days from today, rrule, status)
DEMO = [
    ("mara", "Zahnärztliche Kontrolle vereinbaren", 10, "FREQ=MONTHLY;INTERVAL=6", "open"),
    ("mara", "Rezept in der Apotheke abholen", -5, None, "done"),
    ("jonas", "Messwerte für den Hausarzttermin zusammenstellen", -3, None, "open"),
    ("lina", "Unterlagen für die Schuluntersuchung mitnehmen", 21, None, "open"),
    ("paul", "Termin beim Kinderarzt vereinbaren", 5, None, "open"),
]


def seed_demo(session: Session, persons: dict[str, str], today: dt.date) -> None:
    """Create manual demo reminders relative to ``today``. Does not commit."""
    for key, title, days, rrule, status in DEMO:
        person_id = persons.get(key)
        if person_id is None:
            continue
        due = dt.datetime.combine(today + dt.timedelta(days=days), dt.time(9, 0), tzinfo=dt.UTC)
        session.add(
            Reminder(
                person_id=person_id,
                source_module="manual",
                key=new_id(),
                origin="manual",
                title=title,
                due_at=due,
                rrule=rrule,
                status=status,
                done_at=due if status == "done" else None,
            )
        )
    session.flush()
