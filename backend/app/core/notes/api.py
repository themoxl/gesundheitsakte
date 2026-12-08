from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, accessible_person_ids, require_person_access
from app.core.auth.models import User
from app.core.notes.models import Note
from app.core.notes.schemas import NoteCounts, NoteCreate, NoteLevel, NoteRead, NoteTagCount, NoteUpdate
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import ApiError, bad_request, conflict, not_found
from app.plugins import Registry
from app.schemas import Page

router = APIRouter()


def resolve_target(
    session: Session, registry: Registry, user: User, target_type: str, target_id: str, *, write: bool
) -> str | None:
    """Check that the target exists and the user may access it; returns its person_id (or None)."""
    if target_type not in registry.entity_types:
        raise bad_request("unknown_target_type", f"Entity type {target_type!r} is not registered")
    entity = registry.resolve_entity(session, target_type, target_id)
    if entity is None:
        raise not_found("target")
    if entity.person_id is not None:
        require_person_access(session, user, entity.person_id, write=write)
    return entity.person_id


def _get(session: Session, user: User, note_id: str, *, write: bool) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise not_found("note")
    if note.person_id is not None:
        require_person_access(session, user, note.person_id, write=write)
    return note


def _scoped(session: Session, user: User, person_id: str | None):
    query = select(Note)
    if person_id is not None:
        require_person_access(session, user, person_id)
        return query.where(Note.person_id == person_id)
    ids = accessible_person_ids(session, user)
    if ids is not None:
        query = query.where((Note.person_id.in_(ids)) | (Note.person_id.is_(None)))
    return query


def _read(note: Note, session: Session | None = None, registry: Registry | None = None) -> NoteRead:
    data = NoteRead.model_validate(note)
    if session is not None and registry is not None:
        entity = registry.resolve_entity(session, note.target_type, note.target_id)
        if entity is not None:
            data.target_label = entity.label or None
            data.target_url = entity.url
    return data


@router.get("", response_model=Page[NoteRead])
def list_notes(
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    target_type: str | None = None,
    target_id: str | None = None,
    person_id: str | None = None,
    tag: str | None = None,
    level: NoteLevel | None = None,
    q: str | None = Query(None, max_length=200, description="Text contains (case-insensitive)"),
    resolve: bool = Query(False, description="Fill targetLabel/targetUrl (global notes page)"),
    order: str = Query("created", pattern="^(created|newest|updated)$"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[NoteRead]:
    query = _scoped(session, user, person_id)
    if target_type:
        query = query.where(Note.target_type == target_type)
    if target_id:
        query = query.where(Note.target_id == target_id)
    if level:
        query = query.where(Note.level == level)
    if q and q.strip():
        query = query.where(Note.text.ilike(f"%{q.strip()}%"))
    sort = {
        "created": Note.created_at,
        "newest": Note.created_at.desc(),
        "updated": Note.updated_at.desc(),
    }[order]
    rows = list(session.scalars(query.order_by(sort)))
    if tag:  # JSON array filter in Python (portable), case-insensitive like the tag input
        wanted = tag.strip().casefold()
        rows = [n for n in rows if any(t.casefold() == wanted for t in (n.tags or []))]
    total = len(rows)
    page = rows[offset : offset + limit]
    return Page(items=[_read(n, session, registry) if resolve else _read(n) for n in page], total=total)


@router.get("/tags", response_model=list[NoteTagCount])
def list_tags(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> list[NoteTagCount]:
    """All tags in use (accessible notes) with counts - for tag suggestions and filters."""
    counts: dict[str, tuple[str, int]] = {}
    for tags in session.scalars(_scoped(session, user, person_id).with_only_columns(Note.tags)):
        for tag in tags or []:
            key = tag.casefold()
            spelled, count = counts.get(key, (tag, 0))
            counts[key] = (spelled, count + 1)
    return [NoteTagCount(tag=t, count=n) for t, n in sorted(counts.values(), key=lambda x: (-x[1], x[0].casefold()))]


@router.get("/counts", response_model=NoteCounts)
def note_counts(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> NoteCounts:
    base = _scoped(session, user, person_id).subquery()
    rows = dict(session.execute(select(base.c.level, func.count()).group_by(base.c.level)).all())
    return NoteCounts(
        total=sum(rows.values()),
        info=rows.get("info", 0),
        interesting=rows.get("interesting", 0),
        flagged=rows.get("flagged", 0),
    )


@router.post("", response_model=NoteRead, status_code=status.HTTP_201_CREATED)
def create_note(body: NoteCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> NoteRead:
    person_id = resolve_target(session, registry, user, body.target_type, body.target_id, write=True)
    note = Note(
        person_id=person_id,
        target_type=body.target_type,
        target_id=body.target_id,
        anchor_json=body.anchor,
        text=body.text,
        level=body.level,
        tags=body.tags,
        created_by=user.id,
    )
    session.add(note)
    session.commit()
    return _read(note)


@router.get("/{note_id}", response_model=NoteRead)
def get_note(note_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> NoteRead:
    return _read(_get(session, user, note_id, write=False), session, registry)


@router.patch("/{note_id}", response_model=NoteRead, responses={409: {"description": "version_conflict"}})
def update_note(note_id: str, body: NoteUpdate, user: CurrentUser, session: SessionDep) -> NoteRead:
    note = _get(session, user, note_id, write=True)
    if body.version != note.version:
        raise ApiError(
            409,
            "version_conflict",
            "The note was changed elsewhere",
            current=NoteRead.model_validate(note).model_dump(mode="json"),
        )
    changes = body.model_dump(exclude_unset=True, exclude={"version"}, by_alias=False)
    if "text" in changes and changes["text"] is not None:
        note.text = changes["text"]
    if changes.get("level") is not None:
        note.level = changes["level"]
    if changes.get("tags") is not None:
        note.tags = changes["tags"]
    if "anchor" in changes:
        note.anchor_json = changes["anchor"]
    note.version += 1
    session.commit()
    return _read(note)


@router.delete(
    "/{note_id}", status_code=status.HTTP_204_NO_CONTENT, responses={409: {"description": "version_conflict"}}
)
def delete_note(note_id: str, user: CurrentUser, session: SessionDep, version: int | None = None) -> None:
    note = _get(session, user, note_id, write=True)
    if version is not None and version != note.version:
        raise conflict(
            "version_conflict",
            "The note was changed elsewhere",
            current=NoteRead.model_validate(note).model_dump(mode="json"),
        )
    session.delete(note)
    session.commit()


def notes_for_targets(session: Session, targets: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """Note counts per ``(type, id)`` (used by the timeline context panel and Thea)."""
    if not targets:
        return {}
    conditions = [(Note.target_type == t) & (Note.target_id == i) for t, i in targets]
    rows = session.execute(
        select(Note.target_type, Note.target_id, func.count())
        .where(or_(*conditions))
        .group_by(Note.target_type, Note.target_id)
    ).all()
    return {(str(t), str(i)): int(n) for t, i, n in rows}
