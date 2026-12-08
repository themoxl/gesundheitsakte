"""Router, mounted at ``/api/v1/template`` (= ``/api/v1/<plugin name>``).

Person scoping: ``ReadablePerson`` / ``WritablePerson`` read ``person_id`` from path or query; for a
``person_id`` in a JSON body (or an entity's own ``person_id``) call ``require_person_access``.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.db import SessionDep
from app.errors import not_found
from app.modules._template.models import TemplateEntry
from app.modules._template.schemas import TemplateEntryCreate, TemplateEntryRead, TemplateEntryUpdate
from app.schemas import Page

router = APIRouter()


def _get(session: Session, user: User, entry_id: str, *, write: bool = False) -> TemplateEntry:
    entry = session.get(TemplateEntry, entry_id)
    if entry is None:
        raise not_found("entry")
    require_person_access(session, user, entry.person_id, write=write)
    return entry


@router.get("/entries", response_model=Page[TemplateEntryRead])
def list_entries(
    person: ReadablePerson,  # ?person_id=... (403/404 if not accessible)
    session: SessionDep,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[TemplateEntryRead]:
    query = select(TemplateEntry).where(TemplateEntry.person_id == person.id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(TemplateEntry.entry_date.desc()).limit(limit).offset(offset))
    return Page(items=[TemplateEntryRead.model_validate(r) for r in rows], total=total)


@router.post("/entries", response_model=TemplateEntryRead, status_code=status.HTTP_201_CREATED)
def create_entry(body: TemplateEntryCreate, user: CurrentUser, session: SessionDep) -> TemplateEntryRead:
    require_person_access(session, user, body.person_id, write=True)
    entry = TemplateEntry(**body.model_dump(by_alias=False))
    session.add(entry)
    session.commit()
    return TemplateEntryRead.model_validate(entry)


@router.get("/entries/{entry_id}", response_model=TemplateEntryRead)
def get_entry(entry_id: str, user: CurrentUser, session: SessionDep) -> TemplateEntryRead:
    return TemplateEntryRead.model_validate(_get(session, user, entry_id))


@router.patch("/entries/{entry_id}", response_model=TemplateEntryRead)
def update_entry(entry_id: str, body: TemplateEntryUpdate, user: CurrentUser, session: SessionDep):
    entry = _get(session, user, entry_id, write=True)
    for key, value in body.model_dump(exclude_unset=True, by_alias=False).items():
        setattr(entry, key, value)
    session.commit()
    return TemplateEntryRead.model_validate(entry)


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_get(session, user, entry_id, write=True))
    session.commit()
