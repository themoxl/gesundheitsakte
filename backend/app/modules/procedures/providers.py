"""Contract implementations of the procedures module (all read-only, deterministic, no AI).
Thea never evaluates findings or interprets images (thea.md §7)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.core.body.contract import BodyProvider
from app.core.body.derive import derive_body_region
from app.core.export.contract import ModelExportProvider
from app.core.notes.models import Note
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
from app.i18n import format_date, translator
from app.modules.procedures.models import Procedure
from app.modules.procedures.service import imaging_refs, is_about_hearing, report_refs
from app.schemas import EntityRef

MODULE = "procedures"
t = translator(__package__)

procedure_entity = EntityType(name="procedure", model=Procedure, label=lambda p: p.title, url="/procedures/{id}")

RECENT_DAYS = 730  # doctor-visit summary: procedures of the last 24 months (a display window, not a medical rule)


def _procedure_assignments(session: Session, ids: Mapping[str, str]) -> dict[str, tuple[Assignment, ...]]:
    query = select(Procedure.id, Procedure.person_id, Procedure.body_region, Procedure.title).where(
        Procedure.id.in_(ids)
    )
    assignments = {}
    for procedure_id, person_id, body_region, title in session.execute(query):
        if ids[procedure_id] != person_id:
            continue
        # The region field is often empty; the title usually names the region or the method ("MRT Schädel").
        derived = derive_body_region(body_region) or derive_body_region(title)
        if derived:
            assignments[procedure_id] = derived
    return assignments


procedure_body = BodyProvider(ref_type=procedure_entity.name, derive=_procedure_assignments)


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def kind_label(kind: str, lang: str = "de") -> str:
    return t(f"kind.{kind}", lang)


def _ref(row: Procedure) -> TheaEntityRef:
    return TheaEntityRef(type="procedure", id=row.id, label=_short(row.title))


def _entry_source(row: Procedure, qid: str = "Q1") -> TheaSource:
    return TheaSource(id=qid, kind="entry", ref=_ref(row))


class ProcedureTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        events: list[TimelineEvent] = []
        for row in session.scalars(select(Procedure).where(Procedure.person_id == person_id)):
            at = _at(row.performed_on)
            if (start and at < start) or (end and at >= end):
                continue
            summary = " · ".join(p for p in (kind_label(row.kind), row.body_region, row.provider_text) if p)
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:procedure:{row.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="procedure",
                    at=at,
                    precision="date",
                    title=row.title,
                    summary=summary or None,
                    icon="scan",
                    color="chart-2",
                    ref=EntityRef(type="procedure", id=row.id, label=row.title),
                    url=f"/procedures/{row.id}",
                    tags=[row.kind],
                )
            )
        return events


class ProcedureThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        rows = list(
            session.scalars(
                select(Procedure)
                .where(Procedure.person_id == ctx.person.id)
                .order_by(Procedure.performed_on.desc(), Procedure.created_at.desc())
            )
        )
        if not rows:
            return []
        out: list[TheaStatement] = []
        selected_ids = {ctx.selection.id} if ctx.selection is not None and ctx.selection.type == "procedure" else set()
        if not selected_ids:
            latest = rows[0]
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [r.id for r in rows[:20]], ctx.data_version),
                    kind="fakt",
                    text=t(
                        "thea.counts",
                        lang,
                        count=len(rows),
                        title=_short(latest.title),
                        date=format_date(latest.performed_on, lang),
                    ),
                    sources=[_entry_source(latest)],
                    target=_ref(latest),
                )
            )
        focus = [r for r in rows if r.id in selected_ids] if selected_ids else rows
        for row in [r for r in focus if not (r.findings_summary or "").strip()][:3]:
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, "no-summary"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.no_summary", lang, title=_short(row.title), date=format_date(row.performed_on, lang)),
                    sources=[_entry_source(row)],
                    target=_ref(row),
                )
            )
        if selected_ids:
            out.extend(self._detail(ctx, session, [r for r in rows if r.id in selected_ids]))
        return out

    def _detail(self, ctx: ResolvedTheaContext, session: Session, rows: list[Procedure]) -> list[TheaStatement]:
        lang = ctx.lang
        out: list[TheaStatement] = []
        ids = [r.id for r in rows]
        reports = report_refs(session, ids)
        studies = imaging_refs(session, ids)
        note_rows = session.execute(
            select(Note.target_id, func.count())
            .where(Note.target_type == "procedure", Note.target_id.in_(ids))
            .group_by(Note.target_id)
        )
        note_counts = {target_id: int(count) for target_id, count in note_rows}
        for row in rows:
            docs = reports.get(row.id, [])
            if docs:
                doc = docs[0]
                src = TheaSource(
                    id="Q1", kind="document_page", ref=TheaEntityRef(type=doc.type, id=doc.id, label=doc.label)
                )
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [row.id, doc.id], ctx.data_version),
                        kind="fakt",
                        text=t("thea.report", lang, label=_short(doc.label or t("thea.document", lang), 80)),
                        sources=[src],
                        target=src.ref,
                        actions=[TheaAction(kind="oeffnen", target=src.ref)],
                    )
                )
            else:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, [row.id, "no-report"], ctx.data_version),
                        kind="hinweis",
                        text=t("thea.no_report", lang, title=_short(row.title)),
                        target=_ref(row),
                    )
                )
            notes = note_counts.get(row.id, 0)
            if notes:
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [row.id, f"notes-{notes}"], ctx.data_version),
                        kind="fakt",
                        text=t("thea.notes", lang, count=notes),
                        sources=[_entry_source(row)],
                        target=_ref(row),
                    )
                )
            linked = studies.get(row.id, [])
            if linked:
                sources = [
                    TheaSource(
                        id=f"Q{i}", kind="entry", ref=TheaEntityRef(type="imaging_study", id=s.id, label=s.label)
                    )
                    for i, s in enumerate(linked[:5], start=1)
                ]
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [row.id, *[s.id for s in linked]], ctx.data_version),
                        kind="fakt",
                        text=t("thea.imaging", lang, count=len(linked)),
                        sources=sources,
                        target=sources[0].ref,
                    )
                )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        rows = session.scalars(
            select(Procedure).where(Procedure.person_id == ctx.person.id).order_by(Procedure.performed_on).limit(40)
        )
        facts: list[TheaFact] = _hearing_facts(ctx, session)
        for row in rows:
            qid = f"Q{len(facts) + 1}"
            parts = [kind_label(row.kind, ctx.lang)]
            if row.body_region:
                parts.append(row.body_region)
            if row.findings_summary:
                parts.append(t("thea.summary_fact", ctx.lang, summary=row.findings_summary))
            facts.append(
                TheaFact(
                    id=qid,
                    label=row.title,
                    value=", ".join(parts),
                    at=_at(row.performed_on),
                    source=_entry_source(row, qid),
                )
            )
        return facts


def _hearing_facts(ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
    """What is stored for the hearing test in view: counts of values and linked photos/reports. Without it Thea could
    only guess whether values were read already."""
    selection = ctx.selection
    if ctx.person is None or selection is None or selection.type != "procedure":
        return []
    row = session.get(Procedure, selection.id)
    if row is None or row.person_id != ctx.person.id or not is_about_hearing(row):
        return []
    stored = row.hearing_measurements or {}

    def count(key: str) -> int:
        value = stored.get(key)
        return len(value) if isinstance(value, list) else 0

    value = t(
        "thea.hearing_values",
        ctx.lang,
        audiogram=count("audiogram"),
        teoae=count("teoae"),
        caloric=count("caloric"),
        reports=len(report_refs(session, [row.id]).get(row.id, [])),
    )
    label = t("thea.hearing_label", ctx.lang, title=_short(row.title))
    return [TheaFact(id="Q1", label=label, value=value, at=_at(row.performed_on), source=_entry_source(row))]


procedure_export = ModelExportProvider(module=MODULE, models=[Procedure])


class ProcedureSummary:
    """Doctor visit: recent procedures. Not part of the emergency view."""

    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        since = date.today() - timedelta(days=RECENT_DAYS)
        rows = session.scalars(
            select(Procedure)
            .where(Procedure.person_id == person_id, Procedure.performed_on >= since)
            .order_by(Procedure.performed_on.desc())
            .limit(10)
        )
        items = [
            SummaryItem(
                label=row.title,
                value=format_date(row.performed_on, lang),
                detail=" · ".join(p for p in (row.body_region, row.provider_text) if p) or None,
                source_ref=EntityRef(type="procedure", id=row.id, label=row.title),
            )
            for row in rows
        ]
        return [
            SummarySection(
                key="procedures_recent",
                title_key="procedures:summary.procedures_recent",
                title=t("summary.procedures_recent", lang),
                order=40,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


class ProcedureSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{_escape(query)}%"
        stmt = select(Procedure).where(
            or_(
                Procedure.title.ilike(pattern, escape="\\"),
                Procedure.body_region.ilike(pattern, escape="\\"),
                Procedure.findings_summary.ilike(pattern, escape="\\"),
            )
        )
        if person_id:
            stmt = stmt.where(Procedure.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type="procedure",
                id=row.id,
                person_id=row.person_id,
                title=row.title,
                snippet=" · ".join(p for p in (kind_label(row.kind), row.body_region) if p),
                at=_at(row.performed_on),
                url=f"/procedures/{row.id}",
                score=0.6,
            )
            for row in session.scalars(stmt.limit(20))
        ]
