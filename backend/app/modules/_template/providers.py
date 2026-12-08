"""Contract implementations. Each class is small, read-only and registered in ``plugin.py``."""

from __future__ import annotations

from datetime import UTC, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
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
from app.entities import EntityType
from app.i18n import format_date, translator
from app.modules._template.models import TemplateEntry
from app.schemas import EntityRef

MODULE = "template"
t = translator(__package__)  # texts from i18n/de.json + i18n/en.json of this package

# Entity type: lets notes, links, Thea and search resolve ("template_entry", id) -> person, label, url
entry_entity = EntityType(name="template_entry", model=TemplateEntry, label=lambda e: e.title, url="/template/{id}")


def _at(day) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


class TemplateTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        rows = session.scalars(select(TemplateEntry).where(TemplateEntry.person_id == person_id))
        events = []
        for entry in rows:
            at = _at(entry.entry_date)
            if (start and at < start) or (end and at >= end):
                continue
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:template_entry:{entry.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="template_entry",
                    at=at,
                    precision="date",
                    title=entry.title,
                    ref=EntityRef(type="template_entry", id=entry.id, label=entry.title),
                    url=f"/template/{entry.id}",
                )
            )
        return events


class TemplateThea:
    """Rule statements: deterministic, read-only, no network/AI, thresholds only from data or catalog."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        rows = list(session.scalars(select(TemplateEntry).where(TemplateEntry.person_id == ctx.person.id)))
        if not rows:
            return []
        latest = max(rows, key=lambda e: e.entry_date)
        ref = TheaEntityRef(type="template_entry", id=latest.id, label=latest.title)
        source = TheaSource(id="Q1", kind="entry", ref=ref)
        return [
            TheaStatement(
                id=statement_id("fakt", MODULE, [latest.id], ctx.data_version),
                kind="fakt",
                text=t("thea.latest", ctx.lang, title=latest.title, date=format_date(latest.entry_date, ctx.lang)),
                sources=[source],
                target=source.ref,
            )
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        rows = session.scalars(select(TemplateEntry).where(TemplateEntry.person_id == ctx.person.id).limit(20))
        facts = []
        for index, entry in enumerate(rows, start=1):
            ref = TheaEntityRef(type="template_entry", id=entry.id, label=entry.title)
            facts.append(
                TheaFact(
                    id=f"Q{index}",
                    label=entry.title,
                    value="" if entry.value is None else str(entry.value),
                    at=_at(entry.entry_date),
                    source=TheaSource(id=f"Q{index}", kind="entry", ref=ref),
                )
            )
        return facts


# Export: generic table export is enough for most modules
template_export = ModelExportProvider(module=MODULE, models=[TemplateEntry])


class TemplateSummary:
    module = MODULE

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        rows = session.scalars(select(TemplateEntry).where(TemplateEntry.person_id == person_id).limit(10))
        items = [
            SummaryItem(
                label=e.title,
                value=e.entry_date.isoformat(),
                source_ref=EntityRef(type="template_entry", id=e.id, label=e.title),
            )
            for e in rows
        ]
        return [
            SummarySection(key="template", title_key="template.summary.title", title="Vorlage", order=900, items=items)
        ]


class TemplateSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        stmt = select(TemplateEntry).where(TemplateEntry.title.ilike(f"%{query}%"))
        if person_id:
            stmt = stmt.where(TemplateEntry.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type="template_entry",
                id=e.id,
                person_id=e.person_id,
                title=e.title,
                at=_at(e.entry_date),
                url=f"/template/{e.id}",
                score=0.5,
            )
            for e in session.scalars(stmt.limit(20))
        ]


class TemplateReminders:
    module = MODULE

    def generate(self, session: Session, person_id: str) -> list[ReminderSpec]:
        rows = session.scalars(
            select(TemplateEntry).where(TemplateEntry.person_id == person_id, TemplateEntry.due_date.is_not(None))
        )
        return [
            ReminderSpec(
                key=f"template:due:{e.id}",  # stable key -> idempotent sync
                title=e.title,
                due_at=_at(e.due_date),
                target=EntityRef(type="template_entry", id=e.id, label=e.title),
            )
            for e in rows
            if e.due_date is not None
        ]
