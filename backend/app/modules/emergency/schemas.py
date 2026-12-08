"""API models of the emergency module (camelCase JSON)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.core.persons.schemas import EmergencyContact
from app.modules.emergency.dates import PartialDate
from app.schemas import ApiModel

OrganDonation = Literal["yes", "yes_except", "yes_only", "no", "person_decides", "not_documented"]


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class Implant(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    body_site: str | None = Field(default=None, max_length=200)
    implanted_on: PartialDate = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD")
    passport: bool = Field(default=False, description="Implantatpass vorhanden")
    mri_info: str | None = Field(default=None, max_length=300, description="MRI information verbatim from the pass")
    note: str | None = Field(default=None, max_length=500)

    _c = field_validator("body_site", "mri_info", "note")(_clean)


class EmergencyProfileUpdate(ApiModel):
    """All fields optional; only sent fields change (``null`` clears)."""

    blood_group: str | None = Field(default=None, max_length=16, description="Stored in the person row")
    blood_group_source: str | None = Field(default=None, max_length=200)
    emergency_contacts: list[EmergencyContact] | None = Field(default=None, description="Stored in the person row")
    organ_donation: OrganDonation | None = None
    organ_donation_detail: str | None = Field(default=None, max_length=300)
    organ_donation_location: str | None = Field(default=None, max_length=200)
    implants: list[Implant] | None = None
    directives: str | None = None
    notes: str | None = None

    _c = field_validator(
        "blood_group",
        "blood_group_source",
        "organ_donation_detail",
        "organ_donation_location",
        "directives",
        "notes",
    )(_clean)


class EmergencyProfileRead(ApiModel):
    id: str | None
    person_id: str
    exists: bool
    blood_group: str | None
    blood_group_source: str | None
    emergency_contacts: list[EmergencyContact]
    organ_donation: OrganDonation | None
    organ_donation_detail: str | None
    organ_donation_location: str | None
    implants: list[Implant]
    directives: str | None
    notes: str | None
    updated_at: datetime | None
