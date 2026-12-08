"""Search contract. ``SearchProvider.search(session, query, person_id)`` returns hits; the aggregator
filters hits by the caller's person access (``hit.person_id``), so providers may return hits of any person
when ``person_id`` is ``None``. Hits never contain more than a short snippet."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from sqlalchemy.orm import Session

from app.schemas import ApiModel


class SearchHit(ApiModel):
    module: str
    type: str  # entity type (see EntityType)
    id: str
    person_id: str | None
    title: str
    snippet: str | None = None
    at: datetime | None = None
    url: str | None = None  # frontend route
    score: float = 0.0  # higher = better


@runtime_checkable
class SearchProvider(Protocol):
    module: str

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]: ...
