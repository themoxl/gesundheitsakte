"""Demo notes for the fictional family "Familie Beispiel" (attached to the persons; purely invented)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.core.notes.models import Note

# (person key, text, level, tags)
DEMO = [
    ("mara", "Beim nächsten Termin fragen, wann die Kontrolle wiederholt werden soll.", "info", ["arztfrage"]),
    ("jonas", "Messgerät zur Überprüfung in die Apotheke bringen.", "interesting", ["geräte"]),
    ("lina", "Impfpass zur Schuluntersuchung mitnehmen.", "info", ["schule"]),
    ("paul", "Nachfragen, ob die nächste Vorsorgeuntersuchung schon geplant werden kann.", "flagged", ["arztfrage"]),
]


def seed_demo(session: Session, persons: dict[str, str], today: dt.date) -> None:
    """Create notes on the demo persons. Does not commit."""
    for key, text, level, tags in DEMO:
        person_id = persons.get(key)
        if person_id is None:
            continue
        session.add(
            Note(person_id=person_id, target_type="person", target_id=person_id, text=text, level=level, tags=tags)
        )
    session.flush()
