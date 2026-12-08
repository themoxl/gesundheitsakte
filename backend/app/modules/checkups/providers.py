"""Contract implementations of the checkups module (read-only, fast, registered in ``plugin.py``).

All due dates come from the sourced catalog (``catalog/checkups``); texts say "laut Katalog" and never give
advice beyond it (docs/thea.md §7, row "Vorsorge").
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.persons.models import Person
from app.core.reminders.contract import ReminderSpec
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType, ResolvedEntity
from app.i18n import DISPLAY_TZ, translator
from app.modules.checkups.catalog import CatalogRule
from app.modules.checkups.engine import RuleStatus
from app.modules.checkups.models import CheckupEntry
from app.modules.checkups.service import (
    entry_label,
    format_precise,
    person_bonus,
    person_entries,
    person_statuses,
    safe_catalog,
    status_text,
    today_local,
)
from app.schemas import EntityRef

MODULE = "checkups"
ENTITY = "checkup_entry"
RULE_REF = "checkup_rule"
MAX_TEXT = 200
MAX_STATEMENTS = 8
t = translator(__package__)


def entry_url(entry_id: str) -> str:
    return f"/checkups?entry={entry_id}"


checkup_entity = EntityType(
    name=ENTITY,
    model=CheckupEntry,
    label=lambda e: entry_label(e),
    url="/checkups?entry={id}",
)


def _resolve_rule(session: Session, rule_id: str) -> ResolvedEntity | None:
    """Catalog rules are Thea sources (``checkup_rule``); not person-owned, opened as ``/checkups?rule=<id>``."""
    catalog = safe_catalog(session)
    item = catalog.get(rule_id) if catalog is not None else None
    if item is None:
        return None
    return ResolvedEntity(
        type=RULE_REF, id=rule_id, person_id=None, label=item.rule.names.get("de"), url=f"/checkups?rule={rule_id}"
    )


rule_entity = EntityType(name=RULE_REF, person_attr=None, resolve=_resolve_rule)


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _fit(render: Callable[[str], str], name: str) -> str:
    """Render a statement text; shorten the rule name when the text would exceed 200 characters."""
    text = render(name)
    if len(text) <= MAX_TEXT:
        return text
    keep = max(8, len(name) - (len(text) - MAX_TEXT) - 1)
    text = render(name[:keep].rstrip() + "…")
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def rule_source(item: CatalogRule, source_id: str, lang: str) -> TheaSource:
    return TheaSource(
        id=source_id,
        kind="catalog_rule",
        ref=TheaEntityRef(type=RULE_REF, id=item.id, label=f"{item.name(lang)} ({item.authority})"),
        locator=item.source,
    )


def entry_source(entry_id: str, label: str, source_id: str) -> TheaSource:
    return TheaSource(id=source_id, kind="entry", ref=TheaEntityRef(type=ENTITY, id=entry_id, label=label))


class CheckupTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        catalog = safe_catalog(session)
        events: list[TimelineEvent] = []
        for entry in person_entries(session, person_id):
            at = _at(entry.done_on)
            if (start and at < start) or (end and at >= end):
                continue
            label = entry_label(entry, catalog)
            parts = []
            if entry.precision != "day":
                parts.append(format_precise(entry.done_on, entry.precision))
            if entry.provider_name:
                parts.append(entry.provider_name)
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:{ENTITY}:{entry.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="checkup",
                    at=at,
                    precision="date",
                    title=label,
                    summary=" · ".join(parts) or None,
                    icon="stethoscope",
                    ref=EntityRef(type=ENTITY, id=entry.id, label=label),
                    url=entry_url(entry.id),
                    tags=[entry.rule_id] if entry.rule_id else [],
                )
            )
        return events


def _status_statement(item: CatalogRule, status: RuleStatus, ctx: ResolvedTheaContext) -> TheaStatement | None:
    lang = ctx.lang
    if status.next_due is None:
        return None
    sources = [rule_source(item, "Q1", lang)]
    last = status.last
    due = format_precise(status.next_due, status.next_due_precision, lang)
    params = {"due": due, "authority": item.authority}
    if status.state == "due" and status.reason in ("window_open", "tolerance_open") and status.due_until:
        key = "thea.child_due"
        params["until"] = format_precise(status.due_until, "day", lang)
    elif status.state == "due_soon" and item.rule.window is not None:
        key = "thea.child_soon"
    elif last is not None:
        key = "thea.due_last" if status.state == "due" else "thea.soon_last"
        params["last"] = format_precise(last.done_on, last.precision, lang)
        sources.append(entry_source(last.id, f"{item.name(lang)} {params['last']}", "Q2"))
    else:
        key = "thea.due_never" if status.state == "due" else "thea.soon_never"
    text = _fit(lambda name: t(key, lang, name=name, **params), item.name(lang))
    ids = [item.id, status.next_due.isoformat(), last.id if last else ""]
    return TheaStatement(
        id=statement_id("erinnerung", MODULE, ids, ctx.data_version),
        kind="erinnerung",
        tone="beachten" if status.state == "due" else "neutral",
        text=text,
        sources=sources,
        target=TheaEntityRef(type=ENTITY, id=last.id, label=item.name(lang)) if last else None,
        module=MODULE,
    )


class CheckupThea:
    """Rule statements: due dates "laut Katalog" with catalog rule + entry as sources, Bonusheft streak."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        person = ctx.person
        if person is None:
            return []
        catalog = safe_catalog(session)
        if catalog is None or not catalog.rules:
            return []
        lang = ctx.lang
        today = today_local(ctx.now)
        entries = person_entries(session, person.id)
        out: list[TheaStatement] = []

        selected = ctx.selection if ctx.selection is not None and ctx.selection.type == ENTITY else None
        if selected is not None:
            entry = next((e for e in entries if e.id == selected.id), None)
            if entry is not None:
                label = entry_label(entry, catalog, lang)
                when = format_precise(entry.done_on, entry.precision, lang)
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [entry.id], ctx.data_version),
                        kind="fakt",
                        text=_fit(lambda name: t("thea.entry", lang, name=name, date=when), label),
                        sources=[entry_source(entry.id, f"{label} {when}", "Q1")],
                        target=TheaEntityRef(type=ENTITY, id=entry.id, label=label),
                        module=MODULE,
                    )
                )

        if person.birth_date is None:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["birth_date_missing"], ctx.data_version),
                    kind="hinweis",
                    text=t("thea.birth_date_missing", lang),
                    module=MODULE,
                )
            )

        for item, status in person_statuses(session, person, catalog, today, entries):
            if status.state not in ("due", "due_soon"):
                continue
            statement = _status_statement(item, status, ctx)
            if statement is not None:
                out.append(statement)
            if len(out) >= MAX_STATEMENTS:
                break

        bonus = person_bonus(session, person, catalog, today, entries)
        if bonus is not None and bonus.years and catalog.bonus is not None:
            source = TheaSource(
                id="Q1",
                kind="derived",
                ref=TheaEntityRef(type=RULE_REF, id=catalog.bonus.rules[0], label=t("thea.bonus_label", lang)),
                locator=catalog.bonus.sources[0].label,
            )
            if bonus.tolerated_gap_year is not None:
                text = t("thea.bonus_tolerated", lang, years=bonus.streak_years, gap=bonus.tolerated_gap_year)
            else:
                text = t("thea.bonus", lang, years=bonus.streak_years)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, ["bonus", str(bonus.streak_years)], ctx.data_version),
                    kind="fakt",
                    text=text[:MAX_TEXT],
                    sources=[source],
                    module=MODULE,
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        person = ctx.person
        if person is None:
            return []
        catalog = safe_catalog(session)
        if catalog is None:
            return []
        lang = ctx.lang
        today = today_local(ctx.now)
        entries = person_entries(session, person.id)
        facts: list[TheaFact] = []
        for item, status in person_statuses(session, person, catalog, today, entries):
            if not status.applicable:
                continue
            source_id = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=source_id,
                    label=item.name(lang),
                    value=status_text(status, lang),
                    at=_at(status.last.done_on) if status.last else None,
                    source=rule_source(item, source_id, lang),
                )
            )
            if len(facts) >= 40:
                break
        bonus = person_bonus(session, person, catalog, today, entries)
        if bonus is not None and bonus.years and catalog.bonus is not None:
            source_id = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=source_id,
                    label=t("thea.bonus_label", lang),
                    value=str(bonus.streak_years),
                    unit=t("thea.bonus_unit", lang),
                    source=TheaSource(
                        id=source_id,
                        kind="derived",
                        ref=TheaEntityRef(type=RULE_REF, id=catalog.bonus.rules[0], label=t("thea.bonus_label", lang)),
                        locator=catalog.bonus.sources[0].label,
                    ),
                )
            )
        return facts


checkup_export = ModelExportProvider(module=MODULE, models=[CheckupEntry])


class CheckupReminders:
    """Rules due now or within the soon window (incl. children's windows starting soon).

    Key ``checkups:<rule_id>:<due date ISO>`` stays the same for the same obligation; once an entry is
    recorded the due date moves and the old open reminder is dismissed by the core sync.
    """

    module = MODULE

    def generate(self, session: Session, person_id: str) -> list[ReminderSpec]:
        person = session.get(Person, person_id)
        catalog = safe_catalog(session)
        if person is None or catalog is None or not catalog.rules:
            return []
        today = today_local()
        specs: list[ReminderSpec] = []
        for item, status in person_statuses(session, person, catalog, today):
            if status.state not in ("due", "due_soon") or status.next_due is None:
                continue
            details = [status_text(status, "de"), t("reminder.source", "de", authority=item.authority)]
            if item.rule.needs_review:
                details.append(t("reminder.needs_review", "de"))
            last = status.last
            specs.append(
                ReminderSpec(
                    key=f"{MODULE}:{item.id}:{status.next_due.isoformat()}",
                    title=item.name("de"),
                    due_at=datetime.combine(status.next_due, time(9, 0), tzinfo=DISPLAY_TZ),
                    details=" · ".join(details),
                    target=EntityRef(type=ENTITY, id=last.id, label=item.name("de")) if last else None,
                )
            )
        return specs


class CheckupSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        needle = query.strip()
        if not needle:
            return []
        catalog = safe_catalog(session)
        folded = needle.casefold()
        rule_ids = [
            rule_id
            for rule_id, item in (catalog.rules.items() if catalog else [])
            if folded in item.rule.names.de.casefold() or folded in item.rule.names.en.casefold()
        ]
        conditions = [CheckupEntry.title.ilike(f"%{needle}%"), CheckupEntry.provider_name.ilike(f"%{needle}%")]
        if rule_ids:
            conditions.append(CheckupEntry.rule_id.in_(rule_ids))
        stmt = select(CheckupEntry).where(or_(*conditions))
        if person_id:
            stmt = stmt.where(CheckupEntry.person_id == person_id)
        hits: list[SearchHit] = []
        for entry in session.scalars(stmt.order_by(CheckupEntry.done_on.desc()).limit(20)):
            label = entry_label(entry, catalog)
            hits.append(
                SearchHit(
                    module=MODULE,
                    type=ENTITY,
                    id=entry.id,
                    person_id=entry.person_id,
                    title=label,
                    snippet=entry.provider_name or format_precise(entry.done_on, entry.precision),
                    at=_at(entry.done_on),
                    url=entry_url(entry.id),
                    score=0.6 if folded in label.casefold() else 0.5,
                )
            )
        return hits


class CheckupSummary:
    """Arztbesuch: section "Vorsorge" with the state per applicable rule (due, soon, done) and Bonusheft."""

    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        person = session.get(Person, person_id)
        catalog = safe_catalog(session)
        if person is None or catalog is None or not catalog.rules:
            return []
        today = today_local()
        entries = person_entries(session, person.id)
        items: list[SummaryItem] = []
        if person.birth_date is None:
            items.append(
                SummaryItem(
                    label=t("summary.birth_date_missing", lang),
                    label_key="checkups:summary.birthDateMissing",
                    value=t("summary.birth_date_missing_value", lang),
                )
            )
        for item, status in person_statuses(session, person, catalog, today, entries):
            if status.state not in ("due", "due_soon", "ok", "done_once"):
                continue
            if status.state == "done_once" and item.rule.window is not None:
                continue  # completed children's windows are in the yellow booklet; keep the summary short
            last = status.last
            detail = []
            if last is not None:
                detail.append(t("summary.last", lang, date=format_precise(last.done_on, last.precision)))
            detail.append(item.authority)
            if item.rule.needs_review:
                detail.append(t("summary.needs_review", lang))
            items.append(
                SummaryItem(
                    label=item.name("de"),
                    value=status_text(status, lang),
                    detail=" · ".join(detail),
                    tone="beachten" if status.state == "due" else "neutral",
                    source_ref=EntityRef(type=ENTITY, id=last.id, label=item.name("de")) if last else None,
                )
            )
        bonus = person_bonus(session, person, catalog, today, entries)
        if bonus is not None and bonus.years:
            items.append(
                SummaryItem(
                    label=t("thea.bonus_label", lang),
                    label_key="checkups:bonus.title",
                    value=t("summary.bonus_value", lang, years=bonus.streak_years),
                    detail=t("summary.bonus_detail", lang, percent=bonus.percent),
                )
            )
        return [
            SummarySection(
                key=MODULE,
                title_key="checkups:summary.title",
                title=t("summary.title", lang),
                module=MODULE,
                order=60,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]
