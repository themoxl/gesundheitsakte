"""Entity types: lets generic core features (notes, links, Thea, search) resolve ``(type, id)`` pairs.

Every module registers the entity types it owns via ``Plugin(entity_types=[EntityType(...)])``. The
registry then answers "does this entity exist, which person owns it, how is it labelled, where does the
frontend show it" without the core importing any module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ResolvedEntity:
    type: str
    id: str
    person_id: str | None
    label: str = ""
    url: str | None = None  # frontend route, e.g. "/documents/<id>"


@dataclass(frozen=True)
class EntityType:
    """Declares one entity type.

    ``model``        SQLAlchemy model with an ``id`` primary key (generic resolution), or
    ``resolve``      custom function ``(session, id) -> ResolvedEntity | None``.
    ``person_attr``  attribute holding the owning person (``None`` = not person-scoped, e.g. provider).
    ``label``        function ``(obj) -> str`` for a short human label (no health values!).
    ``url``          frontend route template with ``{id}`` (and optionally ``{person_id}``).
    """

    name: str
    model: type[Any] | None = None
    person_attr: str | None = "person_id"
    label: Callable[[Any], str] | None = None
    url: str | None = None
    resolve: Callable[[Session, str], ResolvedEntity | None] | None = None

    def resolve_entity(self, session: Session, entity_id: str) -> ResolvedEntity | None:
        if self.resolve is not None:
            return self.resolve(session, entity_id)
        if self.model is None:
            return None
        obj = session.get(self.model, entity_id)
        if obj is None:
            return None
        person_id = getattr(obj, self.person_attr) if self.person_attr else None
        label = self.label(obj) if self.label else ""
        url = self.url.format(id=entity_id, person_id=person_id or "") if self.url else None
        return ResolvedEntity(type=self.name, id=entity_id, person_id=person_id, label=label, url=url)
