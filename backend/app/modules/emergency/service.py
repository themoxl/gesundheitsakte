"""Read/write helpers of the emergency module."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.core.persons.schemas import EmergencyContact
from app.modules.emergency.models import EmergencyProfile
from app.modules.emergency.schemas import EmergencyProfileRead, EmergencyProfileUpdate, Implant

PERSON_FIELDS = ("blood_group", "emergency_contacts")


def get_profile(session: Session, person_id: str) -> EmergencyProfile | None:
    return session.scalar(select(EmergencyProfile).where(EmergencyProfile.person_id == person_id))


def implants_of(profile: EmergencyProfile | None) -> list[Implant]:
    if profile is None:
        return []
    out: list[Implant] = []
    for raw in profile.implants or []:
        try:
            out.append(Implant.model_validate(raw))
        except ValueError:
            continue  # never fail a read (emergency view must always render)
    return out


def contacts_of(person: Person) -> list[EmergencyContact]:
    out: list[EmergencyContact] = []
    for raw in person.emergency_contacts or []:
        try:
            out.append(EmergencyContact.model_validate(raw))
        except ValueError:
            continue
    return out


def to_read(person: Person, profile: EmergencyProfile | None) -> EmergencyProfileRead:
    return EmergencyProfileRead(
        id=profile.id if profile else None,
        person_id=person.id,
        exists=profile is not None,
        blood_group=person.blood_group,
        blood_group_source=profile.blood_group_source if profile else None,
        emergency_contacts=contacts_of(person),
        organ_donation=profile.organ_donation if profile else None,  # type: ignore[arg-type]
        organ_donation_detail=profile.organ_donation_detail if profile else None,
        organ_donation_location=profile.organ_donation_location if profile else None,
        implants=implants_of(profile),
        directives=profile.directives if profile else None,
        notes=profile.notes if profile else None,
        updated_at=profile.updated_at if profile else None,
    )


def apply_update(session: Session, person: Person, body: EmergencyProfileUpdate) -> EmergencyProfile:
    """Write the person fields (blood group, contacts) and the profile row in one transaction. No commit."""
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, by_alias=False, mode="json")
    if "blood_group" in changes:
        person.blood_group = changes.pop("blood_group")
    if "emergency_contacts" in changes:
        person.emergency_contacts = changes.pop("emergency_contacts") or []
    profile = get_profile(session, person.id)
    if profile is None:
        profile = EmergencyProfile(person_id=person.id, implants=[])
        session.add(profile)
    for key, value in changes.items():
        if key == "implants":
            value = value or []
        setattr(profile, key, value)
    session.flush()
    return profile
