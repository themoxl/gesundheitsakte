"""Cards (thea.md §1/§4): a proposal is only written on the human's click - a reminder or a note tagged
``arztfrage``, never medical data."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.auth.models import User
from app.core.notes.models import Note
from app.core.reminders.models import Reminder
from app.core.thea.models import TheaCard
from app.db import utcnow
from app.errors import conflict

DEFAULT_REMINDER_DAYS = 7


def stale_check(card: TheaCard, active_person_id: str | None) -> None:
    if active_person_id is not None and active_person_id != card.subject_person_id:
        card.status = "veraltet"
        raise conflict("card_stale", "The person was switched; this proposal is no longer valid")


def apply_card(session: Session, user: User, card: TheaCard) -> tuple[str, str]:
    """Create the reminder or note for ``card``. Caller commits. Returns ``(type, id)``."""
    if card.status != "offen":
        raise conflict("card_closed", "The proposal was already decided")
    if card.kind == "erinnerung":
        reminder = Reminder(
            person_id=card.subject_person_id,
            source_module="thea",
            key=f"thea:{card.id}",
            origin="thea",
            title=card.title[:300],
            details=card.details,
            due_at=card.due_at or utcnow() + timedelta(days=DEFAULT_REMINDER_DAYS),
        )
        session.add(reminder)
        session.flush()
        result = ("reminder", reminder.id)
    else:
        text = card.title if not card.details else f"{card.title}\n\n{card.details}"
        note = Note(
            person_id=card.subject_person_id,
            target_type="person",
            target_id=card.subject_person_id,
            text=text,
            level="info",
            tags=["arztfrage"],
            created_by=user.id,
        )
        session.add(note)
        session.flush()
        result = ("note", note.id)
    card.status = "uebernommen"
    card.result_type, card.result_id = result
    return result
