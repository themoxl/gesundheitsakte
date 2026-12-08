"""Read helpers used by the journal API and providers."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.documents.models import Document
from app.core.links.models import Link
from app.modules.journal.models import JournalEvent
from app.modules.journal.schemas import JournalEventRead
from app.schemas import EntityRef

ENTITY_TYPE = "journal_event"
DOCUMENT_RELATION = "attachment"


def record_home_assistant_event(
    session: Session,
    *,
    person_id: str,
    user_id: str,
    kind: str,
    title: str,
    start_at: datetime,
    end_at: datetime | None,
    description: str | None,
    tags: list[str],
    source_ref: str | None,
) -> tuple[JournalEvent, bool]:
    """Record an explicitly requested event from Home Assistant, not a medical interpretation.

    A stable external reference makes retries harmless. The existing unique
    constraint scopes it to this person and source. No source event is overwritten.
    The caller has already checked token permissions and validated the payload.
    """
    source = "integration:home-assistant"

    def find_existing() -> JournalEvent | None:
        if source_ref is None:
            return None
        return session.scalar(
            select(JournalEvent).where(
                JournalEvent.person_id == person_id,
                JournalEvent.source == source,
                JournalEvent.source_ref == source_ref,
            )
        )

    existing = find_existing()
    if existing is not None:
        return existing, False
    event = JournalEvent(
        person_id=person_id,
        created_by=user_id,
        kind=kind,
        title=title,
        start_at=start_at.astimezone(UTC),
        end_at=end_at.astimezone(UTC) if end_at else None,
        description=description,
        tags=tags,
        source=source,
        source_ref=source_ref,
    )
    try:
        with session.begin_nested():
            session.add(event)
            session.flush()
    except IntegrityError:
        existing = find_existing()
        if existing is None:
            raise
        return existing, False
    return event, True


def event_url(event_id: str) -> str:
    return f"/journal?event={event_id}"


def overlapping_events(person_id: str, start: datetime | None = None, end: datetime | None = None):
    """Event intervals overlap [start, end); points lie inside [start, end)."""
    query = select(JournalEvent).where(JournalEvent.person_id == person_id)
    if start is not None:
        query = query.where(
            or_(
                and_(JournalEvent.end_at.is_(None), JournalEvent.start_at >= start),
                JournalEvent.end_at > start,
            )
        )
    if end is not None:
        query = query.where(JournalEvent.start_at < end)
    return query


def read_events(session: Session, events: list[JournalEvent]) -> list[JournalEventRead]:
    """Project event data and linked documents in one query (not one query per event)."""
    if not events:
        return []
    person_id = events[0].person_id
    ids = [row.id for row in events]
    documents: dict[str, list[EntityRef]] = {}
    rows = session.execute(
        select(Link.from_id, Document.id, Document.title, Document.original_filename)
        .join(Document, (Document.id == Link.to_id) & (Document.person_id == Link.person_id))
        .where(
            Link.from_type == ENTITY_TYPE,
            Link.from_id.in_(ids),
            Link.to_type == "document",
            Link.relation == DOCUMENT_RELATION,
            Link.person_id == person_id,
        )
        .order_by(Link.created_at, Link.id)
    )
    for event_id, document_id, title, filename in rows:
        documents.setdefault(event_id, []).append(EntityRef(type="document", id=document_id, label=title or filename))
    result: list[JournalEventRead] = []
    for row in events:
        item = JournalEventRead.model_validate(row)
        item.details = row.details_json
        item.documents = documents.get(row.id, [])
        result.append(item)
    return result
