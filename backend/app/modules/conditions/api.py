"""Router mounted at ``/api/v1/conditions``.

``GET/POST ""`` list/create, ``GET/PATCH/DELETE /{condition_id}``, source documents via core links
(``POST/DELETE /{condition_id}/sources``), ICD-10-GM autocomplete ``GET /icd10gm`` + ``GET /icd10gm/status``.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.links.models import Link
from app.core.providers.models import Provider
from app.db import SessionDep, utcnow
from app.errors import bad_request, not_found
from app.modules.conditions import icd10gm, service
from app.modules.conditions.models import Condition
from app.modules.conditions.schemas import (
    ConditionCreate,
    ConditionRead,
    ConditionStatus,
    ConditionUpdate,
    IcdCodeRead,
    IcdStatus,
    SourceLinkCreate,
)
from app.schemas import Page

router = APIRouter()


def _get(session: Session, user: User, condition_id: str, *, write: bool = False) -> Condition:
    condition = session.get(Condition, condition_id)
    if condition is None:
        raise not_found("condition")
    require_person_access(session, user, condition.person_id, write=write)
    return condition


def _check_provider(session: Session, provider_id: str | None) -> None:
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _check_document(session: Session, person_id: str, document_id: str) -> None:
    document = session.get(Document, document_id)
    if document is None or document.person_id != person_id:
        raise bad_request("invalid_document", "Document not found for this person")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/icd10gm", response_model=list[IcdCodeRead])
def search_icd(
    _user: CurrentUser,
    session: SessionDep,
    q: str = Query(min_length=1, max_length=100),
    limit: int = Query(20, ge=1, le=100),
) -> list[IcdCodeRead]:
    """Autocomplete over the locally imported ICD-10-GM (empty until ``app import-icd10gm`` ran)."""
    return [IcdCodeRead.model_validate(c) for c in icd10gm.search_codes(session, q, limit)]


@router.get("/icd10gm/status", response_model=IcdStatus)
def icd_status(_user: CurrentUser, session: SessionDep) -> IcdStatus:
    latest = icd10gm.latest_import(session)
    return IcdStatus(
        count=icd10gm.code_count(session),
        version=latest.version if latest else None,
        source_format=latest.source_format if latest else None,
        imported_at=latest.imported_at if latest else None,
    )


@router.get("", response_model=Page[ConditionRead])
def list_conditions(
    person: ReadablePerson,
    session: SessionDep,
    status_: list[ConditionStatus] | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[ConditionRead]:
    query = select(Condition).where(Condition.person_id == person.id)
    if status_:
        query = query.where(Condition.status.in_(status_))
    if q and q.strip():
        pattern = f"%{_escape(q.strip())}%"
        query = query.where(
            or_(Condition.display_text.ilike(pattern, escape="\\"), Condition.icd10_code.ilike(pattern, escape="\\"))
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (
        Condition.recorded_on.desc().nulls_last(),
        Condition.onset.desc().nulls_last(),
        Condition.created_at.desc(),
    )
    rows = list(session.scalars(query.order_by(*order).limit(limit).offset(offset)))
    return Page(items=service.to_read(session, rows), total=total)


@router.post("", response_model=ConditionRead, status_code=status.HTTP_201_CREATED)
def create_condition(body: ConditionCreate, user: CurrentUser, session: SessionDep) -> ConditionRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_provider(session, body.provider_id)
    if body.source_document_id:
        _check_document(session, body.person_id, body.source_document_id)
    condition = Condition(**body.model_dump(exclude={"source_document_id"}, by_alias=False))
    session.add(condition)
    session.flush()
    if body.source_document_id:
        service.link_source(session, condition, body.source_document_id, user.id)
    session.commit()
    return service.to_read(session, [condition])[0]


@router.get("/{condition_id}", response_model=ConditionRead)
def get_condition(condition_id: str, user: CurrentUser, session: SessionDep) -> ConditionRead:
    return service.to_read(session, [_get(session, user, condition_id)])[0]


@router.patch("/{condition_id}", response_model=ConditionRead)
def update_condition(condition_id: str, body: ConditionUpdate, user: CurrentUser, session: SessionDep) -> ConditionRead:
    condition = _get(session, user, condition_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if changes.get("display_text", "") is None or changes.get("status", "") is None:
        raise bad_request("required_field", "display_text and status cannot be empty")
    _check_provider(session, changes.get("provider_id"))
    if "status" in changes and changes["status"] != condition.status:
        condition.status_changed_at = utcnow()
    for key, value in changes.items():
        setattr(condition, key, value)
    session.commit()
    return service.to_read(session, [condition])[0]


@router.delete("/{condition_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_condition(condition_id: str, user: CurrentUser, session: SessionDep) -> None:
    condition = _get(session, user, condition_id, write=True)
    service.delete_links(session, condition.id)
    session.delete(condition)
    session.commit()


@router.post("/{condition_id}/sources", response_model=ConditionRead, status_code=status.HTTP_201_CREATED)
def add_source(condition_id: str, body: SourceLinkCreate, user: CurrentUser, session: SessionDep) -> ConditionRead:
    condition = _get(session, user, condition_id, write=True)
    _check_document(session, condition.person_id, body.document_id)
    service.link_source(session, condition, body.document_id, user.id)
    session.commit()
    return service.to_read(session, [condition])[0]


@router.delete("/{condition_id}/sources/{document_id}", response_model=ConditionRead)
def remove_source(condition_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> ConditionRead:
    condition = _get(session, user, condition_id, write=True)
    link = session.scalar(
        select(Link).where(
            Link.from_type == service.ENTITY,
            Link.from_id == condition.id,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == service.SOURCE_RELATION,
        )
    )
    if link is None:
        raise not_found("source link")
    session.delete(link)
    session.commit()
    return service.to_read(session, [condition])[0]
