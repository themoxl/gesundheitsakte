from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.schemas import ApiModel

SexForReference = Literal["female", "male", "unspecified"]
COLOR_RE = re.compile(r"^(person-[1-6]|#[0-9a-fA-F]{6})$")


class EmergencyContact(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    relation: str = ""
    phone: str = ""
    note: str = ""


def _check_color(value: str | None) -> str | None:
    if value is not None and not COLOR_RE.match(value):
        raise ValueError("color must be person-1..person-6 or #rrggbb")
    return value


class PersonBase(ApiModel):
    display_name: str = Field(min_length=1, max_length=120)
    birth_date: date | None = None
    sex_for_reference: SexForReference | None = None
    blood_group: str | None = Field(default=None, max_length=16)
    color: str | None = None
    emergency_contacts: list[EmergencyContact] = Field(default_factory=list)
    notes: str | None = None
    local_only: bool = False
    sort_order: int = 0

    _c = field_validator("color")(_check_color)


class PersonCreate(PersonBase):
    slug: str | None = Field(default=None, max_length=40, description="Optional; generated from the name")


class PersonUpdate(ApiModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    birth_date: date | None = None
    sex_for_reference: SexForReference | None = None
    blood_group: str | None = Field(default=None, max_length=16)
    color: str | None = None
    emergency_contacts: list[EmergencyContact] | None = None
    notes: str | None = None
    local_only: bool | None = None
    sort_order: int | None = None

    _c = field_validator("color")(_check_color)


class PersonRead(ApiModel):
    id: str
    display_name: str
    slug: str
    birth_date: date | None
    sex_for_reference: SexForReference | None
    blood_group: str | None
    color: str
    emergency_contacts: list[EmergencyContact]
    notes: str | None
    local_only: bool
    sort_order: int
    data_version: int
    created_at: datetime
    updated_at: datetime
    can_write: bool = True
