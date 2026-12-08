"""API models of the allergies module (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.modules.allergies.dates import PartialDate
from app.schemas import ApiModel, EntityRef

AllergyCategory = Literal["medication", "food", "environment", "other"]
AllergyVerification = Literal["self_observed", "physician_confirmed", "allergy_pass"]
AllergyStatus = Literal["active", "inactive"]


def _strip(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class AllergyCreate(ApiModel):
    person_id: str
    substance: str = Field(min_length=1, max_length=200)
    category: AllergyCategory = "other"
    reaction: str | None = None
    severity: str | None = Field(default=None, max_length=80, description="Severity exactly as recorded")
    verification: AllergyVerification = "self_observed"
    status: AllergyStatus = "active"
    since: PartialDate = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD")
    recorded_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None
    source_document_id: str | None = Field(default=None, description="Optional document to link as source")

    _s = field_validator("substance", "severity", "provider_text")(_strip)


class AllergyUpdate(ApiModel):
    substance: str | None = Field(default=None, min_length=1, max_length=200)
    category: AllergyCategory | None = None
    reaction: str | None = None
    severity: str | None = Field(default=None, max_length=80)
    verification: AllergyVerification | None = None
    status: AllergyStatus | None = None
    since: PartialDate = None
    recorded_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None

    _s = field_validator("substance", "severity", "provider_text")(_strip)


class AllergyRead(ApiModel):
    id: str
    person_id: str
    substance: str
    category: AllergyCategory
    reaction: str | None
    severity: str | None
    verification: AllergyVerification
    status: AllergyStatus
    since: str | None
    recorded_on: date | None
    provider_id: str | None
    provider_name: str | None = None
    provider_text: str | None
    note: str | None
    origin: str
    sources: list[EntityRef] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SourceLinkCreate(ApiModel):
    document_id: str
