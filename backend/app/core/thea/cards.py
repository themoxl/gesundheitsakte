"""Cards (thea.md §1/§4): a proposal is only written on the human's click - a reminder or a note tagged
``arztfrage`` (attached to the record the card is about), never medical data. An ``erfassen`` card writes nothing:
it starts reading the values of a document or an examination's photos, and the human checks and takes them over."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.auth.models import User
from app.core.notes.models import Note
from app.core.reminders.models import Reminder
from app.core.thea.models import TheaCard
from app.db import utcnow
from app.errors import conflict
from app.plugins import registry_of

DEFAULT_REMINDER_DAYS = 7


def stale_check(card: TheaCard, active_person_id: str | None) -> None:
    if active_person_id is not None and active_person_id != card.subject_person_id:
        card.status = "veraltet"
        raise conflict("card_stale", "The person was switched; this proposal is no longer valid")


def apply_card(session: Session, user: User, card: TheaCard) -> tuple[str, str]:
    """Create the reminder or note for ``card`` (nothing for ``erfassen``). Caller commits. Returns ``(type, id)``."""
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
    elif card.kind == "erfassen":
        result = ("capture", card.target_id or "")
    else:
        text = card.title if not card.details else f"{card.title}\n\n{card.details}"
        target_type, target_id = _note_target(session, card)
        note = Note(
            person_id=card.subject_person_id,
            target_type=target_type,
            target_id=target_id,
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


def _note_target(session: Session, card: TheaCard) -> tuple[str, str]:
    """The record the card is about, if it still exists and belongs to the person; otherwise the person."""
    if card.target_type and card.target_id:
        entity = registry_of(session).resolve_entity(session, card.target_type, card.target_id)
        if entity is not None and entity.person_id == card.subject_person_id:
            return entity.type, entity.id
    return "person", card.subject_person_id
