"""Router, mounted at ``/api/v1/episodes``.

Static paths (``/active``, ``/symptom-catalog``, ``/symptoms``, ``/administrations``) are declared before
``/{episode_id}`` so they are never shadowed. Administrations are a record only - nothing here computes a
next dose, an interval or a suggestion.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.observations.models import Observation
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import bad_request, not_found
from app.modules.episodes import service
from app.modules.episodes.models import Administration, Episode, Symptom
from app.modules.episodes.schemas import (
    AdministrationCreate,
    AdministrationRead,
    AdministrationUpdate,
    EpisodeCreate,
    EpisodeDetail,
    EpisodeRead,
    EpisodeStats,
    EpisodeStatus,
    EpisodeUpdate,
    SymptomCatalogItem,
    SymptomCreate,
    SymptomRead,
    SymptomUpdate,
    TemperatureCreate,
    TemperatureReading,
)
from app.modules.episodes.symptoms import SYMPTOMS, symptom_label
from app.plugins import Registry
from app.schemas import Page

router = APIRouter()


# --- helpers -------------------------------------------------------------------------------------
def _episode(session: Session, user: User, episode_id: str, *, write: bool = False) -> Episode:
    episode = session.get(Episode, episode_id)
    if episode is None:
        raise not_found("episode")
    require_person_access(session, user, episode.person_id, write=write)
    return episode


def _symptom(session: Session, user: User, symptom_id: str, *, write: bool = False) -> Symptom:
    symptom = session.get(Symptom, symptom_id)
    if symptom is None:
        raise not_found("symptom")
    require_person_access(session, user, symptom.person_id, write=write)
    return symptom


def _administration(session: Session, user: User, administration_id: str, *, write: bool = False) -> Administration:
    administration = session.get(Administration, administration_id)
    if administration is None:
        raise not_found("administration")
    require_person_access(session, user, administration.person_id, write=write)
    return administration


def _episode_for_person(session: Session, episode_id: str | None, person_id: str) -> Episode | None:
    if episode_id is None:
        return None
    episode = session.get(Episode, episode_id)
    if episode is None or episode.person_id != person_id:
        raise bad_request("episode_mismatch", "Episode does not exist for this person")
    return episode


def _stats(session: Session, episode: Episode) -> EpisodeStats:
    facts = service.episode_facts(session, episode)
    return EpisodeStats(
        reading_count=len(facts.readings),
        max_temperature=facts.max_reading.value_num if facts.max_reading else None,
        max_temperature_at=facts.max_reading.effective_at if facts.max_reading else None,
        symptom_count=facts.symptom_count,
        administration_count=len(facts.administrations),
        last_administration_at=facts.last_administration.at if facts.last_administration else None,
    )


def _episode_read(session: Session, episode: Episode) -> EpisodeRead:
    return EpisodeRead(
        id=episode.id,
        person_id=episode.person_id,
        title=episode.title,
        started_at=episode.started_at,
        ended_at=episode.ended_at,
        notes=episode.notes,
        status="open" if episode.ended_at is None else "closed",
        stats=_stats(session, episode),
        created_at=episode.created_at,
        updated_at=episode.updated_at,
    )


def _symptom_read(symptom: Symptom) -> SymptomRead:
    return SymptomRead(
        id=symptom.id,
        person_id=symptom.person_id,
        episode_id=symptom.episode_id,
        at=symptom.at,
        symptom=symptom.symptom,
        label=symptom.label,
        display=symptom_label(symptom.symptom, symptom.label),
        intensity=symptom.intensity,
        note=symptom.note,
        created_at=symptom.created_at,
    )


def _administration_read(session: Session, registry: Registry, item: Administration) -> AdministrationRead:
    ref_label = ref_url = None
    if item.ref_type and item.ref_id:
        resolved = registry.resolve_entity(session, item.ref_type, item.ref_id)
        if resolved is not None and resolved.person_id in (None, item.person_id):
            ref_label, ref_url = resolved.label or None, resolved.url
    return AdministrationRead(
        id=item.id,
        person_id=item.person_id,
        episode_id=item.episode_id,
        at=item.at,
        medication_label=item.medication_label,
        dose_text=item.dose_text,
        ref_type=item.ref_type,
        ref_id=item.ref_id,
        ref_label=ref_label,
        ref_url=ref_url,
        note=item.note,
        created_at=item.created_at,
    )


def _reading(observation: Observation, linked: set[str]) -> TemperatureReading:
    context = service.observation_context(observation)
    return TemperatureReading(
        id=observation.id,
        value=float(observation.value_num or 0.0),
        unit=observation.unit or "Cel",
        at=observation.effective_at,
        site=context.get("site"),
        note=observation.note,
        source=observation.source,
        linked=observation.id in linked,
    )


def _check_ref(session: Session, registry: Registry, ref_type: str | None, ref_id: str | None, person_id: str) -> None:
    if ref_type is None or ref_id is None:
        return
    resolved = registry.resolve_entity(session, ref_type, ref_id)
    if resolved is None:
        raise bad_request("unknown_reference", "Referenced entity not found")
    if resolved.person_id is not None and resolved.person_id != person_id:
        raise bad_request("cross_person_reference", "Referenced entity belongs to another person")


# --- static routes -------------------------------------------------------------------------------
@router.get("/symptom-catalog", response_model=list[SymptomCatalogItem])
def symptom_catalog(_user: CurrentUser) -> list[SymptomCatalogItem]:
    return [SymptomCatalogItem(id=key, names=dict(names)) for key, names in SYMPTOMS.items()]


@router.get("/active", response_model=EpisodeRead | None)
def get_active(person: ReadablePerson, session: SessionDep) -> EpisodeRead | None:
    episode = service.active_episode(session, person.id)
    return _episode_read(session, episode) if episode else None


@router.get("/symptoms", response_model=Page[SymptomRead])
def list_symptoms(
    person: ReadablePerson,
    session: SessionDep,
    episode_id: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
) -> Page[SymptomRead]:
    query = select(Symptom).where(Symptom.person_id == person.id)
    if episode_id:
        query = query.where(Symptom.episode_id == episode_id)
    rows = list(session.scalars(query.order_by(Symptom.at.desc()).limit(limit)))
    return Page(items=[_symptom_read(s) for s in rows], total=len(rows))


@router.post("/symptoms", response_model=SymptomRead, status_code=status.HTTP_201_CREATED)
def create_symptom(body: SymptomCreate, user: CurrentUser, session: SessionDep) -> SymptomRead:
    require_person_access(session, user, body.person_id, write=True)
    episode = _episode_for_person(session, body.episode_id, body.person_id)
    symptom = Symptom(
        person_id=body.person_id,
        episode_id=episode.id if episode else None,
        at=service.to_seconds(body.at),
        symptom=body.symptom,
        label=(body.label or "").strip() or None,
        intensity=body.intensity,
        note=body.note,
        created_by=user.id,
    )
    session.add(symptom)
    session.commit()
    return _symptom_read(symptom)


@router.patch("/symptoms/{symptom_id}", response_model=SymptomRead)
def update_symptom(symptom_id: str, body: SymptomUpdate, user: CurrentUser, session: SessionDep) -> SymptomRead:
    symptom = _symptom(session, user, symptom_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if "at" in changes:
        if changes["at"] is None:
            changes.pop("at")
        else:
            changes["at"] = service.to_seconds(changes["at"])
    if changes.get("symptom") is None:
        changes.pop("symptom", None)
    if "label" in changes:
        changes["label"] = (changes["label"] or "").strip() or None
    for key, value in changes.items():
        setattr(symptom, key, value)
    if symptom.symptom == "other" and not symptom.label:
        raise bad_request("label_required", "label is required for symptom 'other'")
    session.commit()
    return _symptom_read(symptom)


@router.delete("/symptoms/{symptom_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_symptom(symptom_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_symptom(session, user, symptom_id, write=True))
    session.commit()


@router.get("/administrations", response_model=Page[AdministrationRead])
def list_administrations(
    person: ReadablePerson,
    session: SessionDep,
    registry: RegistryDep,
    episode_id: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
) -> Page[AdministrationRead]:
    query = select(Administration).where(Administration.person_id == person.id)
    if episode_id:
        query = query.where(Administration.episode_id == episode_id)
    rows = list(session.scalars(query.order_by(Administration.at.desc()).limit(limit)))
    return Page(items=[_administration_read(session, registry, a) for a in rows], total=len(rows))


@router.post("/administrations", response_model=AdministrationRead, status_code=status.HTTP_201_CREATED)
def create_administration(
    body: AdministrationCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> AdministrationRead:
    require_person_access(session, user, body.person_id, write=True)
    episode = _episode_for_person(session, body.episode_id, body.person_id)
    _check_ref(session, registry, body.ref_type, body.ref_id, body.person_id)
    item = Administration(
        person_id=body.person_id,
        episode_id=episode.id if episode else None,
        at=service.to_seconds(body.at),
        medication_label=body.medication_label.strip(),
        dose_text=body.dose_text if body.dose_text else None,  # exactly as entered
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        note=body.note,
        created_by=user.id,
    )
    session.add(item)
    session.commit()
    return _administration_read(session, registry, item)


@router.patch("/administrations/{administration_id}", response_model=AdministrationRead)
def update_administration(
    administration_id: str,
    body: AdministrationUpdate,
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
) -> AdministrationRead:
    item = _administration(session, user, administration_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if "at" in changes:
        if changes["at"] is None:
            changes.pop("at")
        else:
            changes["at"] = service.to_seconds(changes["at"])
    if "medication_label" in changes:
        if not changes["medication_label"]:
            changes.pop("medication_label")
        else:
            changes["medication_label"] = changes["medication_label"].strip()
    if "dose_text" in changes and not changes["dose_text"]:
        changes["dose_text"] = None
    for key, value in changes.items():
        setattr(item, key, value)
    session.commit()
    return _administration_read(session, registry, item)


@router.delete("/administrations/{administration_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_administration(administration_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_administration(session, user, administration_id, write=True))
    session.commit()


# --- episodes ------------------------------------------------------------------------------------
@router.get("", response_model=Page[EpisodeRead])
def list_episodes(
    person: ReadablePerson,
    session: SessionDep,
    status_: EpisodeStatus | None = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[EpisodeRead]:
    query = select(Episode).where(Episode.person_id == person.id)
    if status_ == "open":
        query = query.where(Episode.ended_at.is_(None))
    elif status_ == "closed":
        query = query.where(Episode.ended_at.is_not(None))
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Episode.started_at.desc()).limit(limit).offset(offset))
    return Page(items=[_episode_read(session, e) for e in rows], total=total)


@router.post("", response_model=EpisodeRead, status_code=status.HTTP_201_CREATED)
def create_episode(body: EpisodeCreate, user: CurrentUser, session: SessionDep) -> EpisodeRead:
    require_person_access(session, user, body.person_id, write=True)
    episode = Episode(
        person_id=body.person_id,
        title=body.title.strip(),
        started_at=service.to_seconds(body.started_at),
        ended_at=service.to_seconds(body.ended_at) if body.ended_at else None,
        notes=body.notes,
        created_by=user.id,
    )
    session.add(episode)
    session.commit()
    return _episode_read(session, episode)


@router.get("/{episode_id}", response_model=EpisodeRead)
def get_episode(episode_id: str, user: CurrentUser, session: SessionDep) -> EpisodeRead:
    return _episode_read(session, _episode(session, user, episode_id))


@router.patch("/{episode_id}", response_model=EpisodeRead)
def update_episode(episode_id: str, body: EpisodeUpdate, user: CurrentUser, session: SessionDep) -> EpisodeRead:
    episode = _episode(session, user, episode_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if "title" in changes:
        if not changes["title"]:
            changes.pop("title")
        else:
            changes["title"] = changes["title"].strip()
    if "started_at" in changes:
        if changes["started_at"] is None:
            changes.pop("started_at")
        else:
            changes["started_at"] = service.to_seconds(changes["started_at"])
    if changes.get("ended_at") is not None:
        changes["ended_at"] = service.to_seconds(changes["ended_at"])
    for key, value in changes.items():
        setattr(episode, key, value)
    if episode.ended_at is not None and service.as_utc(episode.ended_at) < service.as_utc(episode.started_at):
        raise bad_request("invalid_range", "ended_at must not be before started_at")
    session.commit()
    return _episode_read(session, episode)


@router.delete("/{episode_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_episode(episode_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Deletes the episode and its symptoms. Temperature observations stay (vital data); their links go.
    Administrations stay as standalone records."""
    episode = _episode(session, user, episode_id, write=True)
    service.delete_episode_links(session, episode.id)
    for symptom in service.episode_symptoms(session, episode.id):
        session.delete(symptom)
    for administration in service.episode_administrations(session, episode.id):
        administration.episode_id = None
    session.delete(episode)
    session.commit()


@router.get("/{episode_id}/detail", response_model=EpisodeDetail)
def get_detail(episode_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> EpisodeDetail:
    episode = _episode(session, user, episode_id)
    facts = service.episode_facts(session, episode)
    linked = service.linked_observation_ids(session, episode.id)
    code = service.temperature_code(session)
    administrations = [_administration_read(session, registry, a) for a in facts.administrations]
    return EpisodeDetail(
        episode=_episode_read(session, episode),
        readings=[_reading(o, linked) for o in facts.readings],
        symptoms=[_symptom_read(s) for s in service.episode_symptoms(session, episode.id)],
        administrations=administrations,
        last_administration=administrations[-1] if administrations else None,
        max_reading=_reading(facts.max_reading, linked) if facts.max_reading else None,
        temperature_plausible_min=code.plausible_min if code else None,
        temperature_plausible_max=code.plausible_max if code else None,
    )


@router.post("/{episode_id}/temperatures", response_model=TemperatureReading, status_code=status.HTTP_201_CREATED)
def create_temperature(
    episode_id: str, body: TemperatureCreate, user: CurrentUser, session: SessionDep
) -> TemperatureReading:
    episode = _episode(session, user, episode_id, write=True)
    observation = service.record_temperature(
        session, episode, value=body.value, at=body.at, site=body.site, note=body.note, created_by=user.id
    )
    session.commit()
    return _reading(observation, {observation.id})


@router.delete("/{episode_id}/temperatures/{observation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_temperature(episode_id: str, observation_id: str, user: CurrentUser, session: SessionDep) -> None:
    episode = _episode(session, user, episode_id, write=True)
    service.delete_reading(session, episode, observation_id)
    session.commit()
