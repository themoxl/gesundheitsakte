"""Router mounted at ``/api/v1/allergies``.

``GET/POST ""`` list/create, ``GET/PATCH/DELETE /{allergy_id}``, source documents via core links
(``POST/DELETE /{allergy_id}/sources``).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.links.models import Link
from app.core.providers.models import Provider
from app.db import SessionDep
from app.errors import bad_request, not_found
from app.modules.allergies import service
from app.modules.allergies.models import Allergy
from app.modules.allergies.schemas import (
    AllergyCategory,
    AllergyCreate,
    AllergyRead,
    AllergyStatus,
    AllergyUpdate,
    SourceLinkCreate,
)
from app.schemas import Page

router = APIRouter()


def _get(session: Session, user: User, allergy_id: str, *, write: bool = False) -> Allergy:
    allergy = session.get(Allergy, allergy_id)
    if allergy is None:
        raise not_found("allergy")
    require_person_access(session, user, allergy.person_id, write=write)
    return allergy


def _check_provider(session: Session, provider_id: str | None) -> None:
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _check_document(session: Session, person_id: str, document_id: str) -> None:
    document = session.get(Document, document_id)
    if document is None or document.person_id != person_id:
        raise bad_request("invalid_document", "Document not found for this person")


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


@router.get("", response_model=Page[AllergyRead])
def list_allergies(
    person: ReadablePerson,
    session: SessionDep,
    status_: list[AllergyStatus] | None = Query(None, alias="status"),
    category: list[AllergyCategory] | None = Query(None),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[AllergyRead]:
    query = select(Allergy).where(Allergy.person_id == person.id)
    if status_:
        query = query.where(Allergy.status.in_(status_))
    if category:
        query = query.where(Allergy.category.in_(category))
    if q and q.strip():
        pattern = f"%{_escape(q.strip())}%"
        query = query.where(
            or_(Allergy.substance.ilike(pattern, escape="\\"), Allergy.reaction.ilike(pattern, escape="\\"))
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (Allergy.status, Allergy.substance, Allergy.created_at.desc())
    rows = list(session.scalars(query.order_by(*order).limit(limit).offset(offset)))
    return Page(items=service.to_read(session, rows), total=total)


@router.post("", response_model=AllergyRead, status_code=status.HTTP_201_CREATED)
def create_allergy(body: AllergyCreate, user: CurrentUser, session: SessionDep) -> AllergyRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_provider(session, body.provider_id)
    if body.source_document_id:
        _check_document(session, body.person_id, body.source_document_id)
    allergy = Allergy(**body.model_dump(exclude={"source_document_id"}, by_alias=False))
    session.add(allergy)
    session.flush()
    if body.source_document_id:
        service.link_source(session, allergy, body.source_document_id, user.id)
    session.commit()
    return service.to_read(session, [allergy])[0]


@router.get("/{allergy_id}", response_model=AllergyRead)
def get_allergy(allergy_id: str, user: CurrentUser, session: SessionDep) -> AllergyRead:
    return service.to_read(session, [_get(session, user, allergy_id)])[0]


@router.patch("/{allergy_id}", response_model=AllergyRead)
def update_allergy(allergy_id: str, body: AllergyUpdate, user: CurrentUser, session: SessionDep) -> AllergyRead:
    allergy = _get(session, user, allergy_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    for required in ("substance", "category", "verification", "status"):
        if required in changes and changes[required] is None:
            raise bad_request("required_field", f"{required} cannot be empty")
    _check_provider(session, changes.get("provider_id"))
    for key, value in changes.items():
        setattr(allergy, key, value)
    session.commit()
    return service.to_read(session, [allergy])[0]


@router.delete("/{allergy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_allergy(allergy_id: str, user: CurrentUser, session: SessionDep) -> None:
    allergy = _get(session, user, allergy_id, write=True)
    service.delete_links(session, allergy.id)
    session.delete(allergy)
    session.commit()


@router.post("/{allergy_id}/sources", response_model=AllergyRead, status_code=status.HTTP_201_CREATED)
def add_source(allergy_id: str, body: SourceLinkCreate, user: CurrentUser, session: SessionDep) -> AllergyRead:
    allergy = _get(session, user, allergy_id, write=True)
    _check_document(session, allergy.person_id, body.document_id)
    service.link_source(session, allergy, body.document_id, user.id)
    session.commit()
    return service.to_read(session, [allergy])[0]


@router.delete("/{allergy_id}/sources/{document_id}", response_model=AllergyRead)
def remove_source(allergy_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> AllergyRead:
    allergy = _get(session, user, allergy_id, write=True)
    link = session.scalar(
        select(Link).where(
            Link.from_type == service.ENTITY,
            Link.from_id == allergy.id,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == service.SOURCE_RELATION,
        )
    )
    if link is None:
        raise not_found("source link")
    session.delete(link)
    session.commit()
    return service.to_read(session, [allergy])[0]
