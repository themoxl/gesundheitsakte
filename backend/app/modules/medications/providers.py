"""Contract implementations of the medications module (read-only, fast)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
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
from app.i18n import DISPLAY_TZ, format_date, format_number, translator
from app.modules.medcommon.models import PznEntry
from app.modules.medcommon.supply import compute_reach, get_supply, lead_days_setting
from app.modules.medications.models import DoseSchedule, Medication
from app.modules.medications.service import last_changed_at, person_medications, schedule_label_of
from app.schemas import EntityRef

MODULE = "medications"
ENTITY = "medication"
MAX_TEXT = 200
REORDER_HINT_DAYS = 14  # reach statements for "Rezept holen bis" within the next two weeks (calendar hint)
t = translator(__package__)


def medication_url(medication_id: str) -> str:
    return f"/medications?medication={medication_id}"


def _label(medication: Medication) -> str:
    return " ".join(x for x in (medication.name, medication.strength) if x)


medication_entity = EntityType(name=ENTITY, model=Medication, label=_label, url="/medications?medication={id}")


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _ref(medication: Medication) -> TheaEntityRef:
    return TheaEntityRef(type=ENTITY, id=medication.id, label=_label(medication))


def count_key(count: int, as_needed: int) -> str:
    base = "thea.count_one" if count == 1 else "thea.count"
    return base + ("_with_as_needed" if as_needed else "")


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def _today(ctx: ResolvedTheaContext | None = None) -> date:
    now = ctx.now if ctx is not None and ctx.now is not None else datetime.now(UTC)
    return now.astimezone(DISPLAY_TZ).date()


def schedule_text(schedule: DoseSchedule | None, lang: str) -> str:
    if schedule is None:
        return ""
    label = schedule_label_of(schedule)
    unit = f" {schedule.unit}" if schedule.unit and schedule.kind == "structured" else ""
    if schedule.weekday:
        day = t(f"weekdays.{schedule.weekday}", lang)
        return f"{label}{unit} ({day})"
    return f"{label}{unit}"


class MedicationTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"):
        events: list[TimelineEvent] = []

        def add(event_id: str, kind: str, day: date, title: str, medication: Medication) -> None:
            at = _at(day)
            if (start and at < start) or (end and at >= end):
                return
            events.append(
                TimelineEvent(
                    id=event_id,
                    person_id=person_id,
                    module=MODULE,
                    kind=kind,
                    at=at,
                    precision="date",
                    title=title,
                    icon="pill",
                    color="chart-4",
                    ref=EntityRef(type=ENTITY, id=medication.id, label=_label(medication)),
                    url=medication_url(medication.id),
                )
            )

        for medication in person_medications(session, person_id):
            label = _label(medication)
            if medication.start_date:
                add(
                    f"{MODULE}:{ENTITY}:{medication.id}:start",
                    "medication_start",
                    medication.start_date,
                    t("timeline.start", lang, name=label),
                    medication,
                )
            if medication.end_date:
                add(
                    f"{MODULE}:{ENTITY}:{medication.id}:end",
                    "medication_end",
                    medication.end_date,
                    t("timeline.end", lang, name=label),
                    medication,
                )
            for schedule in medication.schedules:
                add(
                    f"{MODULE}:dose_schedule:{schedule.id}",
                    "dose_schedule",
                    schedule.valid_from,
                    t("timeline.schedule", lang, name=label, schedule=schedule_text(schedule, lang)),
                    medication,
                )
        return events


class MedicationThea:
    """Facts with sources: schedule since, plan last changed, reach from linked stock. Never dose advice."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        medications = person_medications(session, ctx.person.id)
        if not medications:
            return []
        selected_ids = ([ctx.selection.id] if ctx.selection and ctx.selection.type == ENTITY else []) or (
            ids if len(ids := ctx.entity_ids(ENTITY)) == 1 else []
        )
        selected = [m for m in medications if m.id in selected_ids]
        if selected:
            return self._detail(ctx, session, selected[0])
        return self._overview(ctx, session, medications)

    def _detail(self, ctx: ResolvedTheaContext, session: Session, medication: Medication) -> list[TheaStatement]:
        lang = ctx.lang
        out: list[TheaStatement] = []
        source = TheaSource(id="Q1", kind="entry", ref=_ref(medication))
        schedule = medication.current_schedule
        if medication.status != "active":
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [medication.id, "status"], ctx.data_version),
                    kind="fakt",
                    text=_clip(t(f"thea.status_{medication.status}", lang, name=medication.name)),
                    sources=[source],
                    target=source.ref,
                )
            )
        elif schedule is not None:
            key = "thea.schedule_text" if schedule.kind == "text" else "thea.schedule"
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [medication.id, schedule.id], ctx.data_version),
                    kind="fakt",
                    text=_clip(
                        t(
                            key,
                            lang,
                            name=medication.name,
                            schedule=schedule_text(schedule, lang),
                            date=format_date(schedule.valid_from, lang),
                        )
                    ),
                    sources=[source],
                    target=source.ref,
                )
            )
        elif medication.as_needed:
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [medication.id, "as_needed"], ctx.data_version),
                    kind="fakt",
                    text=_clip(t("thea.as_needed", lang, name=medication.name)),
                    sources=[source],
                    target=source.ref,
                )
            )
        reach_statement = self._reach_statement(ctx, session, medication, "Q2", always=True)
        if reach_statement is not None:
            out.append(reach_statement)
        return out

    def _reach_statement(
        self, ctx: ResolvedTheaContext, session: Session, medication: Medication, qid: str, *, always: bool
    ) -> TheaStatement | None:
        supply = get_supply(session, medication.id)
        if supply is None:
            return None
        reach = compute_reach(supply, lead_days_setting(session))
        lang = ctx.lang
        if reach.status == "unit_mismatch" and always:
            return TheaStatement(
                id=statement_id("hinweis", MODULE, [medication.id, "unit_mismatch"], ctx.data_version),
                kind="hinweis",
                text=_clip(t("thea.unit_mismatch", lang, name=medication.name)),
                target=_ref(medication),
            )
        if reach.status != "ok" or reach.reach_until is None or reach.reorder_by is None:
            return None
        if not always and (reach.reorder_by - _today(ctx)).days > REORDER_HINT_DAYS:
            return None
        source = TheaSource(
            id=qid,
            kind="derived",
            ref=_ref(medication),
            locator=t(
                "thea.reach_formula",
                lang,
                stock=format_number(reach.stock or 0, lang),
                daily=format_number(round(reach.daily_amount or 0, 2), lang),
                date=format_date(reach.counted_on or _today(ctx), lang),
            ),
        )
        return TheaStatement(
            id=statement_id("erinnerung", MODULE, [medication.id, "reach", str(reach.reach_until)], ctx.data_version),
            kind="erinnerung",
            text=_clip(
                t(
                    "thea.reach",
                    lang,
                    name=medication.name,
                    until=format_date(reach.reach_until, lang),
                    reorder=format_date(reach.reorder_by, lang),
                    q=qid,
                )
            ),
            sources=[source],
            target=source.ref,
        )

    def _overview(
        self, ctx: ResolvedTheaContext, session: Session, medications: list[Medication]
    ) -> list[TheaStatement]:
        lang = ctx.lang
        out: list[TheaStatement] = []
        active = [m for m in medications if m.status == "active"]
        as_needed = [m for m in active if m.as_needed]
        if active:
            out.append(
                TheaStatement(
                    id=statement_id(
                        "hinweis", MODULE, ["count", str(len(active)), str(len(as_needed))], ctx.data_version
                    ),
                    kind="hinweis",
                    text=_clip(
                        t(count_key(len(active), len(as_needed)), lang, count=len(active), as_needed=len(as_needed))
                    ),
                )
            )
            changed = last_changed_at(active)
            newest = max(active, key=lambda m: max([m.updated_at, *[s.updated_at for s in m.schedules]]))
            if changed is not None:
                source = TheaSource(id="Q1", kind="entry", ref=_ref(newest))
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, ["plan_changed", newest.id], ctx.data_version),
                        kind="fakt",
                        text=_clip(t("thea.plan_changed", lang, date=format_date(changed, lang))),
                        sources=[source],
                        target=source.ref,
                    )
                )
        unnamed = [m for m in active if m.name.upper().startswith("PZN ")]
        if unnamed:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["unnamed", *[m.id for m in unnamed]], ctx.data_version),
                    kind="hinweis",
                    text=_clip(
                        t("thea.unnamed_one" if len(unnamed) == 1 else "thea.unnamed", lang, count=len(unnamed))
                    ),
                )
            )
        for index, medication in enumerate(active, start=2):
            statement = self._reach_statement(ctx, session, medication, f"Q{index}", always=False)
            if statement is not None:
                out.append(statement)
        return out[:8]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        facts: list[TheaFact] = []
        for index, medication in enumerate(person_medications(session, ctx.person.id, ["active", "paused"]), start=1):
            schedule = medication.current_schedule
            qid = f"Q{index}"
            facts.append(
                TheaFact(
                    id=qid,
                    label=_label(medication),
                    value=schedule_text(schedule, ctx.lang)
                    if schedule
                    else (t("summary.as_needed", ctx.lang) if medication.as_needed else ""),
                    at=_at(schedule.valid_from) if schedule else None,
                    source=TheaSource(id=qid, kind="entry", ref=_ref(medication)),
                )
            )
            if index >= 30:
                break
        return facts


medication_export = ModelExportProvider(module=MODULE, models=[Medication, DoseSchedule], global_models=[PznEntry])


class MedicationSummary:
    """Current medication for the emergency view and the doctor visit (as recorded, no evaluation)."""

    module = MODULE

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose) -> list[SummarySection]:
        lang = "de"
        rows = person_medications(session, person_id, ["active", "paused"])
        active = [m for m in rows if m.status == "active"]
        items = [self._item(m, lang) for m in active]
        sections = [
            SummarySection(
                key="medications",
                title_key="medications:summary.title",
                title=t("summary.title", lang),
                order=30,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]
        paused = [m for m in rows if m.status == "paused"]
        if purpose == "doctor_visit" and paused:
            sections.append(
                SummarySection(
                    key="medications_paused",
                    title_key="medications:summary.paused",
                    title=t("summary.paused", lang),
                    order=31,
                    items=[self._item(m, lang) for m in paused],
                )
            )
        return sections

    @staticmethod
    def _item(medication: Medication, lang: str) -> SummaryItem:
        schedule = medication.current_schedule
        if schedule is not None:
            value = schedule_text(schedule, lang)
        elif medication.as_needed:
            value = t("summary.as_needed", lang)
        else:
            value = ""
        detail = " · ".join(x for x in (medication.reason, medication.instructions) if x) or None
        return SummaryItem(
            label=_label(medication),
            value=value,
            detail=detail,
            source_ref=EntityRef(type=ENTITY, id=medication.id, label=_label(medication)),
        )


class MedicationSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        like = f"%{query}%"
        stmt = select(Medication).where(or_(Medication.name.ilike(like), Medication.pzn == query.strip()))
        if person_id:
            stmt = stmt.where(Medication.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type=ENTITY,
                id=m.id,
                person_id=m.person_id,
                title=_label(m),
                at=_at(m.start_date) if m.start_date else m.created_at,
                url=medication_url(m.id),
                score=0.7 if m.status == "active" else 0.4,
            )
            for m in session.scalars(stmt.limit(30))
        ]
