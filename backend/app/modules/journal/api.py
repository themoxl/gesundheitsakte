"""CRUD and person-scoped document links for the journal."""

from __future__ import annotations

from datetime import UTC

from fastapi import APIRouter, Query, status
from pydantic import AwareDatetime
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.links.api import create_link
from app.core.links.models import Link
from app.db import SessionDep
from app.errors import bad_request, not_found
from app.modules.journal import service
from app.modules.journal.models import JournalEvent
from app.modules.journal.schemas import (
    JournalDocumentLink,
    JournalEventCreate,
    JournalEventKind,
    JournalEventRead,
    JournalEventUpdate,
)
from app.schemas import Page

router = APIRouter()


def _event(session: Session, user: User, event_id: str, *, write: bool = False) -> JournalEvent:
    event = session.get(JournalEvent, event_id)
    if event is None:
        raise not_found("journal_event")
    require_person_access(session, user, event.person_id, write=write)
    return event


@router.get("/events", response_model=Page[JournalEventRead])
def list_events(
    person: ReadablePerson,
    session: SessionDep,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    kind: JournalEventKind | None = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[JournalEventRead]:
    """Events overlapping [start, end); both bounds are optional."""
    if start is not None and end is not None and start >= end:
        raise bad_request("invalid_range", "End time must be after start time")
    query = service.overlapping_events(person.id, start, end)
    if kind is not None:
        query = query.where(JournalEvent.kind == kind)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    events = list(
        session.scalars(query.order_by(JournalEvent.start_at.desc(), JournalEvent.id).limit(limit).offset(offset))
    )
    return Page(items=service.read_events(session, events), total=total)


@router.post("/events", response_model=JournalEventRead, status_code=status.HTTP_201_CREATED)
def create_event(body: JournalEventCreate, user: CurrentUser, session: SessionDep) -> JournalEventRead:
    require_person_access(session, user, body.person_id, write=True)
    event = JournalEvent(
        **body.model_dump(exclude={"start_at", "end_at"}, by_alias=False),
        start_at=body.start_at.astimezone(UTC),
        end_at=body.end_at.astimezone(UTC) if body.end_at else None,
        source="manual",
        created_by=user.id,
    )
    session.add(event)
    session.commit()
    return service.read_events(session, [event])[0]


@router.get("/events/{event_id}", response_model=JournalEventRead)
def get_event(event_id: str, user: CurrentUser, session: SessionDep) -> JournalEventRead:
    return service.read_events(session, [_event(session, user, event_id)])[0]


@router.patch("/events/{event_id}", response_model=JournalEventRead)
def update_event(event_id: str, body: JournalEventUpdate, user: CurrentUser, session: SessionDep) -> JournalEventRead:
    event = _event(session, user, event_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if event.source != "manual" and {"kind", "start_at", "end_at"}.intersection(changes):
        raise bad_request("imported_event_read_only", "Imported event times and kind are immutable")
    if changes.get("start_at") is not None:
        changes["start_at"] = changes["start_at"].astimezone(UTC)
    if changes.get("end_at") is not None:
        changes["end_at"] = changes["end_at"].astimezone(UTC)
    start = changes.get("start_at", event.start_at)
    end = changes.get("end_at", event.end_at)
    if end is not None and end <= start:
        raise bad_request("invalid_range", "End time must be after start time")
    for key, value in changes.items():
        setattr(event, key, value)
    session.commit()
    return service.read_events(session, [event])[0]


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(event_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Delete an event and its links; never remove original documents or observations."""
    event = _event(session, user, event_id, write=True)
    session.execute(
        delete(Link).where(
            or_(
                (Link.from_type == service.ENTITY_TYPE) & (Link.from_id == event.id),
                (Link.to_type == service.ENTITY_TYPE) & (Link.to_id == event.id),
            )
        )
    )
    session.delete(event)
    session.commit()


@router.post("/events/{event_id}/documents", response_model=JournalEventRead, status_code=status.HTTP_201_CREATED)
def attach_document(
    event_id: str, body: JournalDocumentLink, user: CurrentUser, session: SessionDep
) -> JournalEventRead:
    event = _event(session, user, event_id, write=True)
    document = session.get(Document, body.document_id)
    if document is None or document.person_id != event.person_id:
        raise bad_request("invalid_document", "Document not found for this person")
    create_link(
        session,
        from_type=service.ENTITY_TYPE,
        from_id=event.id,
        to_type="document",
        to_id=document.id,
        relation=service.DOCUMENT_RELATION,
        person_id=event.person_id,
        created_by=user.id,
    )
    session.commit()
    return service.read_events(session, [event])[0]


@router.delete("/events/{event_id}/documents/{document_id}", response_model=JournalEventRead)
def detach_document(event_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> JournalEventRead:
    event = _event(session, user, event_id, write=True)
    link = session.scalar(
        select(Link).where(
            Link.from_type == service.ENTITY_TYPE,
            Link.from_id == event.id,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == service.DOCUMENT_RELATION,
            Link.person_id == event.person_id,
        )
    )
    if link is None:
        raise not_found("link")
    session.delete(link)
    session.commit()
    return service.read_events(session, [event])[0]
