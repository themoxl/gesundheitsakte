"""Contract implementations of the allergies module (all read-only, deterministic, no AI)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaAction,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType
from app.i18n import translator
from app.modules.allergies.dates import format_partial, partial_start
from app.modules.allergies.models import Allergy
from app.modules.allergies.service import source_refs
from app.schemas import EntityRef

MODULE = "allergies"
t = translator(__package__)

allergy_entity = EntityType(name="allergy", model=Allergy, label=lambda a: a.substance, url="/allergies/{id}")


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def verification_label(value: str, lang: str = "de") -> str:
    return t(f"verification.{value}", lang)


def category_label(value: str, lang: str = "de") -> str:
    return t(f"category.{value}", lang)


def _event_day(row: Allergy) -> date:
    return row.recorded_on or partial_start(row.since) or row.created_at.date()


def _ref(row: Allergy) -> TheaEntityRef:
    return TheaEntityRef(type="allergy", id=row.id, label=_short(row.substance))


def _entry_source(row: Allergy, qid: str = "Q1") -> TheaSource:
    return TheaSource(id=qid, kind="entry", ref=_ref(row))


class AllergyTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        events: list[TimelineEvent] = []
        for row in session.scalars(select(Allergy).where(Allergy.person_id == person_id)):
            at = _at(_event_day(row))
            if (start and at < start) or (end and at >= end):
                continue
            summary = " · ".join(p for p in (row.reaction, verification_label(row.verification)) if p)
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:allergy:{row.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="allergy",
                    at=at,
                    precision="date",
                    title=row.substance,
                    summary=summary or None,
                    icon="clipboard",
                    color="chart-5",
                    ref=EntityRef(type="allergy", id=row.id, label=row.substance),
                    url=f"/allergies/{row.id}",
                    tags=[row.category, row.status],
                )
            )
        return events


class AllergyThea:
    """Facts with sources only: no cross-reactions, no tolerability statements (thea.md §7)."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        rows = list(
            session.scalars(select(Allergy).where(Allergy.person_id == ctx.person.id).order_by(Allergy.substance))
        )
        if not rows:
            return []
        out: list[TheaStatement] = []
        selected_ids = {ctx.selection.id} if ctx.selection is not None and ctx.selection.type == "allergy" else set()
        active = [r for r in rows if r.status == "active"]
        if not selected_ids and active:
            listed = active[:6]
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [r.id for r in listed], ctx.data_version),
                    kind="fakt",
                    text=t("thea.counts", lang, count=len(active)),
                    sources=[_entry_source(r, f"Q{i}") for i, r in enumerate(listed, start=1)],
                )
            )
        focus = [r for r in rows if r.id in selected_ids] if selected_ids else active
        for row in [r for r in focus if r.verification == "self_observed"][:3]:
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, "self_observed"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.self_observed", lang, substance=_short(row.substance)),
                    sources=[_entry_source(row)],
                    target=_ref(row),
                )
            )
        if selected_ids:
            out.extend(self._detail(ctx, session, [r for r in rows if r.id in selected_ids]))
        return out

    def _detail(self, ctx: ResolvedTheaContext, session: Session, rows: list[Allergy]) -> list[TheaStatement]:
        lang = ctx.lang
        out: list[TheaStatement] = []
        sources = source_refs(session, [r.id for r in rows])
        for row in rows:
            docs = sources.get(row.id, [])
            if docs:
                doc = docs[0]
                src = TheaSource(
                    id="Q1", kind="document_page", ref=TheaEntityRef(type=doc.type, id=doc.id, label=doc.label)
                )
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [row.id, doc.id], ctx.data_version),
                        kind="fakt",
                        text=t("thea.source", lang, label=_short(doc.label or t("thea.document", lang), 80)),
                        sources=[src],
                        target=src.ref,
                        actions=[TheaAction(kind="oeffnen", target=src.ref)],
                    )
                )
            else:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, [row.id, "no-source"], ctx.data_version),
                        kind="hinweis",
                        text=t("thea.no_source", lang, substance=_short(row.substance)),
                        target=_ref(row),
                    )
                )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        rows = session.scalars(
            select(Allergy).where(Allergy.person_id == ctx.person.id).order_by(Allergy.created_at).limit(40)
        )
        facts: list[TheaFact] = []
        for index, row in enumerate(rows, start=1):
            qid = f"Q{index}"
            parts = [category_label(row.category, ctx.lang), verification_label(row.verification, ctx.lang)]
            if row.status != "active":
                parts.append(t(f"status.{row.status}", ctx.lang))
            if row.reaction:
                parts.append(t("thea.reaction", ctx.lang, reaction=row.reaction))
            if row.severity:
                parts.append(t("thea.severity", ctx.lang, severity=row.severity))
            if row.since:
                parts.append(t("thea.since", ctx.lang, date=format_partial(row.since, ctx.lang)))
            facts.append(
                TheaFact(
                    id=qid,
                    label=row.substance,
                    value=", ".join(parts),
                    at=_at(row.recorded_on) if row.recorded_on else None,
                    source=_entry_source(row, qid),
                )
            )
        return facts


allergy_export = ModelExportProvider(module=MODULE, models=[Allergy])


class AllergySummary:
    """Active allergies for both purposes (emergency view and doctor visit)."""

    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        rows = list(
            session.scalars(
                select(Allergy)
                .where(Allergy.person_id == person_id, Allergy.status == "active")
                .order_by(Allergy.category, Allergy.substance)
            )
        )
        items = [
            SummaryItem(
                label=row.substance,
                value=row.reaction or "",
                detail=" · ".join(p for p in (row.severity, verification_label(row.verification)) if p) or None,
                source_ref=EntityRef(type="allergy", id=row.id, label=row.substance),
            )
            for row in rows
        ]
        return [
            SummarySection(
                key="allergies",
                title_key="allergies:summary.allergies",
                title=t("summary.allergies", lang),
                order=10,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


class AllergySearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{_escape(query)}%"
        stmt = select(Allergy).where(
            or_(Allergy.substance.ilike(pattern, escape="\\"), Allergy.reaction.ilike(pattern, escape="\\"))
        )
        if person_id:
            stmt = stmt.where(Allergy.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type="allergy",
                id=row.id,
                person_id=row.person_id,
                title=row.substance,
                snippet=" · ".join(p for p in (row.reaction, verification_label(row.verification)) if p),
                at=_at(_event_day(row)),
                url=f"/allergies/{row.id}",
                score=0.6,
            )
            for row in session.scalars(stmt.limit(20))
        ]
