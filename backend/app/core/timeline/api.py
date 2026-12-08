from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable
from datetime import datetime

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, accessible_person_ids, require_person_access
from app.core.persons.models import Person
from app.core.settings.service import get_setting
from app.core.timeline.contract import TimelineEvent
from app.db import SessionDep
from app.deps import RegistryDep
from app.i18n import DISPLAY_TZ, normalize_lang
from app.plugins import Registry, accepts_keyword
from app.schemas import ApiModel, Page

router = APIRouter()
log = logging.getLogger(__name__)


class TimelineYear(ApiModel):
    year: int
    count: int


class TimelineModuleCount(ApiModel):
    module: str
    count: int


class TimelineOverview(ApiModel):
    """Counts without loading every event into the browser: years (for range loading) and modules (filter)."""

    total: int
    years: list[TimelineYear]
    modules: list[TimelineModuleCount]
    first: datetime | None
    last: datetime | None


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


def _wanted(modules: str | None) -> set[str] | None:
    return {m.strip() for m in modules.split(",") if m.strip()} if modules else None


def collect_events(
    session: Session,
    registry: Registry,
    person_ids: Iterable[str],
    start: datetime | None,
    end: datetime | None,
    modules: set[str] | None = None,
    lang: str = "de",
) -> list[TimelineEvent]:
    """All providers' events for the persons, newest first. A failing provider is logged and skipped.
    Providers that accept a ``lang`` keyword get the reader's language."""
    events: list[TimelineEvent] = []
    for person_id in person_ids:
        for provider in registry.timeline_providers:
            if modules is not None and provider.module not in modules:
                continue
            try:
                if accepts_keyword(provider.events, "lang"):
                    events.extend(provider.events(session, person_id, start, end, lang=lang))  # type: ignore[call-arg]
                else:
                    events.extend(provider.events(session, person_id, start, end))
            except Exception:
                log.exception("Timeline provider %s failed", provider.module)
    events.sort(key=lambda e: e.at, reverse=True)
    return events


def _overview(events: list[TimelineEvent]) -> TimelineOverview:
    years = Counter(e.at.astimezone(DISPLAY_TZ).year for e in events)
    modules = Counter(e.module for e in events)
    return TimelineOverview(
        total=len(events),
        years=[TimelineYear(year=y, count=n) for y, n in sorted(years.items(), reverse=True)],
        modules=[TimelineModuleCount(module=m, count=n) for m, n in sorted(modules.items())],
        first=events[-1].at if events else None,
        last=events[0].at if events else None,
    )


def _family_ids(session: Session, user, person_ids: str | None) -> list[str]:
    if person_ids:
        ids = [p.strip() for p in person_ids.split(",") if p.strip()]
        for person_id in ids:
            require_person_access(session, user, person_id)
        return ids
    readable = accessible_person_ids(session, user)
    query = select(Person.id).order_by(Person.sort_order, Person.display_name)
    if readable is not None:
        query = query.where(Person.id.in_(readable))
    return list(session.scalars(query))


@router.get("", response_model=Page[TimelineEvent])
def get_timeline(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    start: datetime | None = None,
    end: datetime | None = None,
    modules: str | None = Query(None, description="Comma-separated module names to include"),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[TimelineEvent]:
    """All modules' events for one person, newest first (``start <= at < end``)."""
    events = collect_events(session, registry, [person.id], start, end, _wanted(modules), _lang(session, user))
    return Page(items=events[offset : offset + limit], total=len(events))


@router.get("/overview", response_model=TimelineOverview)
def timeline_overview(
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    person_id: str | None = None,
    person_ids: str | None = Query(None, description="Family view: comma-separated ids (default: all readable)"),
    modules: str | None = None,
) -> TimelineOverview:
    """Years and modules with counts for one person (``person_id``) or the family."""
    if person_id:
        require_person_access(session, user, person_id)
        ids = [person_id]
    else:
        ids = _family_ids(session, user, person_ids)
    return _overview(collect_events(session, registry, ids, None, None, _wanted(modules), _lang(session, user)))


@router.get("/family", response_model=Page[TimelineEvent])
def family_timeline(
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    person_ids: str | None = Query(None, description="Comma-separated person ids (default: all readable)"),
    start: datetime | None = None,
    end: datetime | None = None,
    modules: str | None = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[TimelineEvent]:
    """Events of several persons in one list (family view, colored per person in the UI)."""
    ids = _family_ids(session, user, person_ids)
    events = collect_events(session, registry, ids, start, end, _wanted(modules), _lang(session, user))
    return Page(items=events[offset : offset + limit], total=len(events))
