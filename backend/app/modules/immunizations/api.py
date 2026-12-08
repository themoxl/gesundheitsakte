"""Router mounted at ``/api/v1/immunizations``.

``GET /catalog`` (targets, products, rules), ``GET /overview?person_id=`` (Impfbuch grouped by disease with
rule status), ``GET/POST ""`` entries, ``GET/PATCH/DELETE /{immunization_id}``, ``POST/DELETE .../sources``.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.links.models import Link
from app.core.providers.models import Provider
from app.core.settings.service import get_setting
from app.db import SessionDep
from app.errors import bad_request, not_found
from app.i18n import normalize_lang
from app.modules.immunizations import service
from app.modules.immunizations.models import Immunization
from app.modules.immunizations.schemas import (
    CatalogProductRead,
    CatalogRead,
    CatalogRuleRead,
    CatalogTargetRead,
    ImmunizationCreate,
    ImmunizationOverview,
    ImmunizationRead,
    ImmunizationUpdate,
    LocalizedName,
    SourceLinkCreate,
)
from app.schemas import Page

router = APIRouter()


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


def _get(session: Session, user: User, immunization_id: str, *, write: bool = False) -> Immunization:
    row = session.get(Immunization, immunization_id)
    if row is None:
        raise not_found("immunization")
    require_person_access(session, user, row.person_id, write=write)
    return row


def _check_provider(session: Session, provider_id: str | None) -> None:
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _check_document(session: Session, person_id: str, document_id: str) -> None:
    document = session.get(Document, document_id)
    if document is None or document.person_id != person_id:
        raise bad_request("invalid_document", "Document not found for this person")


def _check_catalog_refs(session: Session, product_id: str | None, targets: list[str] | None) -> None:
    catalog = service.catalog_for(session)
    if not catalog.loaded:
        return  # without a catalog every free value is allowed
    if product_id and product_id not in catalog.products:
        raise bad_request("unknown_product", "Product not in the immunization catalog")
    unknown = [t for t in targets or [] if t not in catalog.targets]
    if unknown:
        raise bad_request("unknown_target", "Target not in the immunization catalog", targets=unknown)


def _names(de: str, en: str) -> LocalizedName:
    return LocalizedName(de=de, en=en)


@router.get("/catalog", response_model=CatalogRead)
def get_catalog(_user: CurrentUser, session: SessionDep) -> CatalogRead:
    catalog = service.catalog_for(session)
    return CatalogRead(
        loaded=catalog.loaded,
        sources=catalog.sources,
        due_soon_days=catalog.due_soon_days,
        targets=[
            CatalogTargetRead(id=t.id, names=_names(t.names.de, t.names.en), aliases=list(t.aliases))
            for t in catalog.targets.values()
        ],
        products=[
            CatalogProductRead(
                id=p.id, names=_names(p.names.de, p.names.en), aliases=list(p.aliases), targets=list(p.targets)
            )
            for p in catalog.products.values()
        ],
        rules=[
            CatalogRuleRead(
                id=r.id,
                names=_names(r.names.de, r.names.en),
                kind=r.kind,
                targets=list(r.targets),
                age_min=r.age_min,
                age_max=r.age_max,
                interval_years=r.interval_years,
                interval_months=r.interval_months,
                doses=r.doses,
                notes=_names(r.notes.de, r.notes.en) if r.notes else None,
                source=r.source,
                source_url=r.source_url,
                needs_review=r.needs_review,
                valid_from=r.valid_from,
                valid_until=r.valid_until,
            )
            for r in catalog.rules.values()
        ],
    )


@router.get("/overview", response_model=ImmunizationOverview)
def overview(
    person: ReadablePerson, session: SessionDep, today: date | None = Query(None, description="Override for tests")
) -> ImmunizationOverview:
    """Impfbuch grouped by target disease, with the status of every applicable catalog rule."""
    return service.build_overview(session, person, today or date.today())


@router.get("", response_model=Page[ImmunizationRead])
def list_immunizations(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    target: str | None = Query(None, description="Only entries covering this target disease"),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
) -> Page[ImmunizationRead]:
    query = select(Immunization).where(Immunization.person_id == person.id)
    if q and q.strip():
        pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(
            or_(Immunization.vaccine_name.ilike(pattern, escape="\\"), Immunization.batch.ilike(pattern, escape="\\"))
        )
    rows = list(
        session.scalars(
            query.order_by(Immunization.administered_on.desc(), Immunization.created_at.desc(), Immunization.id.desc())
        )
    )
    if target:
        rows = [r for r in rows if target in (r.targets or [])]
    total = len(rows)
    rows = rows[offset : offset + limit]
    return Page(items=service.to_read(session, rows, _lang(session, user)), total=total)


@router.post("", response_model=ImmunizationRead, status_code=status.HTTP_201_CREATED)
def create_immunization(body: ImmunizationCreate, user: CurrentUser, session: SessionDep) -> ImmunizationRead:
    require_person_access(session, user, body.person_id, write=True)
    _check_provider(session, body.provider_id)
    _check_catalog_refs(session, body.product_id, body.targets)
    if body.source_document_id:
        _check_document(session, body.person_id, body.source_document_id)
    catalog = service.catalog_for(session)
    product_id, targets = service.resolve_product_and_targets(catalog, body.vaccine_name, body.product_id, body.targets)
    data = body.model_dump(exclude={"source_document_id", "product_id", "targets"}, by_alias=False)
    row = Immunization(**data, product_id=product_id, targets=targets)
    session.add(row)
    session.flush()
    if body.source_document_id:
        service.link_source(session, row, body.source_document_id, user.id)
    session.commit()
    return service.to_read(session, [row], _lang(session, user))[0]


@router.get("/{immunization_id}", response_model=ImmunizationRead)
def get_immunization(immunization_id: str, user: CurrentUser, session: SessionDep) -> ImmunizationRead:
    return service.to_read(session, [_get(session, user, immunization_id)], _lang(session, user))[0]


@router.patch("/{immunization_id}", response_model=ImmunizationRead)
def update_immunization(
    immunization_id: str, body: ImmunizationUpdate, user: CurrentUser, session: SessionDep
) -> ImmunizationRead:
    row = _get(session, user, immunization_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if changes.get("administered_on", True) is None or changes.get("vaccine_name", "") is None:
        raise bad_request("required_field", "administered_on and vaccine_name cannot be empty")
    _check_provider(session, changes.get("provider_id"))
    _check_catalog_refs(session, changes.get("product_id"), changes.get("targets"))
    if "vaccine_name" in changes and "product_id" not in changes and "targets" not in changes:
        # renamed: re-match the product and take its targets (explicit choices are sent by the form)
        product_id, targets = service.resolve_product_and_targets(
            service.catalog_for(session), changes["vaccine_name"], None, None
        )
        changes.update(product_id=product_id, targets=targets or row.targets)
    if changes.get("targets") is None and "targets" in changes:
        changes["targets"] = []
    for key, value in changes.items():
        setattr(row, key, value)
    session.commit()
    return service.to_read(session, [row], _lang(session, user))[0]


@router.delete("/{immunization_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_immunization(immunization_id: str, user: CurrentUser, session: SessionDep) -> None:
    row = _get(session, user, immunization_id, write=True)
    service.delete_links(session, row.id)
    session.delete(row)
    session.commit()


@router.post("/{immunization_id}/sources", response_model=ImmunizationRead, status_code=status.HTTP_201_CREATED)
def add_source(
    immunization_id: str, body: SourceLinkCreate, user: CurrentUser, session: SessionDep
) -> ImmunizationRead:
    row = _get(session, user, immunization_id, write=True)
    _check_document(session, row.person_id, body.document_id)
    service.link_source(session, row, body.document_id, user.id)
    session.commit()
    return service.to_read(session, [row], _lang(session, user))[0]


@router.delete("/{immunization_id}/sources/{document_id}", response_model=ImmunizationRead)
def remove_source(immunization_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> ImmunizationRead:
    row = _get(session, user, immunization_id, write=True)
    link = session.scalar(
        select(Link).where(
            Link.from_type == service.ENTITY,
            Link.from_id == row.id,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == service.SOURCE_RELATION,
        )
    )
    if link is None:
        raise not_found("source link")
    session.delete(link)
    session.commit()
    return service.to_read(session, [row], _lang(session, user))[0]
