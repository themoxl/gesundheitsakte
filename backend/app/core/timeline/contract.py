"""Timeline contract. Modules register ``TimelineProvider`` objects via ``Plugin(timeline_providers=[...])``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import Field
from sqlalchemy.orm import Session

from app.schemas import ApiModel, EntityRef


class TimelineEvent(ApiModel):
    """One entry on a person's timeline.

    ``id`` must be stable: ``"<module>:<entity type>:<entity id>"``. ``title``/``summary`` are already
    localised or neutral (dates/numbers formatted by the frontend from ``at``). No values in logs.
    """

    id: str
    person_id: str
    module: str
    kind: str  # e.g. "document", "lab_report", "vaccination", "episode"
    at: datetime
    precision: Literal["date", "datetime"] = "datetime"
    end: datetime | None = None
    title: str
    summary: str | None = None
    icon: str | None = None  # icon name known to the frontend (optional)
    color: str | None = None  # theme token without "--", e.g. "chart-2"
    ref: EntityRef | None = None  # entity the event is about (for notes/links/opening)
    url: str | None = None  # frontend route, e.g. "/documents/<id>"
    tags: list[str] = Field(default_factory=list)


@runtime_checkable
class TimelineProvider(Protocol):
    module: str

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None
    ) -> list[TimelineEvent]:
        """Return events of ``person_id`` with ``start <= at < end`` (bounds may be ``None``). Read-only.

        Optional (additive): a keyword ``lang: str = "de"`` - the core then passes the reader's UI language for
        titles/summaries; providers without it keep working (German texts)."""
        ...
