"""Fictional demo data for "Familie Beispiel" (called by ``app seed-demo``, agent H).

* ``paul`` (toddler): a fever episode that started two days before ``today`` and is still running, with
  temperature readings, symptoms and administrations (record text only, no dosing information)
* ``lina``: an older, closed cold episode

Purely fictional values. Does not commit.
"""

from __future__ import annotations

import datetime as dt
from datetime import timedelta

from sqlalchemy.orm import Session

from app.db import utcnow
from app.i18n import DISPLAY_TZ
from app.modules.episodes import service
from app.modules.episodes.models import Administration, Episode, Symptom

_PAUL_TEMPERATURES = [38.2, 38.9, 39.4, 38.6, 38.1, 38.8, 39.1, 38.4, 37.9, 38.3, 37.8, 37.5]


def _local(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=DISPLAY_TZ).astimezone(dt.UTC)


def _seed_paul(session: Session, person_id: str, today: dt.date) -> None:
    start = _local(today - timedelta(days=2), 17, 30)
    now = utcnow()
    episode = Episode(
        person_id=person_id,
        title="Fieber",
        started_at=start,
        notes="Kita meldete erhöhte Temperatur (Demo).",
    )
    session.add(episode)
    session.flush()
    has_code = service.temperature_code(session) is not None
    at = start
    sites = ["ear", "ear", "rectal", "ear"]
    for index, value in enumerate(_PAUL_TEMPERATURES):
        if at > now:
            break
        if has_code:
            service.record_temperature(session, episode, value=value, at=at, site=sites[index % len(sites)])
        at = at + timedelta(hours=4 + (index % 3))
    symptoms = [
        (start, "fever", None, 2),
        (start + timedelta(hours=1), "appetite_loss", None, 1),
        (start + timedelta(hours=16), "runny_nose", None, 2),
        (start + timedelta(hours=20), "cough", None, 1),
        (start + timedelta(hours=30), "other", "Quengelig, schläft viel", 1),
    ]
    for when, slug, label, intensity in symptoms:
        if when <= now:
            session.add(
                Symptom(
                    person_id=person_id,
                    episode_id=episode.id,
                    at=service.to_seconds(when),
                    symptom=slug,
                    label=label,
                    intensity=intensity,
                )
            )
    for offset in (timedelta(hours=1), timedelta(hours=11), timedelta(hours=26)):
        when = start + offset
        if when <= now:
            session.add(
                Administration(
                    person_id=person_id,
                    episode_id=episode.id,
                    at=service.to_seconds(when),
                    medication_label="Fiebersaft (Beispiel)",
                    dose_text="1 Messlöffel",
                    note="Demo-Eintrag",
                )
            )


def _seed_lina(session: Session, person_id: str, today: dt.date) -> None:
    start = _local(today - timedelta(days=41), 7, 15)
    end = _local(today - timedelta(days=36), 19, 0)
    episode = Episode(person_id=person_id, title="Erkältung", started_at=start, ended_at=end)
    session.add(episode)
    session.flush()
    if service.temperature_code(session) is not None:
        for hours, value in ((0, 37.9), (10, 38.3), (26, 37.6), (50, 37.1)):
            service.record_temperature(session, episode, value=value, at=start + timedelta(hours=hours), site="oral")
    for hours, slug, intensity in ((0, "sore_throat", 2), (2, "headache", 1), (24, "cough", 2), (72, "cough", 1)):
        session.add(
            Symptom(
                person_id=person_id,
                episode_id=episode.id,
                at=service.to_seconds(start + timedelta(hours=hours)),
                symptom=slug,
                intensity=intensity,
            )
        )
    session.add(
        Administration(
            person_id=person_id,
            episode_id=episode.id,
            at=service.to_seconds(start + timedelta(hours=11)),
            medication_label="Halstabletten (Beispiel)",
            dose_text="1 Tablette",
        )
    )


def seed_demo(session: Session, persons: dict[str, str], today: dt.date) -> None:
    """Create fictional demo episodes. Missing person keys are skipped. Does not commit."""
    if "paul" in persons:
        _seed_paul(session, persons["paul"], today)
    if "lina" in persons:
        _seed_lina(session, persons["lina"], today)
    session.flush()
