"""Contract implementations of the episodes module (read-only, fast, no AI).

Thea and the summary state facts with sources ("läuft seit …", "letzte Gabe … vor …"). They never name a
next dose, an interval, a dose recommendation, an urgency or a judgement of values (thea.md §7, §11).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.core.body.contract import BodyProvider
from app.core.body.derive import derive_body_region
from app.core.export.contract import ModelExportProvider
from app.core.observations.models import Observation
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
from app.db import utcnow
from app.entities import EntityType, ResolvedEntity
from app.i18n import format_date, translator
from app.modules.episodes import service
from app.modules.episodes.models import Administration, Episode, Symptom
from app.modules.episodes.symptoms import SYMPTOMS, symptom_label
from app.schemas import EntityRef

MODULE = "episodes"
t = translator(__package__)


# --- entity types --------------------------------------------------------------------------------
def _episode_url(episode_id: str | None) -> str:
    return f"/episodes/{episode_id}" if episode_id else "/episodes"


def _resolve_symptom(session: Session, entity_id: str) -> ResolvedEntity | None:
    row = session.get(Symptom, entity_id)
    if row is None:
        return None
    return ResolvedEntity(
        type="episode_symptom",
        id=row.id,
        person_id=row.person_id,
        label=symptom_label(row.symptom, row.label),
        url=_episode_url(row.episode_id),
    )


def _resolve_administration(session: Session, entity_id: str) -> ResolvedEntity | None:
    row = session.get(Administration, entity_id)
    if row is None:
        return None
    return ResolvedEntity(
        type="episode_administration",
        id=row.id,
        person_id=row.person_id,
        label=row.medication_label,
        url=_episode_url(row.episode_id),
    )


episode_entity = EntityType(name="episode", model=Episode, label=lambda e: e.title, url="/episodes/{id}")
symptom_entity = EntityType(name="episode_symptom", model=Symptom, resolve=_resolve_symptom)
administration_entity = EntityType(name="episode_administration", model=Administration, resolve=_resolve_administration)


# --- body view -----------------------------------------------------------------------------------
def _episode_assignments(session: Session, ids: Mapping[str, str]) -> dict[str, tuple[Assignment, ...]]:
    """Area or system named by the title ("Erkältung", "Magen-Darm"), else by the recorded symptoms."""
    rows = session.execute(select(Episode.id, Episode.person_id, Episode.title).where(Episode.id.in_(ids)))
    titles = {episode_id: title for episode_id, person_id, title in rows if ids[episode_id] == person_id}
    symptoms: dict[str, set[tuple[int, str]]] = defaultdict(set)
    catalog_order = {slug: index for index, slug in enumerate(SYMPTOMS)}
    query = select(Symptom.episode_id, Symptom.symptom, Symptom.label).where(Symptom.episode_id.in_(titles))
    for episode_id, slug, label in session.execute(query):
        if episode_id is not None:
            symptoms[episode_id].add((catalog_order.get(slug, len(catalog_order)), symptom_label(slug, label)))
    assignments = {}
    for episode_id, title in titles.items():
        # catalog order, so the result does not depend on the order in which symptoms were entered
        labels = ", ".join(label for _, label in sorted(symptoms[episode_id]))
        derived = derive_body_region(title) or derive_body_region(labels)
        if derived:
            assignments[episode_id] = derived
    return assignments


# expected=False: an episode with fever alone has no body area and must not show up as "left to assign"
episode_body = BodyProvider(ref_type=episode_entity.name, derive=_episode_assignments, expected=False)


def _what(item: Administration) -> str:
    text = item.medication_label + (f" {item.dose_text}" if item.dose_text else "")
    return service.shorten(text, 70)


# --- timeline ------------------------------------------------------------------------------------
def _in_range(at: datetime, start: datetime | None, end: datetime | None) -> bool:
    at = service.as_utc(at)
    return not ((start and at < service.as_utc(start)) or (end and at >= service.as_utc(end)))


class EpisodeTimeline:
    module = MODULE

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"
    ) -> list[TimelineEvent]:
        events: list[TimelineEvent] = []
        for episode in session.scalars(select(Episode).where(Episode.person_id == person_id)):
            if not _in_range(episode.started_at, start, end):
                continue
            facts = service.episode_facts(session, episode)
            summary = t(
                "timeline.episode_summary",
                "de",
                readings=len(facts.readings),
                administrations=len(facts.administrations),
            )
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:episode:{episode.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="episode",
                    at=episode.started_at,
                    end=episode.ended_at,
                    title=episode.title,
                    summary=summary,
                    icon="thermometer",
                    ref=EntityRef(type="episode", id=episode.id, label=episode.title),
                    url=_episode_url(episode.id),
                    tags=["open"] if episode.ended_at is None else [],
                )
            )
        standalone = select(Administration).where(
            Administration.person_id == person_id, Administration.episode_id.is_(None)
        )
        for item in session.scalars(standalone):
            if not _in_range(item.at, start, end):
                continue
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:episode_administration:{item.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="administration",
                    at=item.at,
                    title=t("timeline.administration", lang, label=service.shorten(item.medication_label, 80)),
                    summary=item.dose_text,
                    icon="pill",
                    ref=EntityRef(type="episode_administration", id=item.id, label=item.medication_label),
                    url=_episode_url(None),
                )
            )
        return events


# --- Thea ----------------------------------------------------------------------------------------
def _pick_episode(ctx: ResolvedTheaContext, session: Session) -> Episode | None:
    assert ctx.person is not None
    candidates: list[str] = []
    if ctx.selection is not None and ctx.selection.type == "episode":
        candidates.append(ctx.selection.id)
    detail_ids = ctx.entity_ids("episode")
    if ctx.ctx.screen == "detail":
        candidates.extend(detail_ids)
    for episode_id in candidates:
        episode = session.get(Episode, episode_id)
        if episode is not None and episode.person_id == ctx.person.id:
            return episode
    active = service.active_episode(session, ctx.person.id)
    if active is not None:
        return active
    for episode_id in detail_ids:
        episode = session.get(Episode, episode_id)
        if episode is not None and episode.person_id == ctx.person.id:
            return episode
    return None


def _episode_source(episode: Episode, source_id: str = "Q1") -> TheaSource:
    ref = TheaEntityRef(type="episode", id=episode.id, label=service.episode_label(episode))
    return TheaSource(id=source_id, kind="entry", ref=ref)


def _reading_source(observation: Observation, lang: str, source_id: str) -> TheaSource:
    label = f"{t('fact.reading', lang)} {service.format_datetime(observation.effective_at, lang)}"
    return TheaSource(
        id=source_id, kind="observation", ref=TheaEntityRef(type="observation", id=observation.id, label=label)
    )


def _admin_source(item: Administration, source_id: str) -> TheaSource:
    ref = TheaEntityRef(type="episode_administration", id=item.id, label=service.shorten(item.medication_label, 80))
    return TheaSource(id=source_id, kind="entry", ref=ref)


class EpisodeThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        episode = _pick_episode(ctx, session)
        if episode is None:
            return []
        lang, now = ctx.lang, ctx.now or utcnow()
        facts = service.episode_facts(session, episode, now)
        title = service.shorten(episode.title, 60)
        count = len(facts.readings)
        out: list[TheaStatement] = []
        q1 = _episode_source(episode)
        if episode.ended_at is None:
            duration = service.format_duration(now - service.as_utc(episode.started_at), lang, dative=True)
            text = t(
                "thea.running_one" if count == 1 else "thea.running", lang, title=title, duration=duration, count=count
            )
        else:
            duration = service.format_duration(
                service.as_utc(episode.ended_at) - service.as_utc(episode.started_at), lang
            )
            text = t(
                "thea.ended_one" if count == 1 else "thea.ended",
                lang,
                title=title,
                start=format_date(episode.started_at, lang),
                end=format_date(episode.ended_at, lang),
                duration=duration,
                count=count,
            )
        out.append(
            TheaStatement(
                id=statement_id("fakt", MODULE, [episode.id, "status"], ctx.data_version),
                kind="fakt",
                text=text,
                sources=[q1],
                target=q1.ref,
            )
        )
        if facts.max_reading is not None and facts.max_reading.value_num is not None:
            q2 = _reading_source(facts.max_reading, lang, "Q2")
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [episode.id, facts.max_reading.id], ctx.data_version),
                    kind="fakt",
                    text=t(
                        "thea.max",
                        lang,
                        value=service.format_temperature(facts.max_reading.value_num, lang),
                        at=service.format_datetime(facts.max_reading.effective_at, lang),
                    ),
                    sources=[q2],
                    target=q2.ref,
                )
            )
        last = facts.last_administration
        if last is not None:
            q3 = _admin_source(last, "Q3")
            if episode.ended_at is None:
                text = t(
                    "thea.last_admin_ago",
                    lang,
                    what=_what(last),
                    ago=service.format_ago(now - service.as_utc(last.at), lang),
                )
            else:
                text = t("thea.last_admin_at", lang, what=_what(last), at=service.format_datetime(last.at, lang))
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [episode.id, last.id], ctx.data_version),
                    kind="fakt",
                    text=service.shorten(text, 200),
                    sources=[q3],
                    target=q3.ref,
                )
            )
        symptoms = service.episode_symptoms(session, episode.id)
        if symptoms:
            latest = symptoms[-1]
            ref = TheaEntityRef(
                type="episode_symptom", id=latest.id, label=symptom_label(latest.symptom, latest.label, lang)
            )
            q4 = TheaSource(id="Q4", kind="entry", ref=ref)
            text = t(
                "thea.symptoms",
                lang,
                count=len(symptoms),
                symptom=service.shorten(ref.label, 50),
                at=service.format_datetime(latest.at, lang),
            )
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [episode.id, latest.id, "symptoms"], ctx.data_version),
                    kind="fakt",
                    text=service.shorten(text, 200),
                    sources=[q4],
                    target=q4.ref,
                )
            )
        out.append(
            TheaStatement(
                id=statement_id("hinweis", MODULE, ["worry"], 0),
                kind="hinweis",
                text=t("thea.worry", lang),
            )
        )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        episode = _pick_episode(ctx, session)
        if episode is None:
            return []
        lang, now = ctx.lang, ctx.now or utcnow()
        facts = service.episode_facts(session, episode, now)
        out: list[TheaFact] = []

        def next_id() -> str:
            return f"Q{len(out) + 1}"

        status = t("fact.running" if episode.ended_at is None else "fact.ended", lang)
        source = _episode_source(episode, next_id())
        out.append(
            TheaFact(
                id=source.id,
                label=t("fact.episode", lang),
                value=f"{episode.title} ({status})",
                at=episode.started_at,
                source=source,
            )
        )
        for observation in facts.readings[-40:]:
            if observation.value_num is None:
                continue
            source = _reading_source(observation, lang, next_id())
            out.append(
                TheaFact(
                    id=source.id,
                    label=t("fact.reading", lang),
                    value=service.format_temperature(observation.value_num, lang),
                    unit="°C",
                    at=observation.effective_at,
                    source=source,
                )
            )
        for item in facts.administrations[-20:]:
            source = _admin_source(item, next_id())
            out.append(
                TheaFact(
                    id=source.id,
                    label=f"{t('fact.administration', lang)} {item.medication_label}",
                    value=item.dose_text or "",
                    at=item.at,
                    source=source,
                )
            )
        for symptom in service.episode_symptoms(session, episode.id)[-20:]:
            ref = TheaEntityRef(
                type="episode_symptom", id=symptom.id, label=symptom_label(symptom.symptom, symptom.label, lang)
            )
            source = TheaSource(id=next_id(), kind="entry", ref=ref)
            value = ref.label if symptom.intensity is None else f"{ref.label} ({symptom.intensity}/3)"
            out.append(TheaFact(id=source.id, label=t("fact.symptom", lang), value=value, at=symptom.at, source=source))
        return out


# --- export / search / summary -------------------------------------------------------------------
episodes_export = ModelExportProvider(module=MODULE, models=[Episode, Symptom, Administration])


class EpisodeSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{query}%"
        hits: list[SearchHit] = []
        episodes = select(Episode).where(or_(Episode.title.ilike(pattern), Episode.notes.ilike(pattern)))
        if person_id:
            episodes = episodes.where(Episode.person_id == person_id)
        for episode in session.scalars(episodes.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="episode",
                    id=episode.id,
                    person_id=episode.person_id,
                    title=episode.title,
                    at=episode.started_at,
                    url=_episode_url(episode.id),
                    score=0.6,
                )
            )
        admins = select(Administration).where(Administration.medication_label.ilike(pattern))
        if person_id:
            admins = admins.where(Administration.person_id == person_id)
        for item in session.scalars(admins.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="episode_administration",
                    id=item.id,
                    person_id=item.person_id,
                    title=item.medication_label,
                    at=item.at,
                    url=_episode_url(item.episode_id),
                    score=0.4,
                )
            )
        needle = query.casefold()
        slugs = [slug for slug, names in SYMPTOMS.items() if any(needle in name.casefold() for name in names.values())]
        symptoms = select(Symptom).where(or_(Symptom.label.ilike(pattern), Symptom.symptom.in_(slugs)))
        if person_id:
            symptoms = symptoms.where(Symptom.person_id == person_id)
        for symptom in session.scalars(symptoms.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="episode_symptom",
                    id=symptom.id,
                    person_id=symptom.person_id,
                    title=symptom_label(symptom.symptom, symptom.label),
                    at=symptom.at,
                    url=_episode_url(symptom.episode_id),
                    score=0.3,
                )
            )
        return hits


class EpisodeSummary:
    """Doctor visit only: the current or a recently ended episode, as facts."""

    module = MODULE

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        now = datetime.now(UTC)
        episode = service.current_or_recent_episode(session, person_id, now)
        if episode is None:
            return []
        lang = "de"
        facts = service.episode_facts(session, episode, now)
        ref = EntityRef(type="episode", id=episode.id, label=episode.title)
        if episode.ended_at is None:
            detail = t(
                "summary.since",
                lang,
                start=service.format_datetime(episode.started_at, lang),
                duration=service.format_duration(now - service.as_utc(episode.started_at), lang),
            )
        else:
            detail = t(
                "summary.range",
                lang,
                start=service.format_datetime(episode.started_at, lang),
                end=service.format_datetime(episode.ended_at, lang),
                duration=service.format_duration(
                    service.as_utc(episode.ended_at) - service.as_utc(episode.started_at), lang
                ),
            )
        items = [
            SummaryItem(
                label=t("summary.episode", lang),
                label_key="episodes:summary.episode",
                value=episode.title,
                detail=detail,
                source_ref=ref,
            )
        ]
        max_detail = None
        if facts.max_reading is not None and facts.max_reading.value_num is not None:
            max_detail = t(
                "summary.max",
                lang,
                value=service.format_temperature(facts.max_reading.value_num, lang),
                at=service.format_datetime(facts.max_reading.effective_at, lang),
            )
        items.append(
            SummaryItem(
                label=t("summary.readings", lang),
                label_key="episodes:summary.readings",
                value=str(len(facts.readings)),
                detail=max_detail,
                source_ref=ref,
            )
        )
        symptoms = service.episode_symptoms(session, episode.id)
        if symptoms:
            names = list(dict.fromkeys(symptom_label(s.symptom, s.label, lang) for s in symptoms))
            items.append(
                SummaryItem(
                    label=t("summary.symptoms", lang),
                    label_key="episodes:summary.symptoms",
                    value=service.shorten(", ".join(names), 300),
                    source_ref=ref,
                )
            )
        if facts.administrations:
            last = facts.administrations[-1]
            items.append(
                SummaryItem(
                    label=t("summary.administrations", lang),
                    label_key="episodes:summary.administrations",
                    value=str(len(facts.administrations)),
                    detail=t("summary.last_admin", lang, what=_what(last), at=service.format_datetime(last.at, lang)),
                    source_ref=EntityRef(type="episode_administration", id=last.id, label=last.medication_label),
                )
            )
        return [
            SummarySection(
                key="episodes",
                title_key="episodes:summary.title",
                title=t("summary.title", lang),
                module=MODULE,
                order=60,
                items=items,
            )
        ]
