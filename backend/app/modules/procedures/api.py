"""Router mounted at ``/api/v1/procedures``.

``GET/POST ""`` list/create, ``GET /imaging-studies`` (candidates via the entity-type contract),
``GET/PATCH/DELETE /{procedure_id}``, report documents (``/{procedure_id}/reports``) and imaging studies
(``/{procedure_id}/imaging-studies``) via core links.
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
from app.deps import RegistryDep
from app.errors import bad_request, not_found
from app.modules.procedures import service
from app.modules.procedures.models import Procedure
from app.modules.procedures.schemas import (
    HearingMeasurements,
    ImagingLinkCreate,
    ImagingStudyOptions,
    ProcedureCreate,
    ProcedureKind,
    ProcedureRead,
    ProcedureUpdate,
    ReportLinkCreate,
)
from app.schemas import Page

router = APIRouter()


def _get(session: Session, user: User, procedure_id: str, *, write: bool = False) -> Procedure:
    procedure = session.get(Procedure, procedure_id)
    if procedure is None:
        raise not_found("procedure")
    require_person_access(session, user, procedure.person_id, write=write)
    return procedure


def _check_provider(session: Session, provider_id: str | None) -> None:
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _check_document(session: Session, person_id: str, document_id: str) -> None:
    document = session.get(Document, document_id)
    if document is None or document.person_id != person_id:
        raise bad_request("invalid_document", "Document not found for this person")


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


def _delete_link(session: Session, procedure: Procedure, to_type: str, to_id: str, relation: str) -> None:
    link = session.scalar(
        select(Link).where(
            Link.from_type == service.ENTITY,
            Link.from_id == procedure.id,
            Link.to_type == to_type,
            Link.to_id == to_id,
            Link.relation == relation,
        )
    )
    if link is None:
        raise not_found("link")
    session.delete(link)


@router.get("/imaging-studies", response_model=ImagingStudyOptions)
def imaging_studies(person: ReadablePerson, session: SessionDep) -> ImagingStudyOptions:
    """Imaging studies of the person that can be linked (``available: false`` without an imaging module)."""
    return service.imaging_options(session, person.id)


@router.get("", response_model=Page[ProcedureRead])
def list_procedures(
    person: ReadablePerson,
    session: SessionDep,
    kind: list[ProcedureKind] | None = Query(None),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[ProcedureRead]:
    query = select(Procedure).where(Procedure.person_id == person.id)
    if kind:
        query = query.where(Procedure.kind.in_(kind))
    if q and q.strip():
        pattern = f"%{_escape(q.strip())}%"
        query = query.where(
            or_(
                Procedure.title.ilike(pattern, escape="\\"),
                Procedure.body_region.ilike(pattern, escape="\\"),
                Procedure.findings_summary.ilike(pattern, escape="\\"),
            )
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (Procedure.performed_on.desc(), Procedure.created_at.desc())
    rows = list(session.scalars(query.order_by(*order).limit(limit).offset(offset)))
    return Page(items=service.to_read(session, rows), total=total)


@router.post("", response_model=ProcedureRead, status_code=status.HTTP_201_CREATED)
def create_procedure(body: ProcedureCreate, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_provider(session, body.provider_id)
    if body.report_document_id:
        _check_document(session, body.person_id, body.report_document_id)
    procedure = Procedure(**body.model_dump(exclude={"report_document_id"}, by_alias=False))
    session.add(procedure)
    session.flush()
    if body.report_document_id:
        service.link_report(session, procedure, body.report_document_id, user.id)
    session.commit()
    return service.to_read(session, [procedure])[0]


@router.get("/{procedure_id}", response_model=ProcedureRead)
def get_procedure(procedure_id: str, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    return service.to_read(session, [_get(session, user, procedure_id)])[0]


@router.get("/{procedure_id}/hearing", response_model=HearingMeasurements)
def get_hearing_measurements(procedure_id: str, user: CurrentUser, session: SessionDep) -> HearingMeasurements:
    procedure = _get(session, user, procedure_id)
    return HearingMeasurements.model_validate(procedure.hearing_measurements or {})


@router.put("/{procedure_id}/hearing", response_model=HearingMeasurements)
def save_hearing_measurements(
    procedure_id: str, body: HearingMeasurements, user: CurrentUser, session: SessionDep
) -> HearingMeasurements:
    procedure = _get(session, user, procedure_id, write=True)
    procedure.hearing_measurements = None if body.is_empty() else body.model_dump(mode="json", by_alias=False)
    session.commit()
    return body


@router.patch("/{procedure_id}", response_model=ProcedureRead)
def update_procedure(procedure_id: str, body: ProcedureUpdate, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    procedure = _get(session, user, procedure_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    for required in ("kind", "title", "performed_on"):
        if required in changes and changes[required] is None:
            raise bad_request("required_field", f"{required} cannot be empty")
    _check_provider(session, changes.get("provider_id"))
    for key, value in changes.items():
        setattr(procedure, key, value)
    session.commit()
    return service.to_read(session, [procedure])[0]


@router.delete("/{procedure_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_procedure(procedure_id: str, user: CurrentUser, session: SessionDep) -> None:
    procedure = _get(session, user, procedure_id, write=True)
    service.delete_links(session, procedure.id)
    session.delete(procedure)
    session.commit()


@router.post("/{procedure_id}/reports", response_model=ProcedureRead, status_code=status.HTTP_201_CREATED)
def add_report(procedure_id: str, body: ReportLinkCreate, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    procedure = _get(session, user, procedure_id, write=True)
    _check_document(session, procedure.person_id, body.document_id)
    service.link_report(session, procedure, body.document_id, user.id)
    session.commit()
    return service.to_read(session, [procedure])[0]


@router.delete("/{procedure_id}/reports/{document_id}", response_model=ProcedureRead)
def remove_report(procedure_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    procedure = _get(session, user, procedure_id, write=True)
    _delete_link(session, procedure, "document", document_id, service.REPORT_RELATION)
    session.commit()
    return service.to_read(session, [procedure])[0]


@router.post("/{procedure_id}/imaging-studies", response_model=ProcedureRead, status_code=status.HTTP_201_CREATED)
def add_imaging_study(
    procedure_id: str, body: ImagingLinkCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> ProcedureRead:
    procedure = _get(session, user, procedure_id, write=True)
    if service.IMAGING_TYPE not in registry.entity_types:
        raise bad_request("imaging_unavailable", "No imaging module is installed")
    entity = registry.resolve_entity(session, service.IMAGING_TYPE, body.study_id)
    if entity is None or (entity.person_id is not None and entity.person_id != procedure.person_id):
        raise bad_request("invalid_imaging_study", "Imaging study not found for this person")
    service.link_imaging(session, procedure, body.study_id, user.id)
    session.commit()
    return service.to_read(session, [procedure])[0]


@router.delete("/{procedure_id}/imaging-studies/{study_id}", response_model=ProcedureRead)
def remove_imaging_study(procedure_id: str, study_id: str, user: CurrentUser, session: SessionDep) -> ProcedureRead:
    procedure = _get(session, user, procedure_id, write=True)
    _delete_link(session, procedure, service.IMAGING_TYPE, study_id, service.IMAGING_RELATION)
    session.commit()
    return service.to_read(session, [procedure])[0]
