"""Contract implementations of the immunizations module (read-only, deterministic, catalog rules only)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.reminders.contract import ReminderSpec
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
from app.i18n import DISPLAY_TZ, format_date, translator
from app.modules.immunizations import service
from app.modules.immunizations.catalog import Rule
from app.modules.immunizations.models import Immunization
from app.modules.immunizations.rules import UNASSIGNED, Dose, RuleSummary, summarize_rules
from app.schemas import EntityRef

MODULE = "immunizations"
t = translator(__package__)

immunization_entity = EntityType(
    name="immunization", model=Immunization, label=lambda i: i.vaccine_name, url="/immunizations/{id}"
)


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _month(day: date, lang: str) -> str:
    return f"{day.month:02d}/{day.year}" if lang == "de" else f"{day.year}-{day.month:02d}"


def _short(text: str, limit: int = 50) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def rule_source(rule: Rule, qid: str = "Q1") -> TheaSource:
    return TheaSource(
        id=qid,
        kind="catalog_rule",
        ref=TheaEntityRef(type="catalog_rule", id=f"{MODULE}:{rule.id}", label=rule.source),
        locator=rule.names.de,
    )


def dose_source(dose: Dose, qid: str) -> TheaSource:
    label = f"{dose.vaccine_name} · {format_date(dose.administered_on)}"
    return TheaSource(id=qid, kind="entry", ref=TheaEntityRef(type="immunization", id=dose.id, label=label))


def _review_suffix(rule: Rule, lang: str) -> str:
    return t("thea.unreviewed", lang) if rule.needs_review else ""


class ImmunizationTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"):
        catalog = service.catalog_for(session)
        events: list[TimelineEvent] = []
        for row in session.scalars(select(Immunization).where(Immunization.person_id == person_id)):
            at = _at(row.administered_on)
            if (start and at < start) or (end and at >= end):
                continue
            parts = [", ".join(catalog.target_name(x) for x in row.targets or [])]
            if row.dose_number:
                parts.append(t("timeline.dose", lang, number=row.dose_number))
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:immunization:{row.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="immunization",
                    at=at,
                    precision="date",
                    title=row.vaccine_name,
                    summary=" · ".join(p for p in parts if p) or None,
                    icon="shield",
                    color="chart-6",
                    ref=EntityRef(type="immunization", id=row.id, label=row.vaccine_name),
                    url=f"/immunizations/{row.id}",
                    tags=list(row.targets or []),
                )
            )
        return events


def _rule_statement(summary: RuleSummary, ctx: ResolvedTheaContext) -> TheaStatement | None:
    rule, lang = summary.rule, ctx.lang
    name = rule.names.get(lang)
    suffix = _review_suffix(rule, lang)
    ids = [rule.id, summary.last_dose.id if summary.last_dose else "none", summary.status]
    if rule.kind == "booster" and summary.status in ("due", "due_soon") and summary.due_on and summary.last_dose:
        key = "thea.due_since" if summary.status == "due" else "thea.due_from"
        return TheaStatement(
            id=statement_id("erinnerung", MODULE, ids, ctx.data_version),
            kind="erinnerung",
            tone="beachten" if summary.status == "due" else "neutral",
            text=_short(t(key, lang, rule=name, date=_month(summary.due_on, lang)) + suffix, 200),
            sources=[rule_source(rule), dose_source(summary.last_dose, "Q2")],
            target=TheaEntityRef(type="immunization", id=summary.last_dose.id, label=summary.last_dose.vaccine_name),
            actions=[TheaAction(kind="oeffnen", target=TheaEntityRef(type="immunization", id=summary.last_dose.id))],
        )
    if rule.kind == "booster" and summary.status == "no_entry":
        return TheaStatement(
            id=statement_id("hinweis", MODULE, ids, ctx.data_version),
            kind="hinweis",
            text=_short(t("thea.no_entry", lang, rule=name) + suffix, 200),
            sources=[rule_source(rule)],
        )
    if rule.kind == "window" and summary.status == "open":
        age = (
            t("thea.age_range", lang, min=rule.age_min, max=rule.age_max)
            if rule.age_max is not None
            else t("thea.age_from", lang, min=rule.age_min)
        )
        return TheaStatement(
            id=statement_id("erinnerung", MODULE, ids, ctx.data_version),
            kind="erinnerung",
            text=_short(
                t("thea.window_open", lang, rule=name, age=age, doses=rule.doses, counted=summary.doses_counted)
                + suffix,
                200,
            ),
            sources=[rule_source(rule)],
        )
    return None


class ImmunizationThea:
    """Facts and catalog reminders only - no recommendation beyond the catalog (thea.md §7)."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        out: list[TheaStatement] = []
        rows = list(session.scalars(select(Immunization).where(Immunization.person_id == ctx.person.id)))
        selected = [e for e in ([ctx.selection] if ctx.selection else []) if e.type == "immunization"]
        if selected:
            row = next((r for r in rows if r.id == selected[0].id), None)
            return self._detail(ctx, session, row) if row is not None else []
        catalog, statuses = service.evaluate_person(session, ctx.person.id, date.today())
        if not catalog.loaded:
            out.append(self._hint(ctx, "catalog_missing", t("thea.catalog_missing", lang)))
        elif ctx.person.birth_date is None:
            out.append(self._hint(ctx, "no_birth_date", t("thea.no_birth_date", lang)))
        if not rows:
            out.append(self._hint(ctx, "empty", t("thea.empty", lang)))
        for summary in summarize_rules(statuses):
            statement = _rule_statement(summary, ctx)
            if statement is not None:
                out.append(statement)
        unassigned = next((s for s in statuses if s.target_id == UNASSIGNED), None)
        if unassigned is not None:
            dose = unassigned.doses[-1]
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, [d.id for d in unassigned.doses], ctx.data_version),
                    kind="pruefhinweis",
                    text=t("thea.unassigned", lang, count=len(unassigned.doses)),
                    sources=[dose_source(dose, "Q1")],
                    target=TheaEntityRef(type="immunization", id=dose.id, label=dose.vaccine_name),
                )
            )
        return out[:8]

    def _hint(self, ctx: ResolvedTheaContext, key: str, text: str) -> TheaStatement:
        return TheaStatement(id=statement_id("hinweis", MODULE, [key], ctx.data_version), kind="hinweis", text=text)

    def _detail(self, ctx: ResolvedTheaContext, session: Session, row: Immunization) -> list[TheaStatement]:
        lang = ctx.lang
        ref = TheaEntityRef(type="immunization", id=row.id, label=row.vaccine_name)
        entry = TheaSource(id="Q1", kind="entry", ref=ref)
        text = t("thea.entry", lang, date=format_date(row.administered_on, lang), vaccine=_short(row.vaccine_name))
        if row.batch:
            text += t("thea.batch", lang, batch=_short(row.batch, 30))
        out = [
            TheaStatement(
                id=statement_id("fakt", MODULE, [row.id], ctx.data_version),
                kind="fakt",
                text=_short(text, 200),
                sources=[entry],
                target=ref,
            )
        ]
        if not row.targets:
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, [row.id, "targets"], ctx.data_version),
                    kind="pruefhinweis",
                    text=t("thea.no_targets", lang, vaccine=_short(row.vaccine_name)),
                    sources=[entry],
                    target=ref,
                )
            )
        docs = service.source_refs(session, [row.id]).get(row.id, [])
        if docs:
            doc = docs[0]
            src = TheaSource(
                id="Q2", kind="document_page", ref=TheaEntityRef(type=doc.type, id=doc.id, label=doc.label)
            )
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, doc.id], ctx.data_version),
                    kind="fakt",
                    text=t("thea.source", lang, label=_short(doc.label or t("thea.document", lang), 80)),
                    sources=[src],
                    target=src.ref,
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        catalog, statuses = service.evaluate_person(session, ctx.person.id, date.today())
        facts: list[TheaFact] = []
        rows = session.scalars(
            select(Immunization)
            .where(Immunization.person_id == ctx.person.id)
            .order_by(Immunization.administered_on)
            .limit(60)
        )
        for row in rows:
            qid = f"Q{len(facts) + 1}"
            dose = Dose(row.id, row.administered_on, row.vaccine_name, tuple(row.targets or ()), row.dose_number)
            facts.append(
                TheaFact(
                    id=qid,
                    label=row.vaccine_name,
                    value=", ".join(catalog.target_name(x, lang) for x in row.targets or []),
                    at=_at(row.administered_on),
                    source=dose_source(dose, qid),
                )
            )
        for summary in summarize_rules(statuses):
            qid = f"Q{len(facts) + 1}"
            value = t(f"status.{summary.status}", lang)
            if summary.due_on:
                value += f" ({format_date(summary.due_on, lang)})"
            facts.append(
                TheaFact(id=qid, label=summary.rule.names.get(lang), value=value, source=rule_source(summary.rule, qid))
            )
        return facts


immunization_export = ModelExportProvider(module=MODULE, models=[Immunization])


def _status_text(summary_status: str, due_on: date | None) -> str:
    text = t(f"status.{summary_status}", "de")
    return f"{text} {_month(due_on, 'de')}" if due_on and summary_status in ("due", "due_soon", "current") else text


class ImmunizationSummary:
    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose == "emergency":
            rows = list(
                session.scalars(
                    select(Immunization)
                    .where(Immunization.person_id == person_id)
                    .order_by(Immunization.administered_on.desc())
                )
            )
            last = next((r for r in rows if "tetanus" in (r.targets or [])), None)
            items = (
                [
                    SummaryItem(
                        label=t("summary.last_tetanus", lang),
                        label_key="immunizations:summary.last_tetanus",
                        value=format_date(last.administered_on),
                        detail=last.vaccine_name,
                        source_ref=EntityRef(type="immunization", id=last.id, label=last.vaccine_name),
                    )
                ]
                if last
                else []
            )
            return [
                SummarySection(
                    key="immunizations_tetanus",
                    title_key="immunizations:summary.tetanus",
                    title=t("summary.tetanus", lang),
                    order=30,
                    items=items,
                    empty_text=t("summary.no_tetanus", lang),
                )
            ]
        catalog, statuses = service.evaluate_person(session, person_id, date.today())
        items: list[SummaryItem] = []
        for status in statuses:
            if not status.doses or status.target_id == UNASSIGNED:
                continue
            last = status.doses[-1]
            rule_texts = [
                f"{e.rule.names.de}: {_status_text(e.status, e.due_on)}"
                for e in status.evaluations
                if e.status not in ("complete",)
            ]
            items.append(
                SummaryItem(
                    label=catalog.target_name(status.target_id),
                    value=format_date(last.administered_on),
                    detail=" · ".join(rule_texts) or None,
                    tone="beachten" if any(e.status in ("due", "open") for e in status.evaluations) else "neutral",
                    source_ref=EntityRef(type="immunization", id=last.id, label=last.vaccine_name),
                )
            )
        return [
            SummarySection(
                key="immunizations",
                title_key="immunizations:summary.status",
                title=t("summary.status", lang),
                order=50,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


class ImmunizationSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{_escape(query)}%"
        stmt = select(Immunization).where(
            or_(Immunization.vaccine_name.ilike(pattern, escape="\\"), Immunization.batch.ilike(pattern, escape="\\"))
        )
        if person_id:
            stmt = stmt.where(Immunization.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type="immunization",
                id=row.id,
                person_id=row.person_id,
                title=row.vaccine_name,
                snippet=format_date(row.administered_on) + (f" · Ch.-B. {row.batch}" if row.batch else ""),
                at=_at(row.administered_on),
                url=f"/immunizations/{row.id}",
                score=0.5,
            )
            for row in session.scalars(stmt.limit(20))
        ]


class BoosterReminders:
    """One reminder per booster rule, tied to the dose it counts from (a new dose -> a new reminder)."""

    module = MODULE

    def generate(self, session: Session, person_id: str) -> list[ReminderSpec]:
        _catalog, statuses = service.evaluate_person(session, person_id, date.today())
        specs: list[ReminderSpec] = []
        for summary in summarize_rules(statuses):
            rule, last = summary.rule, summary.last_dose
            if rule.kind != "booster" or last is None or summary.due_on is None:
                continue
            interval = t("reminder.years", "de", years=rule.interval_years) if rule.interval_years else ""
            if rule.interval_months:
                interval = (interval + " " if interval else "") + t(
                    "reminder.months", "de", months=rule.interval_months
                )
            details = t(
                "reminder.details",
                "de",
                date=format_date(last.administered_on),
                vaccine=last.vaccine_name,
                interval=interval,
                source=rule.source,
            )
            if rule.notes:
                details += " " + rule.notes.de
            if rule.needs_review:
                details += " " + t("reminder.unreviewed", "de")
            specs.append(
                ReminderSpec(
                    key=f"{MODULE}:{rule.id}:{last.id}",
                    title=t("reminder.title", "de", rule=rule.names.de),
                    due_at=datetime.combine(summary.due_on, time(9, 0), tzinfo=DISPLAY_TZ).astimezone(UTC),
                    details=details,
                    target=EntityRef(type="immunization", id=last.id, label=last.vaccine_name),
                )
            )
        return specs
