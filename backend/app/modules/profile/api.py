"""Router mounted at ``/api/v1/profile`` (Persönliche Übersicht).

* ``/insurances``  insurances and cards; ``isPrimary`` is unique per person (setting one unsets the others);
  card photos are linked documents (``cardFrontDocumentId`` / ``cardBackDocumentId``)
* ``/care-team``   the person's providers with a role (providers themselves: ``/api/v1/providers``)
* ``/passes``      passports and documents and where they are kept (``documentId`` = optional scan)

Base data (name, birth date, sex, blood group, emergency contacts) is edited through ``/api/v1/persons``.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.providers.models import Provider
from app.db import SessionDep
from app.errors import bad_request, conflict, not_found
from app.modules.profile import service
from app.modules.profile.models import ProfileCareMember, ProfileInsurance, ProfilePass
from app.modules.profile.schemas import (
    ProfileCareMemberCreate,
    ProfileCareMemberRead,
    ProfileCareMemberUpdate,
    ProfileInsuranceCreate,
    ProfileInsuranceRead,
    ProfileInsuranceUpdate,
    ProfilePassCreate,
    ProfilePassRead,
    ProfilePassUpdate,
)
from app.schemas import Page

router = APIRouter()

_CARD_FIELDS = {"card_front_document_id": service.CARD_FRONT, "card_back_document_id": service.CARD_BACK}


def _today() -> date:
    return date.today()


def _check_document(session: Session, person_id: str, document_id: str | None) -> None:
    if not document_id:
        return
    document = session.get(Document, document_id)
    if document is None or document.person_id != person_id:
        raise bad_request("invalid_document", "Document not found for this person")


def _check_provider(session: Session, provider_id: str) -> None:
    if session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _check_validity(valid_from: date | None, valid_until: date | None) -> None:
    if valid_from and valid_until and valid_until < valid_from:
        raise bad_request("validity_order", "validUntil must not be before validFrom")


def _required(changes: dict[str, Any], *fields: str) -> None:
    for name in fields:
        if name in changes and changes[name] is None:
            raise bad_request("required_field", f"{name} cannot be empty")


def _load[T: (ProfileInsurance, ProfileCareMember, ProfilePass)](
    session: Session, user: User, model: type[T], entity_id: str, what: str, *, write: bool = False
) -> T:
    row = session.get(model, entity_id)
    if row is None:
        raise not_found(what)
    require_person_access(session, user, row.person_id, write=write)
    return row


# --- insurances ----------------------------------------------------------------------------------
def _insurance_read(session: Session, row: ProfileInsurance) -> ProfileInsuranceRead:
    return service.insurance_reads(session, [row], _today())[0]


def _link_cards(session: Session, row: ProfileInsurance, changes: dict[str, Any], user_id: str) -> None:
    for field, relation in _CARD_FIELDS.items():
        if field in changes:
            service.set_document_link(
                session,
                from_type=service.INSURANCE_ENTITY,
                from_id=row.id,
                person_id=row.person_id,
                relation=relation,
                document_id=changes[field],
                user_id=user_id,
            )


@router.get("/insurances", response_model=Page[ProfileInsuranceRead])
def list_insurances(person: ReadablePerson, session: SessionDep) -> Page[ProfileInsuranceRead]:
    rows = service.insurances_of(session, person.id)
    return Page(items=service.insurance_reads(session, rows, _today()), total=len(rows))


@router.post("/insurances", response_model=ProfileInsuranceRead, status_code=status.HTTP_201_CREATED)
def create_insurance(body: ProfileInsuranceCreate, user: CurrentUser, session: SessionDep) -> ProfileInsuranceRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_validity(body.valid_from, body.valid_until)
    for field in _CARD_FIELDS:
        _check_document(session, body.person_id, getattr(body, field))
    row = ProfileInsurance(**body.model_dump(exclude=set(_CARD_FIELDS), by_alias=False))
    session.add(row)
    session.flush()
    if row.is_primary:
        service.make_primary(session, row)
    _link_cards(session, row, body.model_dump(include=set(_CARD_FIELDS), by_alias=False), user.id)
    session.commit()
    return _insurance_read(session, row)


@router.get("/insurances/{insurance_id}", response_model=ProfileInsuranceRead)
def get_insurance(insurance_id: str, user: CurrentUser, session: SessionDep) -> ProfileInsuranceRead:
    return _insurance_read(session, _load(session, user, ProfileInsurance, insurance_id, "insurance"))


@router.patch("/insurances/{insurance_id}", response_model=ProfileInsuranceRead)
def update_insurance(
    insurance_id: str, body: ProfileInsuranceUpdate, user: CurrentUser, session: SessionDep
) -> ProfileInsuranceRead:
    row = _load(session, user, ProfileInsurance, insurance_id, "insurance", write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    _required(changes, "kind", "company", "is_primary")
    _check_validity(changes.get("valid_from", row.valid_from), changes.get("valid_until", row.valid_until))
    for field in _CARD_FIELDS:
        _check_document(session, row.person_id, changes.get(field))
    for key, value in changes.items():
        if key not in _CARD_FIELDS:
            setattr(row, key, value)
    if changes.get("is_primary"):
        service.make_primary(session, row)
    _link_cards(session, row, changes, user.id)
    session.commit()
    return _insurance_read(session, row)


@router.delete("/insurances/{insurance_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_insurance(insurance_id: str, user: CurrentUser, session: SessionDep) -> None:
    row = _load(session, user, ProfileInsurance, insurance_id, "insurance", write=True)
    service.delete_links(session, service.INSURANCE_ENTITY, row.id)
    session.delete(row)
    session.commit()


# --- care team -----------------------------------------------------------------------------------
def _duplicate(session: Session, person_id: str, provider_id: str, role: str, exclude: str | None = None) -> None:
    query = select(ProfileCareMember.id).where(
        ProfileCareMember.person_id == person_id,
        ProfileCareMember.provider_id == provider_id,
        ProfileCareMember.role == role,
    )
    if exclude:
        query = query.where(ProfileCareMember.id != exclude)
    if session.scalar(query) is not None:
        raise conflict("duplicate_care_member", "This provider already has this role for the person")


@router.get("/care-team", response_model=Page[ProfileCareMemberRead])
def list_care_team(person: ReadablePerson, session: SessionDep) -> Page[ProfileCareMemberRead]:
    rows = service.care_of(session, person.id)
    return Page(items=service.care_reads(rows), total=len(rows))


@router.post("/care-team", response_model=ProfileCareMemberRead, status_code=status.HTTP_201_CREATED)
def create_care_member(body: ProfileCareMemberCreate, user: CurrentUser, session: SessionDep) -> ProfileCareMemberRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_provider(session, body.provider_id)
    _duplicate(session, body.person_id, body.provider_id, body.role)
    row = ProfileCareMember(**body.model_dump(by_alias=False))
    session.add(row)
    session.commit()
    return service.care_reads([row])[0]


@router.get("/care-team/{member_id}", response_model=ProfileCareMemberRead)
def get_care_member(member_id: str, user: CurrentUser, session: SessionDep) -> ProfileCareMemberRead:
    return service.care_reads([_load(session, user, ProfileCareMember, member_id, "care team entry")])[0]


@router.patch("/care-team/{member_id}", response_model=ProfileCareMemberRead)
def update_care_member(
    member_id: str, body: ProfileCareMemberUpdate, user: CurrentUser, session: SessionDep
) -> ProfileCareMemberRead:
    row = _load(session, user, ProfileCareMember, member_id, "care team entry", write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    _required(changes, "provider_id", "role")
    if "provider_id" in changes:
        _check_provider(session, changes["provider_id"])
    _duplicate(
        session, row.person_id, changes.get("provider_id", row.provider_id), changes.get("role", row.role), row.id
    )
    for key, value in changes.items():
        setattr(row, key, value)
    session.commit()
    session.refresh(row)
    return service.care_reads([row])[0]


@router.delete("/care-team/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_care_member(member_id: str, user: CurrentUser, session: SessionDep) -> None:
    row = _load(session, user, ProfileCareMember, member_id, "care team entry", write=True)
    service.delete_links(session, service.CARE_ENTITY, row.id)
    session.delete(row)
    session.commit()


# --- passes --------------------------------------------------------------------------------------
def _link_scan(session: Session, row: ProfilePass, document_id: str | None, user_id: str) -> None:
    service.set_document_link(
        session,
        from_type=service.PASSPORT_ENTITY,
        from_id=row.id,
        person_id=row.person_id,
        relation=service.SCAN,
        document_id=document_id,
        user_id=user_id,
    )


@router.get("/passes", response_model=Page[ProfilePassRead])
def list_passes(person: ReadablePerson, session: SessionDep) -> Page[ProfilePassRead]:
    rows = service.passes_of(session, person.id)
    return Page(items=service.pass_reads(session, rows), total=len(rows))


@router.post("/passes", response_model=ProfilePassRead, status_code=status.HTTP_201_CREATED)
def create_pass(body: ProfilePassCreate, user: CurrentUser, session: SessionDep) -> ProfilePassRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_document(session, body.person_id, body.document_id)
    row = ProfilePass(**body.model_dump(exclude={"document_id"}, by_alias=False))
    session.add(row)
    session.flush()
    if body.document_id:
        _link_scan(session, row, body.document_id, user.id)
    session.commit()
    return service.pass_reads(session, [row])[0]


@router.get("/passes/{pass_id}", response_model=ProfilePassRead)
def get_pass(pass_id: str, user: CurrentUser, session: SessionDep) -> ProfilePassRead:
    return service.pass_reads(session, [_load(session, user, ProfilePass, pass_id, "pass")])[0]


@router.patch("/passes/{pass_id}", response_model=ProfilePassRead)
def update_pass(pass_id: str, body: ProfilePassUpdate, user: CurrentUser, session: SessionDep) -> ProfilePassRead:
    row = _load(session, user, ProfilePass, pass_id, "pass", write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    _required(changes, "kind")
    _check_document(session, row.person_id, changes.get("document_id"))
    for key, value in changes.items():
        if key != "document_id":
            setattr(row, key, value)
    if "document_id" in changes:
        _link_scan(session, row, changes["document_id"], user.id)
    session.commit()
    return service.pass_reads(session, [row])[0]


@router.delete("/passes/{pass_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pass(pass_id: str, user: CurrentUser, session: SessionDep) -> None:
    row = _load(session, user, ProfilePass, pass_id, "pass", write=True)
    service.delete_links(session, service.PASSPORT_ENTITY, row.id)
    session.delete(row)
    session.commit()
