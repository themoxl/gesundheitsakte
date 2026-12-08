"""Read models, catalog access and the Impfbuch overview of the immunizations module."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.persons.models import Person
from app.core.providers.models import Provider
from app.db import session_settings
from app.modules.immunizations.catalog import ImmunizationCatalog, get_catalog
from app.modules.immunizations.models import Immunization
from app.modules.immunizations.rules import UNASSIGNED, Dose, TargetStatus, evaluate, summarize_rules
from app.modules.immunizations.schemas import (
    DoseRead,
    ImmunizationOverview,
    ImmunizationRead,
    ImmunizationRuleStatusRead,
    LocalizedName,
    TargetStatusRead,
)
from app.plugins import registry_of
from app.schemas import EntityRef

ENTITY = "immunization"
SOURCE_RELATION = "source"
UNASSIGNED_NAMES = LocalizedName(de="Ohne Zuordnung", en="Not assigned")


def catalog_for(session: Session) -> ImmunizationCatalog:
    return get_catalog(session_settings(session).catalog_dir)


def resolve_product_and_targets(
    catalog: ImmunizationCatalog, vaccine_name: str, product_id: str | None, targets: list[str] | None
) -> tuple[str | None, list[str]]:
    """Explicit choices win (``targets=[]`` means "none"); otherwise match the trade name against the catalog."""
    product = catalog.products.get(product_id) if product_id else catalog.match_product(vaccine_name)
    fallback = list(product.targets) if product else []
    resolved_targets = list(targets) if targets is not None else fallback  # [] = explicit "none"
    return (product.id if product else product_id), resolved_targets


def source_refs(session: Session, ids: Sequence[str]) -> dict[str, list[EntityRef]]:
    if not ids:
        return {}
    links = session.scalars(
        select(Link)
        .where(Link.from_type == ENTITY, Link.from_id.in_(ids), Link.relation == SOURCE_RELATION)
        .order_by(Link.created_at)
    )
    registry = registry_of(session)
    out: dict[str, list[EntityRef]] = {}
    for link in links:
        entity = registry.resolve_entity(session, link.to_type, link.to_id)
        if entity is not None:
            out.setdefault(link.from_id, []).append(EntityRef(type=link.to_type, id=link.to_id, label=entity.label))
    return out


def to_read(session: Session, rows: Sequence[Immunization], lang: str = "de") -> list[ImmunizationRead]:
    catalog = catalog_for(session)
    sources = source_refs(session, [r.id for r in rows])
    provider_ids = {r.provider_id for r in rows if r.provider_id}
    names = (
        {
            pid: name
            for pid, name in session.execute(select(Provider.id, Provider.name).where(Provider.id.in_(provider_ids)))
        }
        if provider_ids
        else {}
    )
    out: list[ImmunizationRead] = []
    for row in rows:
        item = ImmunizationRead.model_validate(row)
        product = catalog.products.get(row.product_id) if row.product_id else None
        item.product_name = product.names.get(lang) if product else None
        item.target_names = [catalog.target_name(t, lang) for t in row.targets or []]
        item.provider_name = names.get(row.provider_id) if row.provider_id else None
        item.sources = sources.get(row.id, [])
        out.append(item)
    return out


def link_source(session: Session, row: Immunization, document_id: str, user_id: str | None = None) -> None:
    create_link(
        session,
        from_type=ENTITY,
        from_id=row.id,
        to_type="document",
        to_id=document_id,
        relation=SOURCE_RELATION,
        person_id=row.person_id,
        created_by=user_id,
    )


def delete_links(session: Session, row_id: str) -> None:
    session.execute(delete(Link).where(Link.from_type == ENTITY, Link.from_id == row_id))


def doses_for(session: Session, person_id: str) -> list[Dose]:
    rows = session.scalars(select(Immunization).where(Immunization.person_id == person_id))
    return [
        Dose(
            id=r.id,
            administered_on=r.administered_on,
            vaccine_name=r.vaccine_name,
            targets=tuple(r.targets or ()),
            dose_number=r.dose_number,
        )
        for r in rows
    ]


def evaluate_person(session: Session, person_id: str, today: date) -> tuple[ImmunizationCatalog, list[TargetStatus]]:
    catalog = catalog_for(session)
    person = session.get(Person, person_id)
    birth = person.birth_date if person else None
    return catalog, evaluate(catalog, birth, doses_for(session, person_id), today)


def _names(catalog: ImmunizationCatalog, target_id: str) -> LocalizedName:
    if target_id == UNASSIGNED:
        return UNASSIGNED_NAMES
    target = catalog.targets.get(target_id)
    if target is None:
        return LocalizedName(de=target_id, en=target_id)
    return LocalizedName(de=target.names.de, en=target.names.en)


def build_overview(session: Session, person: Person, today: date) -> ImmunizationOverview:
    catalog, statuses = evaluate_person(session, person.id, today)
    targets = [
        TargetStatusRead(
            target_id=status.target_id,
            names=_names(catalog, status.target_id),
            doses=[
                DoseRead(
                    id=d.id, administered_on=d.administered_on, vaccine_name=d.vaccine_name, dose_number=d.dose_number
                )
                for d in status.doses
            ],
            last_dose_on=status.last_dose.administered_on if status.last_dose else None,
            rules=[
                ImmunizationRuleStatusRead(
                    rule_id=e.rule.id,
                    names=LocalizedName(de=e.rule.names.de, en=e.rule.names.en),
                    kind=e.rule.kind,
                    status=e.status,
                    due_on=e.due_on,
                    window_end=e.window_end,
                    last_dose_id=e.last_dose.id if e.last_dose else None,
                    doses_counted=e.doses_counted,
                    doses_required=e.rule.doses,
                    interval_years=e.rule.interval_years,
                    interval_months=e.rule.interval_months,
                    age_min=e.rule.age_min,
                    age_max=e.rule.age_max,
                    notes=LocalizedName(de=e.rule.notes.de, en=e.rule.notes.en) if e.rule.notes else None,
                    source=e.rule.source,
                    source_url=e.rule.source_url,
                    needs_review=e.rule.needs_review,
                )
                for e in status.evaluations
            ],
        )
        for status in statuses
    ]
    due_count = sum(1 for s in summarize_rules(statuses) if s.status in ("due", "open"))
    return ImmunizationOverview(
        person_id=person.id,
        today=today,
        catalog_loaded=catalog.loaded,
        birth_date_known=person.birth_date is not None,
        targets=targets,
        due_count=due_count,
    )
