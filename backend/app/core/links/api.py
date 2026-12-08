from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, status
from pydantic import Field, field_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, require_person_access
from app.core.auth.models import User
from app.core.links.models import Link
from app.core.notes.api import resolve_target
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import bad_request, not_found
from app.schemas import ApiModel, Page

router = APIRouter()
RELATION_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class LinkCreate(ApiModel):
    from_type: str
    from_id: str
    to_type: str
    to_id: str
    relation: str = Field(default="related")

    @field_validator("relation")
    @classmethod
    def _relation(cls, value: str) -> str:
        if not RELATION_RE.match(value):
            raise ValueError("relation must be snake_case")
        return value


class LinkedItem(ApiModel):
    """A link seen from one entity: the *other* side resolved (label/url), for ``<LinkedItems>``."""

    link_id: str
    relation: str
    direction: str  # "out" = this entity -> other, "in" = other -> this entity
    type: str
    id: str
    label: str
    url: str | None
    person_id: str | None
    exists: bool
    created_at: datetime


class LinkRead(ApiModel):
    id: str
    person_id: str | None
    from_type: str
    from_id: str
    to_type: str
    to_id: str
    relation: str
    created_at: datetime


def create_link(
    session: Session,
    *,
    from_type: str,
    from_id: str,
    to_type: str,
    to_id: str,
    relation: str = "related",
    person_id: str | None = None,
    created_by: str | None = None,
) -> Link:
    """Service helper for modules (idempotent): returns the existing link if present. Caller commits."""
    existing = session.scalar(
        select(Link).where(
            Link.from_type == from_type,
            Link.from_id == from_id,
            Link.to_type == to_type,
            Link.to_id == to_id,
            Link.relation == relation,
        )
    )
    if existing is not None:
        return existing
    link = Link(
        from_type=from_type,
        from_id=from_id,
        to_type=to_type,
        to_id=to_id,
        relation=relation,
        person_id=person_id,
        created_by=created_by,
    )
    session.add(link)
    session.flush()
    return link


def _check(session: Session, user: User, link: Link, *, write: bool) -> None:
    if link.person_id is not None:
        require_person_access(session, user, link.person_id, write=write)


@router.get("", response_model=Page[LinkRead])
def list_links(type: str, id: str, user: CurrentUser, session: SessionDep, relation: str | None = None):
    """Links touching the entity ``(type, id)`` in either direction."""
    query = select(Link).where(
        or_(and_(Link.from_type == type, Link.from_id == id), and_(Link.to_type == type, Link.to_id == id))
    )
    if relation:
        query = query.where(Link.relation == relation)
    rows = list(session.scalars(query.order_by(Link.created_at)))
    for link in rows:
        _check(session, user, link, write=False)
    return Page(items=[LinkRead.model_validate(r) for r in rows], total=len(rows))


@router.get("/items", response_model=Page[LinkedItem])
def linked_items(
    type: str, id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep, relation: str | None = None
) -> Page[LinkedItem]:
    """Everything linked to ``(type, id)`` with the other side resolved. Checks access to the entity itself."""
    if type in registry.entity_types:
        resolve_target(session, registry, user, type, id, write=False)
    query = select(Link).where(
        or_(and_(Link.from_type == type, Link.from_id == id), and_(Link.to_type == type, Link.to_id == id))
    )
    if relation:
        query = query.where(Link.relation == relation)
    items: list[LinkedItem] = []
    for link in session.scalars(query.order_by(Link.created_at)):
        _check(session, user, link, write=False)
        outgoing = link.from_type == type and link.from_id == id
        other_type, other_id = (link.to_type, link.to_id) if outgoing else (link.from_type, link.from_id)
        entity = registry.resolve_entity(session, other_type, other_id)
        items.append(
            LinkedItem(
                link_id=link.id,
                relation=link.relation,
                direction="out" if outgoing else "in",
                type=other_type,
                id=other_id,
                label=(entity.label if entity else "") or other_type,
                url=entity.url if entity else None,
                person_id=entity.person_id if entity else link.person_id,
                exists=entity is not None,
                created_at=link.created_at,
            )
        )
    return Page(items=items, total=len(items))


class LinkableType(ApiModel):
    name: str
    person_scoped: bool


@router.get("/types", response_model=list[LinkableType])
def linkable_types(_user: CurrentUser, registry: RegistryDep) -> list[LinkableType]:
    """Registered entity types (what notes and links can point at)."""
    return [
        LinkableType(name=e.name, person_scoped=e.person_attr is not None or e.resolve is not None)
        for e in sorted(registry.entity_types.values(), key=lambda e: e.name)
    ]


@router.post("", response_model=LinkRead, status_code=status.HTTP_201_CREATED)
def post_link(body: LinkCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> LinkRead:
    if body.from_type == body.to_type and body.from_id == body.to_id:
        raise bad_request("self_link", "An entry cannot be linked to itself")
    from_person = resolve_target(session, registry, user, body.from_type, body.from_id, write=True)
    to_person = resolve_target(session, registry, user, body.to_type, body.to_id, write=False)
    if from_person and to_person and from_person != to_person:
        raise bad_request("cross_person_link", "Links between different persons are not allowed")
    link = create_link(
        session,
        from_type=body.from_type,
        from_id=body.from_id,
        to_type=body.to_type,
        to_id=body.to_id,
        relation=body.relation,
        person_id=from_person or to_person,
        created_by=user.id,
    )
    session.commit()
    return LinkRead.model_validate(link)


@router.delete("/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_link(link_id: str, user: CurrentUser, session: SessionDep) -> None:
    link = session.get(Link, link_id)
    if link is None:
        raise not_found("link")
    _check(session, user, link, write=True)
    session.delete(link)
    session.commit()
