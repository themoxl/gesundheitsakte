from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, require_person_access
from app.core.auth.models import User
from app.core.observations import service
from app.core.observations.models import Observation, ObservationCode
from app.core.observations.schemas import (
    AliasCreate,
    Category,
    ObservationCodeRead,
    ObservationCreate,
    ObservationRead,
    ObservationSeries,
    ObservationUpdate,
)
from app.db import SessionDep, utcnow
from app.errors import bad_request, not_found
from app.i18n import DISPLAY_TZ
from app.schemas import Page

router = APIRouter()


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=DISPLAY_TZ)


def _get(session: Session, user: User, observation_id: str, *, write: bool) -> Observation:
    observation = session.get(Observation, observation_id)
    if observation is None:
        raise not_found("observation")
    require_person_access(session, user, observation.person_id, write=write)
    return observation


# --- codes -----------------------------------------------------------------------------------
@router.get("/codes", response_model=Page[ObservationCodeRead])
def list_codes(
    _user: CurrentUser,
    session: SessionDep,
    category: Category | None = None,
    panel: str | None = None,
    q: str | None = None,
    limit: int = Query(1000, ge=1, le=5000),
) -> Page[ObservationCodeRead]:
    query = select(ObservationCode)
    if category:
        query = query.where(ObservationCode.category == category)
    if panel:
        query = query.where(ObservationCode.panel == panel)
    if q:
        query = query.where(or_(ObservationCode.id.ilike(f"%{q}%"), ObservationCode.loinc == q))
    rows = list(session.scalars(query.order_by(ObservationCode.sort_order, ObservationCode.id).limit(limit)))
    return Page(items=[ObservationCodeRead.model_validate(c) for c in rows], total=len(rows))


@router.get("/codes/{code_id}", response_model=ObservationCodeRead)
def get_code(code_id: str, _user: CurrentUser, session: SessionDep) -> ObservationCodeRead:
    code = session.get(ObservationCode, code_id)
    if code is None:
        raise not_found("code")
    return ObservationCodeRead.model_validate(code)


@router.post("/codes/{code_id}/aliases", status_code=status.HTTP_204_NO_CONTENT)
def add_alias(code_id: str, body: AliasCreate, _user: CurrentUser, session: SessionDep) -> None:
    if session.get(ObservationCode, code_id) is None:
        raise not_found("code")
    service.add_user_alias(session, code_id, body.alias, body.lang)
    session.commit()


# --- observations ----------------------------------------------------------------------------
@router.get("", response_model=Page[ObservationRead])
def list_observations(
    person: ReadablePerson,
    session: SessionDep,
    category: Category | None = None,
    code: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    verified_only: bool = False,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[ObservationRead]:
    query = select(Observation).where(Observation.person_id == person.id)
    if category:
        query = query.where(Observation.category == category)
    if code:
        query = query.where(Observation.code == code)
    if date_from:
        query = query.where(Observation.effective_at >= _day_start(date_from))
    if date_to:
        query = query.where(Observation.effective_at < _day_start(date_to + timedelta(days=1)))
    if verified_only:
        query = query.where(Observation.verified_at.is_not(None))
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Observation.effective_at.desc()).limit(limit).offset(offset))
    return Page(items=[ObservationRead.model_validate(o) for o in rows], total=total)


@router.get("/series", response_model=ObservationSeries)
def series(
    person: ReadablePerson,
    session: SessionDep,
    code: str,
    date_from: date | None = None,
    date_to: date | None = None,
    verified_only: bool = True,
) -> ObservationSeries:
    """All values of one code for one person, oldest first (charts)."""
    code_row = session.get(ObservationCode, code)
    if code_row is None:
        raise not_found("code")
    query = select(Observation).where(Observation.person_id == person.id, Observation.code == code)
    if date_from:
        query = query.where(Observation.effective_at >= _day_start(date_from))
    if date_to:
        query = query.where(Observation.effective_at < _day_start(date_to + timedelta(days=1)))
    if verified_only:
        query = query.where(Observation.verified_at.is_not(None))
    points = [ObservationRead.model_validate(o) for o in session.scalars(query.order_by(Observation.effective_at))]
    return ObservationSeries(code=ObservationCodeRead.model_validate(code_row), points=points)


@router.post("", response_model=ObservationRead, status_code=status.HTTP_201_CREATED)
def create_observation(body: ObservationCreate, user: CurrentUser, session: SessionDep) -> ObservationRead:
    require_person_access(session, user, body.person_id, write=True)
    code = session.get(ObservationCode, body.code)
    if code is None:
        raise bad_request("unknown_code", "Unknown observation code")
    observation, _created = service.upsert_observation(
        session,
        {
            "person_id": body.person_id,
            "category": body.category,
            "code": body.code,
            "value_num": body.value_num,
            "comparator": body.comparator,
            "value_text": body.value_text,
            "unit": body.unit or code.canonical_unit,
            "effective_at": body.effective_at,
            "effective_precision": body.effective_precision,
            "group_id": body.group_id,
            "context_json": body.context,
            "note": body.note,
            "device": body.device,
            "source": "manual",
            "verified_at": utcnow(),
            "created_by": user.id,
        },
    )
    session.commit()
    return ObservationRead.model_validate(observation)


@router.get("/{observation_id}", response_model=ObservationRead)
def get_observation(observation_id: str, user: CurrentUser, session: SessionDep) -> ObservationRead:
    return ObservationRead.model_validate(_get(session, user, observation_id, write=False))


@router.patch("/{observation_id}", response_model=ObservationRead)
def update_observation(
    observation_id: str, body: ObservationUpdate, user: CurrentUser, session: SessionDep
) -> ObservationRead:
    observation = _get(session, user, observation_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    verified = changes.pop("verified", None)
    if "context" in changes:
        observation.context_json = changes.pop("context")
    if "unit" in changes:
        changes["unit"] = service.normalize_unit(session, changes["unit"])
    for key, value in changes.items():
        if key == "effective_at" and value is None:
            continue
        setattr(observation, key, value)  # raw_* columns are never touched here
    if verified is not None:
        observation.verified_at = utcnow() if verified else None
    observation.value_canonical, observation.unit_canonical = service.canonical_value(
        session, observation.code, observation.value_num, observation.unit
    )
    session.commit()
    return ObservationRead.model_validate(observation)


@router.delete("/{observation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_observation(observation_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_get(session, user, observation_id, write=True))
    session.commit()
