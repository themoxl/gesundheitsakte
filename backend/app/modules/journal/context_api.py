"""Person-scoped, read-only view of confirmed measurements near a journal event."""

from fastapi import APIRouter

from app.core.auth import CurrentUser, require_person_access
from app.db import SessionDep
from app.errors import not_found
from app.modules.journal.contextual import JournalContextRead, event_context
from app.modules.journal.models import JournalEvent

router = APIRouter()


@router.get("/events/{event_id}/context", response_model=JournalContextRead)
def get_event_context(event_id: str, user: CurrentUser, session: SessionDep) -> JournalContextRead:
    event = session.get(JournalEvent, event_id)
    if event is None:
        raise not_found("journal_event")
    require_person_access(session, user, event.person_id)
    return event_context(session, event)
