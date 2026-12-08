"""Thea server logic: context resolution (isolation!) and rule statements aggregation (thea.md §4, §9)."""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import accessible_person_ids, require_person_access
from app.core.auth.models import User
from app.core.persons.models import Person, household_version
from app.core.settings.service import get_setting
from app.core.thea.contextual import journal_context
from app.core.thea.contract import (
    SOURCES_REQUIRED,
    ResolvedTheaContext,
    TheaContext,
    TheaEntityRef,
    TheaStatement,
)
from app.db import utcnow
from app.entities import ResolvedEntity
from app.i18n import normalize_lang
from app.plugins import Registry

log = logging.getLogger(__name__)


def _resolve_ref(
    session: Session, registry: Registry, entity_type: str, entity_id: str, person: Person | None
) -> ResolvedEntity | None:
    entity = registry.resolve_entity(session, entity_type, entity_id)
    if entity is None:
        return None
    if entity.person_id is not None and (person is None or entity.person_id != person.id):
        return None  # never mix persons; family screens never see person-owned entities
    return entity


def resolve_context(session: Session, user: User, ctx: TheaContext, registry: Registry) -> ResolvedTheaContext:
    """Validate the browser context against the database. Raises 403/404 for foreign/unknown persons;
    silently drops entities that do not exist or belong to another person."""
    readable = accessible_person_ids(session, user)
    person: Person | None = None
    if ctx.person_id:
        person = require_person_access(session, user, ctx.person_id)
        person_ids = [person.id]
    elif readable is None:
        person_ids = list(session.scalars(select(Person.id)))
    else:
        person_ids = sorted(readable)
    entities = [
        e for ref in ctx.entities if (e := _resolve_ref(session, registry, ref.type, ref.id, person)) is not None
    ]
    selection = _resolve_ref(session, registry, ctx.selection.type, ctx.selection.id, person) if ctx.selection else None
    if person is not None:
        data_version = person.data_version
    else:
        data_version = (
            session.scalar(select(func.coalesce(func.sum(Person.data_version), 0)).where(Person.id.in_(person_ids)))
            or 0
        )
    # household rows (person_id NULL, e.g. shared medicine-cabinet packages) show up in person and family views
    data_version += household_version(session)
    return ResolvedTheaContext(
        ctx=ctx,
        user=user,
        person=person,
        person_ids=person_ids,
        entities=entities,
        selection=selection,
        lang=normalize_lang(get_setting(session, "language", user.id)),
        data_version=int(data_version),
        now=utcnow(),
    )


def collect_statements(session: Session, registry: Registry, resolved: ResolvedTheaContext) -> list[TheaStatement]:
    """Run every TheaProvider of ``ctx.module``; a failing provider is logged and skipped."""
    out: list[TheaStatement] = []
    disabled = get_setting(session, "thea.modules", resolved.user.id) or {}
    if disabled.get(resolved.module) is False:
        return out
    for provider in registry.thea_providers_for(resolved.module):
        try:
            statements = provider.statements(resolved, session)
        except Exception:
            log.exception("Thea provider %s failed", provider.module)
            continue
        for statement in statements:
            if statement.kind in SOURCES_REQUIRED and not statement.sources:
                log.warning(
                    "Thea provider %s returned a %s statement without sources (dropped)",
                    provider.module,
                    statement.kind,
                )
                continue
            if not statement.module:
                statement.module = provider.module
            out.append(statement)
    cross = journal_context(session, resolved)
    if cross is not None:
        for provider in registry.thea_providers_for("journal"):
            try:
                statements = provider.statements(cross, session)
            except Exception:
                log.exception("Thea provider %s failed", provider.module)
                continue
            for statement in statements:
                if statement.sources:
                    statement.module = "journal"
                    out.append(statement)
                    break  # one contextual rule fact is enough; never crowd the current module
            if statements:
                break
    _fill_urls(session, registry, resolved, out)
    return out


def _fill_urls(
    session: Session, registry: Registry, resolved: ResolvedTheaContext, statements: list[TheaStatement]
) -> None:
    """Give every source/target reference its frontend route from the entity registry (never across persons)."""
    cache: dict[tuple[str, str], str | None] = {}
    person_id = resolved.person.id if resolved.person is not None else None

    def url_for(ref: TheaEntityRef) -> str | None:
        key = (ref.type, ref.id)
        if key not in cache:
            try:
                entity = registry.resolve_entity(session, ref.type, ref.id)
            except Exception:  # an unknown or broken entity type never breaks the statements
                entity = None
            ok = entity is not None and (entity.person_id is None or entity.person_id == person_id)
            cache[key] = entity.url if ok and entity is not None else None
        return cache[key]

    for statement in statements:
        refs = [source.ref for source in statement.sources]
        if statement.target is not None:
            refs.append(statement.target)
        for ref in refs:
            if ref.url is None:
                ref.url = url_for(ref)
