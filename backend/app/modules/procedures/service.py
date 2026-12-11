"""Read-model helpers of the procedures module (links to reports and imaging studies via core links).

Imaging studies are reached only through the entity-type contract (``imaging_study``, registered by the
imaging module): this module never imports it and works when it is absent.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.body.derive import derive_body_region
from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.providers.models import Provider
from app.modules.procedures.models import Procedure
from app.modules.procedures.schemas import ImagingStudyOptions, ImagingStudyRef, ProcedureRead
from app.plugins import registry_of
from app.schemas import EntityRef

ENTITY = "procedure"
REPORT_RELATION = "report"
IMAGING_TYPE = "imaging_study"
IMAGING_RELATION = "imaging_study"


def _links(session: Session, ids: Sequence[str], relation: str) -> list[Link]:
    if not ids:
        return []
    return list(
        session.scalars(
            select(Link)
            .where(Link.from_type == ENTITY, Link.from_id.in_(ids), Link.relation == relation)
            .order_by(Link.created_at)
        )
    )


def report_refs(session: Session, ids: Sequence[str]) -> dict[str, list[EntityRef]]:
    registry = registry_of(session)
    out: dict[str, list[EntityRef]] = {}
    for link in _links(session, ids, REPORT_RELATION):
        entity = registry.resolve_entity(session, link.to_type, link.to_id)
        if entity is None:
            continue
        out.setdefault(link.from_id, []).append(EntityRef(type=link.to_type, id=link.to_id, label=entity.label))
    return out


def imaging_refs(session: Session, ids: Sequence[str]) -> dict[str, list[ImagingStudyRef]]:
    registry = registry_of(session)
    out: dict[str, list[ImagingStudyRef]] = {}
    for link in _links(session, ids, IMAGING_RELATION):
        entity = registry.resolve_entity(session, link.to_type, link.to_id)
        ref = (
            ImagingStudyRef(id=link.to_id, label=entity.label or link.to_id, url=entity.url, available=True)
            if entity is not None
            else ImagingStudyRef(id=link.to_id, label=link.to_id, url=None, available=False)
        )
        out.setdefault(link.from_id, []).append(ref)
    return out


def provider_names(session: Session, ids: Sequence[str | None]) -> dict[str, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = session.execute(select(Provider.id, Provider.name).where(Provider.id.in_(wanted)))
    return {pid: name for pid, name in rows}


def _names_the_ears(row: Procedure) -> bool:
    found = derive_body_region(row.body_region) or derive_body_region(row.title)
    return any(item.area == "ear" for item in found)


def is_about_hearing(row: Procedure) -> bool:
    """Hearing measurements recorded, or region or title name the ears ("Tonaudiogramm", "Hörtest", "Ohr")."""
    return row.hearing_measurements is not None or _names_the_ears(row)


def to_read(session: Session, rows: Sequence[Procedure]) -> list[ProcedureRead]:
    ids = [r.id for r in rows]
    with_hearing = (
        set(
            session.scalars(
                select(Procedure.id).where(Procedure.id.in_(ids), Procedure.hearing_measurements.is_not(None))
            )
        )
        if ids
        else set()
    )
    reports = report_refs(session, ids)
    studies = imaging_refs(session, ids)
    names = provider_names(session, [r.provider_id for r in rows])
    out: list[ProcedureRead] = []
    for row in rows:
        item = ProcedureRead.model_validate(row)
        item.provider_name = names.get(row.provider_id) if row.provider_id else None
        item.reports = reports.get(row.id, [])
        item.imaging_studies = studies.get(row.id, [])
        item.hearing_available = row.id in with_hearing or _names_the_ears(row)
        out.append(item)
    return out


def link_report(session: Session, procedure: Procedure, document_id: str, user_id: str | None = None) -> None:
    create_link(
        session,
        from_type=ENTITY,
        from_id=procedure.id,
        to_type="document",
        to_id=document_id,
        relation=REPORT_RELATION,
        person_id=procedure.person_id,
        created_by=user_id,
    )


def link_imaging(session: Session, procedure: Procedure, study_id: str, user_id: str | None = None) -> None:
    create_link(
        session,
        from_type=ENTITY,
        from_id=procedure.id,
        to_type=IMAGING_TYPE,
        to_id=study_id,
        relation=IMAGING_RELATION,
        person_id=procedure.person_id,
        created_by=user_id,
    )


def delete_links(session: Session, procedure_id: str) -> None:
    session.execute(delete(Link).where(Link.from_type == ENTITY, Link.from_id == procedure_id))


def _sort_key(row: Any) -> tuple[int, str]:
    for attr in ("study_date", "date", "performed_on", "created_at"):
        value = getattr(row, attr, None)
        if isinstance(value, datetime):
            return (1, value.date().isoformat())
        if isinstance(value, date):
            return (1, value.isoformat())
    return (0, "")


def imaging_options(session: Session, person_id: str) -> ImagingStudyOptions:
    """Imaging studies of a person, listed purely through the ``imaging_study`` entity type (if registered)."""
    entity_type = registry_of(session).entity_types.get(IMAGING_TYPE)
    if entity_type is None:
        return ImagingStudyOptions(available=False)
    model = entity_type.model
    if model is None:  # custom resolver only: linking works, listing does not
        return ImagingStudyOptions(available=True)
    stmt = select(model)
    if entity_type.person_attr:
        stmt = stmt.where(getattr(model, entity_type.person_attr) == person_id)
    rows = sorted(session.scalars(stmt.limit(500)), key=_sort_key, reverse=True)
    items = []
    for row in rows:
        row_id = str(row.id)
        label = entity_type.label(row) if entity_type.label else row_id
        url = entity_type.url.format(id=row_id, person_id=person_id) if entity_type.url else None
        items.append(ImagingStudyRef(id=row_id, label=label or row_id, url=url, available=True))
    return ImagingStudyOptions(available=True, items=items)
