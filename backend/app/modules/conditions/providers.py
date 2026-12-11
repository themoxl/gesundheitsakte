"""Contract implementations of the conditions module (all read-only, deterministic, no AI)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.core.body.contract import BodyProvider
from app.core.body.derive import derive_icd10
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
from app.i18n import format_date, translator
from app.modules.conditions import icd10gm
from app.modules.conditions.dates import format_partial, partial_start
from app.modules.conditions.models import Condition
from app.modules.conditions.service import source_refs
from app.schemas import EntityRef

MODULE = "conditions"
t = translator(__package__)

condition_entity = EntityType(name="condition", model=Condition, label=lambda c: c.display_text, url="/conditions/{id}")


def _condition_assignments(session: Session, ids: Mapping[str, str]) -> dict[str, tuple[Assignment, ...]]:
    query = select(Condition.id, Condition.person_id, Condition.icd10_code).where(Condition.id.in_(ids))
    assignments = {}
    for condition_id, person_id, code in session.execute(query):
        if ids[condition_id] != person_id:
            continue
        derived = derive_icd10(code)
        if derived:
            assignments[condition_id] = derived
    return assignments


condition_body = BodyProvider(ref_type=condition_entity.name, derive=_condition_assignments)


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def status_label(status: str, lang: str = "de") -> str:
    return t(f"status.{status}", lang)


def _event_day(row: Condition) -> date:
    return partial_start(row.onset) or row.recorded_on or row.created_at.date()


def _ref(row: Condition) -> TheaEntityRef:
    return TheaEntityRef(type="condition", id=row.id, label=_short(row.display_text))


def _entry_source(row: Condition, qid: str = "Q1") -> TheaSource:
    return TheaSource(id=qid, kind="entry", ref=_ref(row))


def _status_since(row: Condition) -> date:
    """Date since the recorded status holds: a later status change wins over the letter date."""
    changed_later = row.status_changed_at - row.created_at > timedelta(minutes=1)
    if changed_later:
        return row.status_changed_at.date()
    return row.recorded_on or row.created_at.date()


class ConditionTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        events: list[TimelineEvent] = []
        for row in session.scalars(select(Condition).where(Condition.person_id == person_id)):
            at = _at(_event_day(row))
            if (start and at < start) or (end and at >= end):
                continue
            resolved = partial_start(row.resolved)
            summary = status_label(row.status) + (f" · {row.icd10_code}" if row.icd10_code else "")
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:condition:{row.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="condition",
                    at=at,
                    precision="date",
                    end=_at(resolved) if resolved else None,
                    title=row.display_text,
                    summary=summary,
                    icon="stethoscope",
                    color="chart-3",
                    ref=EntityRef(type="condition", id=row.id, label=row.display_text),
                    url=f"/conditions/{row.id}",
                    tags=[row.status],
                )
            )
        return events


class ConditionThea:
    """Facts with sources only: no new diagnoses, no status changes, no exclusion (thea.md §7)."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        rows = list(session.scalars(select(Condition).where(Condition.person_id == ctx.person.id)))
        if not rows:
            return []
        out: list[TheaStatement] = []
        selected_ids = {e.id for e in ([ctx.selection] if ctx.selection else []) if e.type == "condition"}
        if ctx.selection is None:
            active = [r for r in rows if r.status == "active"]
            suspected = [r for r in rows if r.status == "suspected"]
            if active or suspected:
                listed = (active + suspected)[:6]
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [r.id for r in listed], ctx.data_version),
                        kind="fakt",
                        text=t("thea.counts", lang, active=len(active), suspected=len(suspected)),
                        sources=[_entry_source(r, f"Q{i}") for i, r in enumerate(listed, start=1)],
                    )
                )
        focus = [r for r in rows if r.id in selected_ids] if selected_ids else rows
        suspected_focus = sorted((r for r in focus if r.status == "suspected"), key=_status_since)[:3]
        for row in suspected_focus:
            since = _status_since(row)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, "suspected"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.suspected_since", lang, text=_short(row.display_text), date=format_date(since, lang)),
                    sources=[_entry_source(row)],
                    target=_ref(row),
                    actions=[
                        TheaAction(
                            kind="arztfrage_vorschlagen",
                            label=t("thea.ask_label", lang),
                            target=_ref(row),
                            payload={"text": t("thea.ask_text", lang, text=_short(row.display_text))},
                        )
                    ],
                )
            )
        if selected_ids:
            out.extend(self._detail(ctx, session, [r for r in rows if r.id in selected_ids]))
        return out

    def _detail(self, ctx: ResolvedTheaContext, session: Session, rows: list[Condition]) -> list[TheaStatement]:
        lang = ctx.lang
        out: list[TheaStatement] = []
        sources = source_refs(session, [r.id for r in rows])
        has_icd = icd10gm.code_count(session) > 0
        titles = icd10gm.titles_for(session, [r.icd10_code for r in rows]) if has_icd else {}
        latest = icd10gm.latest_import(session) if has_icd else None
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
                        text=t("thea.no_source", lang, text=_short(row.display_text)),
                        target=_ref(row),
                    )
                )
            if row.icd10_code:
                base = icd10gm.base_code(row.icd10_code)
                if base is None:
                    out.append(
                        TheaStatement(
                            id=statement_id("pruefhinweis", MODULE, [row.id, "format"], ctx.data_version),
                            kind="pruefhinweis",
                            text=t("thea.code_format", lang, code=row.icd10_code),
                            sources=[_entry_source(row)],
                            target=_ref(row),
                        )
                    )
                elif has_icd and base not in titles:
                    out.append(
                        TheaStatement(
                            id=statement_id("pruefhinweis", MODULE, [row.id, "unknown"], ctx.data_version),
                            kind="pruefhinweis",
                            text=t("thea.code_unknown", lang, code=base, version=(latest.version if latest else "")),
                            sources=[_entry_source(row)],
                            target=_ref(row),
                        )
                    )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        rows = session.scalars(
            select(Condition).where(Condition.person_id == ctx.person.id).order_by(Condition.created_at).limit(40)
        )
        facts: list[TheaFact] = []
        for index, row in enumerate(rows, start=1):
            qid = f"Q{index}"
            value = status_label(row.status, ctx.lang) + (f", ICD {row.icd10_code}" if row.icd10_code else "")
            if row.onset:
                value += ", " + t("thea.onset", ctx.lang, date=format_partial(row.onset, ctx.lang))
            facts.append(
                TheaFact(
                    id=qid,
                    label=row.display_text,
                    value=value,
                    at=_at(row.recorded_on) if row.recorded_on else None,
                    source=_entry_source(row, qid),
                )
            )
        return facts


condition_export = ModelExportProvider(module=MODULE, models=[Condition])


class ConditionSummary:
    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        wanted = ("active",) if purpose == "emergency" else ("active", "suspected")
        rows = list(
            session.scalars(
                select(Condition)
                .where(Condition.person_id == person_id, Condition.status.in_(wanted))
                .order_by(Condition.status, Condition.display_text)
            )
        )
        items = []
        for row in rows:
            details = []
            if row.status != "active":
                details.append(status_label(row.status))
            if row.onset:
                details.append(t("summary.since", lang, date=format_partial(row.onset)))
            items.append(
                SummaryItem(
                    label=row.display_text,
                    value=row.icd10_code or "",
                    detail=" · ".join(details) or None,
                    tone="beachten" if row.status == "suspected" else "neutral",
                    source_ref=EntityRef(type="condition", id=row.id, label=row.display_text),
                )
            )
        key = "conditions_active" if purpose == "emergency" else "conditions"
        return [
            SummarySection(
                key=key,
                title_key=f"conditions:summary.{key}",
                title=t(f"summary.{key}", lang),
                order=20,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


class ConditionSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{_escape(query)}%"
        stmt = select(Condition).where(
            or_(Condition.display_text.ilike(pattern, escape="\\"), Condition.icd10_code.ilike(pattern, escape="\\"))
        )
        if person_id:
            stmt = stmt.where(Condition.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type="condition",
                id=row.id,
                person_id=row.person_id,
                title=row.display_text,
                snippet=" · ".join(p for p in (row.icd10_code, status_label(row.status)) if p),
                at=_at(_event_day(row)),
                url=f"/conditions/{row.id}",
                score=0.6,
            )
            for row in session.scalars(stmt.limit(20))
        ]
