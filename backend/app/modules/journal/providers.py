"""Read-only timeline, search, export and contextual journal facts."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.notes.models import Note
from app.core.search.contract import SearchHit
from app.core.thea.contract import ResolvedTheaContext, TheaEntityRef, TheaFact, TheaSource, TheaStatement, statement_id
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType
from app.i18n import DISPLAY_TZ, format_date, translator
from app.modules.journal import service
from app.modules.journal.models import JournalEvent
from app.schemas import EntityRef

MODULE = "journal"
MAX_EVENTS = 10
MAX_FACTS = 15
t = translator(__package__)
journal_entity = EntityType(
    name=service.ENTITY_TYPE, model=JournalEvent, label=lambda e: e.title, url="/journal?event={id}"
)
journal_export = ModelExportProvider(module=MODULE, models=[JournalEvent])


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _when(at: datetime, lang: str) -> str:
    local = at.astimezone(DISPLAY_TZ)
    return f"{format_date(local, lang)} {local:%H:%M}"


def _interval(event: JournalEvent, lang: str) -> str:
    start = _when(event.start_at, lang)
    return start if event.end_at is None else f"{start} – {_when(event.end_at, lang)}"


def _ref(event: JournalEvent) -> TheaEntityRef:
    return TheaEntityRef(
        type=service.ENTITY_TYPE, id=event.id, label=_short(event.title, 80), url=service.event_url(event.id)
    )


class JournalTimeline:
    module = MODULE

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"
    ) -> list[TimelineEvent]:
        # The timeline contract bounds event start; the journal's own charts have overlap queries.
        query = select(JournalEvent).where(JournalEvent.person_id == person_id)
        if start is not None:
            query = query.where(JournalEvent.start_at >= start)
        if end is not None:
            query = query.where(JournalEvent.start_at < end)
        return [
            TimelineEvent(
                id=f"{MODULE}:{service.ENTITY_TYPE}:{event.id}",
                person_id=person_id,
                module=MODULE,
                kind=event.kind,
                at=event.start_at,
                end=event.end_at,
                title=event.title,
                summary=t(f"kind.{event.kind}", lang),
                ref=EntityRef(type=service.ENTITY_TYPE, id=event.id, label=event.title),
                url=service.event_url(event.id),
                tags=event.tags,
            )
            for event in session.scalars(query.order_by(JournalEvent.start_at, JournalEvent.id))
        ]


class JournalSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        needle = query.strip()
        if not needle:
            return []
        kind_matches = [
            kind
            for kind in ("sport", "sleep", "stress", "coffee", "meal", "medication", "illness", "observation", "other")
            if any(needle.casefold() in t(f"kind.{kind}", lang).casefold() for lang in ("de", "en"))
        ]
        rows = select(JournalEvent).where(
            or_(
                JournalEvent.title.icontains(needle, autoescape=True),
                JournalEvent.description.icontains(needle, autoescape=True),
                JournalEvent.kind.in_(kind_matches),
            )
        )
        if person_id is not None:
            rows = rows.where(JournalEvent.person_id == person_id)
        return [
            SearchHit(
                module=MODULE,
                type=service.ENTITY_TYPE,
                id=event.id,
                person_id=event.person_id,
                title=event.title,
                snippet=_short(event.description or "", 140) or None,
                at=event.start_at,
                url=service.event_url(event.id),
                score=0.7,
            )
            for event in session.scalars(rows.order_by(JournalEvent.start_at.desc(), JournalEvent.id).limit(30))
        ]


def _events_for_context(ctx: ResolvedTheaContext, session: Session) -> list[JournalEvent]:
    if ctx.person_id is None:
        return []
    requested = ctx.ctx.range
    selected_id = ctx.selection.id if ctx.selection is not None and ctx.selection.type == service.ENTITY_TYPE else None
    if ctx.module != MODULE and requested is None and selected_id is None:
        return []  # no unspecified history in another module's context
    start_day = requested.from_ if requested else None
    end_day = requested.to if requested else None
    if start_day is not None and end_day is not None and start_day > end_day:
        return []
    start = datetime.combine(start_day, time.min, tzinfo=DISPLAY_TZ) if start_day else None
    end = (
        datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=DISPLAY_TZ)
        if end_day and end_day != date.max
        else None
    )
    query = service.overlapping_events(ctx.person_id, start, end)
    # A specific selected event takes precedence, but must also satisfy the person/range restriction.
    if selected_id:
        chosen = session.scalar(query.where(JournalEvent.id == selected_id))
        if chosen is not None:
            return [chosen]
        return []
    # A chart can advertise the events relevant to its selected day/point as validated entities.
    # Prefer those without dropping the other visible events or bypassing the date range.
    relevant_ids = _relevant_ids(ctx)
    relevant: list[JournalEvent] = []
    if relevant_ids:
        relevant = list(
            session.scalars(
                query.where(JournalEvent.id.in_(relevant_ids[:500]))
                .order_by(JournalEvent.start_at.desc(), JournalEvent.id)
                .limit(MAX_EVENTS)
            )
        )
        if relevant:
            query = query.where(JournalEvent.id.not_in([event.id for event in relevant]))
    return relevant + list(
        session.scalars(query.order_by(JournalEvent.start_at.desc(), JournalEvent.id).limit(MAX_EVENTS - len(relevant)))
    )


def _relevant_ids(ctx: ResolvedTheaContext) -> list[str]:
    if ctx.selection is not None and ctx.selection.type == service.ENTITY_TYPE:
        return [ctx.selection.id] if ctx.selection.person_id == ctx.person_id else []
    return list(
        dict.fromkeys(
            entity.id
            for entity in ctx.entities
            if entity.type == service.ENTITY_TYPE and entity.person_id == ctx.person_id
        )
    )


class JournalThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        events = _events_for_context(ctx, session)
        if not events:
            return []
        # Do not speculate about measurements or causes; state only a recorded event.
        event = events[0]
        source = TheaSource(id="Q1", kind="entry", ref=_ref(event))
        return [
            TheaStatement(
                id=statement_id("fakt", MODULE, [event.id], ctx.data_version),
                kind="fakt",
                module=MODULE,
                text=t("thea.recorded", ctx.lang, title=_short(event.title, 65), when=_interval(event, ctx.lang)),
                sources=[source],
                target=source.ref,
            )
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        events = _events_for_context(ctx, session)
        if not events or ctx.person_id is None:
            return []
        facts: list[TheaFact] = []
        relevant = {event.id for event in events}.intersection(_relevant_ids(ctx))
        contextual_id = next(iter(relevant)) if len(relevant) == 1 else None
        notes: dict[str, list[Note]] = {}
        for note in session.scalars(
            select(Note)
            .where(
                Note.person_id == ctx.person_id,
                Note.target_type == service.ENTITY_TYPE,
                Note.target_id.in_([event.id for event in events]),
            )
            .order_by(Note.updated_at.desc())
            .limit(60)
        ):
            notes.setdefault(note.target_id, []).append(note)

        for event in events:
            value = f"{event.title} · {_interval(event, ctx.lang)}"
            if event.description:
                value += f" · {t('fact.description', ctx.lang)}: {_short(event.description, 700)}"
            if event.tags:
                value += f" · {t('fact.tags', ctx.lang)}: {', '.join(event.tags)}"
            qid = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=qid,
                    label=t(
                        "fact.event",
                        ctx.lang,
                        kind=t(f"kind.{event.kind}", ctx.lang),
                        source=t(f"source.{event.source}", ctx.lang),
                    ),
                    value=value,
                    at=event.start_at,
                    source=TheaSource(id=qid, kind="entry", ref=_ref(event)),
                )
            )
            for note in notes.get(event.id, [])[:2]:
                if len(facts) >= MAX_FACTS:
                    break
                qid = f"Q{len(facts) + 1}"
                facts.append(
                    TheaFact(
                        id=qid,
                        label=t("fact.note", ctx.lang, event=_short(event.title, 80)),
                        value=_short(note.text, 500)
                        + (f" · {t('fact.tags', ctx.lang)}: {', '.join(note.tags)}" if note.tags else ""),
                        at=event.start_at,
                        source=TheaSource(
                            id=qid,
                            kind="entry",
                            ref=TheaEntityRef(
                                type="note", id=note.id, label=t("fact.note", ctx.lang, event=_short(event.title, 80))
                            ),
                        ),
                    )
                )
            # Contextual comparisons are descriptive and anchored to this one documented interval.
            # Add them before the other period facts so the selected event's recorded data is retained.
            if event.id == contextual_id and len(facts) < MAX_FACTS:
                from app.modules.journal.contextual import event_context_facts

                for fact in event_context_facts(session, event, ctx.lang, max_facts=min(5, MAX_FACTS - len(facts))):
                    qid = f"Q{len(facts) + 1}"
                    source = fact.source.model_copy(update={"id": qid})
                    facts.append(fact.model_copy(update={"id": qid, "source": source}))
            if len(facts) >= MAX_FACTS:
                break
        return facts[:MAX_FACTS]
