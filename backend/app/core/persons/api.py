from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.core.auth import AdminUser, CurrentUser, ReadablePerson, WritablePerson, accessible_person_ids
from app.core.auth.deps import can_access_person
from app.core.persons import service
from app.core.persons.models import Person
from app.core.persons.schemas import PersonCreate, PersonRead, PersonUpdate
from app.db import SessionDep
from app.errors import ApiError, conflict
from app.schemas import Page

router = APIRouter()


def _read(person: Person, can_write: bool = True) -> PersonRead:
    data = PersonRead.model_validate(person)
    data.can_write = can_write
    return data


@router.get("", response_model=Page[PersonRead])
def list_persons(user: CurrentUser, session: SessionDep) -> Page[PersonRead]:
    query = select(Person).order_by(Person.sort_order, Person.display_name)
    ids = accessible_person_ids(session, user)
    if ids is not None:
        query = query.where(Person.id.in_(ids))
    writable = accessible_person_ids(session, user, write=True)
    persons = list(session.scalars(query))
    items = [_read(p, writable is None or p.id in writable) for p in persons]
    return Page(items=items, total=len(items))


@router.post("", response_model=PersonRead, status_code=status.HTTP_201_CREATED)
def create_person(body: PersonCreate, _admin: AdminUser, session: SessionDep) -> PersonRead:
    slug = service.unique_slug(session, body.slug or body.display_name)
    data = body.model_dump(exclude={"slug", "color"}, by_alias=False)
    person = Person(**data, slug=slug, color=body.color or service.next_color(session))
    session.add(person)
    session.commit()
    return _read(person)


@router.get("/{person_id}", response_model=PersonRead)
def get_person(person: ReadablePerson, user: CurrentUser, session: SessionDep) -> PersonRead:
    return _read(person, can_access_person(session, user, person.id, write=True))


@router.patch("/{person_id}", response_model=PersonRead)
def update_person(body: PersonUpdate, person: WritablePerson, session: SessionDep) -> PersonRead:
    for key, value in body.model_dump(exclude_unset=True, by_alias=False).items():
        if key in {"display_name", "color"} and value is None:
            continue
        setattr(person, key, value)
    session.commit()
    session.refresh(person)
    return _read(person)


@router.delete("/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_person(
    person_id: str,
    _admin: AdminUser,
    session: SessionDep,
    confirm: str = Query(description="Must equal the person's slug (safety check)"),
) -> None:
    person = session.get(Person, person_id)
    if person is None:
        raise ApiError(404, "not_found", "person not found")
    if confirm != person.slug:
        raise conflict("confirm_mismatch", "confirm must equal the person's slug")
    service.delete_person_files(session, person)
    session.delete(person)
    session.commit()
