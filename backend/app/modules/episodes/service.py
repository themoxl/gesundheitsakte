"""Read/write helpers shared by the API, the providers and the demo seeding.

* ``curve_observations`` - fever curve: all verified ``body_temperature`` observations of the person inside
  the episode window ``[started_at, ended_at or now]`` plus readings explicitly linked to the episode
* ``record_temperature`` - writes a core observation (+ link ``observation -> episode``); typo guard via the
  catalog ``plausible`` range (not a clinical threshold)
* ``format_duration`` / ``format_ago`` - "2 Tagen 6 Stunden", "4 h 10 min" (facts only, never a next dose)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.observations.models import Observation, ObservationCode
from app.core.observations.service import upsert_observation
from app.db import utcnow
from app.errors import ApiError, bad_request
from app.i18n import DISPLAY_TZ, format_date, format_number, normalize_lang
from app.modules.episodes.models import Administration, Episode, Symptom

TEMPERATURE_CODE = "body_temperature"
READING_RELATION = "episode_reading"
RECENT_DAYS = 14  # summary: episodes ended within this many days count as "recent"


def to_seconds(value: datetime) -> datetime:
    """Aware UTC datetime truncated to whole seconds (naive input is treated as UTC)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# --- fever curve ---------------------------------------------------------------------------------
def linked_observation_ids(session: Session, episode_id: str) -> set[str]:
    return set(
        session.scalars(
            select(Link.from_id).where(
                Link.from_type == "observation",
                Link.to_type == "episode",
                Link.to_id == episode_id,
                Link.relation == READING_RELATION,
            )
        )
    )


def curve_observations(session: Session, episode: Episode, now: datetime | None = None) -> list[Observation]:
    """Verified temperature observations of the episode, oldest first."""
    end = as_utc(episode.ended_at) if episode.ended_at else as_utc(now or utcnow())
    linked = linked_observation_ids(session, episode.id)
    window = and_(Observation.effective_at >= as_utc(episode.started_at), Observation.effective_at <= end)
    condition = or_(window, Observation.id.in_(linked)) if linked else window
    query = (
        select(Observation)
        .where(
            Observation.person_id == episode.person_id,
            Observation.code == TEMPERATURE_CODE,
            Observation.verified_at.is_not(None),
            Observation.value_num.is_not(None),
            condition,
        )
        .order_by(Observation.effective_at)
    )
    return list(session.scalars(query))


def temperature_code(session: Session) -> ObservationCode | None:
    return session.get(ObservationCode, TEMPERATURE_CODE)


def check_plausible(code: ObservationCode, value: float) -> None:
    low, high = code.plausible_min, code.plausible_max
    if (low is not None and value < low) or (high is not None and value > high):
        raise bad_request("implausible_value", "Value outside the catalog plausibility range (typo guard)")


def record_temperature(
    session: Session,
    episode: Episode,
    *,
    value: float,
    at: datetime,
    site: str | None = None,
    note: str | None = None,
    created_by: str | None = None,
    source: str = "manual",
) -> Observation:
    """Write a temperature reading as core observation and link it to the episode. Caller commits."""
    code = temperature_code(session)
    if code is None:
        raise bad_request("unknown_code", "Observation code body_temperature is not in the catalog")
    check_plausible(code, value)
    observation, _created = upsert_observation(
        session,
        {
            "person_id": episode.person_id,
            "category": "vital-signs",
            "code": TEMPERATURE_CODE,
            "value_num": value,
            "unit": code.canonical_unit or "Cel",
            "effective_at": to_seconds(at),
            "context_json": {"episode_id": episode.id, "site": site},
            "note": note,
            "source": source,
            "verified_at": utcnow(),
            "created_by": created_by,
        },
    )
    create_link(
        session,
        from_type="observation",
        from_id=observation.id,
        to_type="episode",
        to_id=episode.id,
        relation=READING_RELATION,
        person_id=episode.person_id,
        created_by=created_by,
    )
    return observation


def delete_reading(session: Session, episode: Episode, observation_id: str) -> None:
    if observation_id not in linked_observation_ids(session, episode.id):
        raise ApiError(409, "not_episode_reading", "Only readings recorded in this episode can be deleted here")
    observation = session.get(Observation, observation_id)
    session.execute(delete(Link).where(Link.from_type == "observation", Link.from_id == observation_id))
    if observation is not None and observation.person_id == episode.person_id:
        session.delete(observation)


def delete_episode_links(session: Session, episode_id: str) -> None:
    session.execute(delete(Link).where(Link.to_type == "episode", Link.to_id == episode_id))


# --- queries ------------------------------------------------------------------------------------
def episode_symptoms(session: Session, episode_id: str) -> list[Symptom]:
    return list(session.scalars(select(Symptom).where(Symptom.episode_id == episode_id).order_by(Symptom.at)))


def episode_administrations(session: Session, episode_id: str) -> list[Administration]:
    query = select(Administration).where(Administration.episode_id == episode_id).order_by(Administration.at)
    return list(session.scalars(query))


def active_episode(session: Session, person_id: str) -> Episode | None:
    query = (
        select(Episode)
        .where(Episode.person_id == person_id, Episode.ended_at.is_(None))
        .order_by(Episode.started_at.desc())
        .limit(1)
    )
    return session.scalar(query)


def current_or_recent_episode(session: Session, person_id: str, now: datetime) -> Episode | None:
    """Open episode, else the most recent one that ended within ``RECENT_DAYS``."""
    episode = active_episode(session, person_id)
    if episode is not None:
        return episode
    query = (
        select(Episode)
        .where(Episode.person_id == person_id, Episode.ended_at >= now - timedelta(days=RECENT_DAYS))
        .order_by(Episode.ended_at.desc())
        .limit(1)
    )
    return session.scalar(query)


def count_symptoms(session: Session, episode_id: str) -> int:
    return session.scalar(select(func.count()).select_from(Symptom).where(Symptom.episode_id == episode_id)) or 0


@dataclass
class EpisodeFacts:
    readings: list[Observation]
    max_reading: Observation | None
    administrations: list[Administration]
    last_administration: Administration | None
    symptom_count: int


def episode_facts(session: Session, episode: Episode, now: datetime | None = None) -> EpisodeFacts:
    readings = curve_observations(session, episode, now)
    max_reading = max(readings, key=lambda o: (o.value_num or 0.0, o.effective_at)) if readings else None
    administrations = episode_administrations(session, episode.id)
    return EpisodeFacts(
        readings=readings,
        max_reading=max_reading,
        administrations=administrations,
        last_administration=administrations[-1] if administrations else None,
        symptom_count=count_symptoms(session, episode.id),
    )


# --- formatting (facts only) ---------------------------------------------------------------------
_UNITS: dict[str, dict[str, tuple[str, str]]] = {
    # lang -> unit -> (singular, plural); German dative ("seit 2 Tagen") vs nominative ("2 Tage")
    "de_dat": {"d": ("Tag", "Tagen"), "h": ("Stunde", "Stunden"), "m": ("Minute", "Minuten")},
    "de_nom": {"d": ("Tag", "Tage"), "h": ("Stunde", "Stunden"), "m": ("Minute", "Minuten")},
    "en": {"d": ("day", "days"), "h": ("hour", "hours"), "m": ("minute", "minutes")},
}


def _part(count: int, unit: str, table: dict[str, tuple[str, str]]) -> str:
    singular, plural = table[unit]
    return f"{count} {singular if count == 1 else plural}"


def format_duration(delta: timedelta, lang: str | None = "de", *, dative: bool = False) -> str:
    """``2 Tagen 6 Stunden`` (de, dative) / ``2 Tage 6 Stunden`` / ``2 days 6 hours``."""
    lang = normalize_lang(lang)
    table = _UNITS["en"] if lang == "en" else _UNITS["de_dat" if dative else "de_nom"]
    total_minutes = max(0, int(delta.total_seconds() // 60))
    days, rest = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return _part(days, "d", table) + (f" {_part(hours, 'h', table)}" if hours else "")
    if hours:
        return _part(hours, "h", table) + (f" {_part(minutes, 'm', table)}" if minutes else "")
    return _part(minutes, "m", table)


def format_ago(delta: timedelta, lang: str | None = "de") -> str:
    """Elapsed time since a past event: ``4 h 10 min``; from one day on the long dative form."""
    total_minutes = max(0, int(delta.total_seconds() // 60))
    if total_minutes >= 24 * 60:
        return format_duration(delta, lang, dative=True)
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{minutes} min" if minutes else "< 1 min"


def format_datetime(value: datetime, lang: str | None = "de") -> str:
    local = as_utc(value).astimezone(DISPLAY_TZ)
    return f"{format_date(local.date(), lang)} {local:%H:%M}"


def format_temperature(value: float, lang: str | None = "de") -> str:
    return format_number(round(value, 1), lang, decimals=1)


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def episode_label(episode: Episode) -> str:
    return shorten(episode.title, 80)


def observation_context(observation: Observation) -> dict[str, Any]:
    return observation.context_json or {}
