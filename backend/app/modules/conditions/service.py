"""Read-model helpers shared by the API, providers and capture of the conditions module."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.providers.models import Provider
from app.modules.conditions.icd10gm import base_code, titles_for
from app.modules.conditions.models import Condition
from app.modules.conditions.schemas import ConditionRead
from app.plugins import registry_of
from app.schemas import EntityRef

ENTITY = "condition"
SOURCE_RELATION = "source"


def source_refs(session: Session, ids: Sequence[str]) -> dict[str, list[EntityRef]]:
    """Linked source documents per condition id (labels resolved through the entity registry)."""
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
        if entity is None:
            continue
        out.setdefault(link.from_id, []).append(EntityRef(type=link.to_type, id=link.to_id, label=entity.label))
    return out


def provider_names(session: Session, ids: Sequence[str | None]) -> dict[str, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return dict(session.execute(select(Provider.id, Provider.name).where(Provider.id.in_(wanted))).tuples())


def to_read(session: Session, rows: Sequence[Condition]) -> list[ConditionRead]:
    ids = [r.id for r in rows]
    sources = source_refs(session, ids)
    titles = titles_for(session, [r.icd10_code for r in rows])
    names = provider_names(session, [r.provider_id for r in rows])
    out: list[ConditionRead] = []
    for row in rows:
        item = ConditionRead.model_validate(row)
        base = base_code(row.icd10_code)
        item.icd10_title = titles.get(base) if base else None
        item.provider_name = names.get(row.provider_id) if row.provider_id else None
        item.sources = sources.get(row.id, [])
        out.append(item)
    return out


def link_source(session: Session, condition: Condition, document_id: str, user_id: str | None = None) -> None:
    create_link(
        session,
        from_type=ENTITY,
        from_id=condition.id,
        to_type="document",
        to_id=document_id,
        relation=SOURCE_RELATION,
        person_id=condition.person_id,
        created_by=user_id,
    )


def delete_links(session: Session, condition_id: str) -> None:
    session.execute(delete(Link).where(Link.from_type == ENTITY, Link.from_id == condition_id))
