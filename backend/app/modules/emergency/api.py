"""Router mounted at ``/api/v1/emergency``.

``GET/PUT /profiles/{person_id}``: combined emergency data. Blood group and emergency contacts are stored in
the core person row (one place for both the persons page and the emergency view); everything else in
``emergency_profile``. The printable overview itself renders ``GET /api/v1/summary/{person_id}?purpose=emergency``.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.auth import ReadablePerson, WritablePerson
from app.db import SessionDep
from app.modules.emergency import service
from app.modules.emergency.schemas import EmergencyProfileRead, EmergencyProfileUpdate

router = APIRouter()


@router.get("/profiles/{person_id}", response_model=EmergencyProfileRead)
def get_profile(person: ReadablePerson, session: SessionDep) -> EmergencyProfileRead:
    return service.to_read(person, service.get_profile(session, person.id))


@router.put("/profiles/{person_id}", response_model=EmergencyProfileRead)
def put_profile(body: EmergencyProfileUpdate, person: WritablePerson, session: SessionDep) -> EmergencyProfileRead:
    profile = service.apply_update(session, person, body)
    session.commit()
    session.refresh(person)
    return service.to_read(person, profile)
