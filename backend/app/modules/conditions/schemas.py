"""API models of the conditions module (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.modules.conditions.dates import PartialDate
from app.schemas import ApiModel, EntityRef

ConditionStatus = Literal["active", "resolved", "suspected", "excluded"]


def _strip(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class ConditionBase(ApiModel):
    icd10_code: str | None = Field(default=None, max_length=32, description="ICD-10-GM code exactly as printed")
    onset: PartialDate = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD")
    resolved: PartialDate = None
    recorded_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None

    _s = field_validator("icd10_code", "provider_text")(_strip)


class ConditionCreate(ConditionBase):
    person_id: str
    display_text: str = Field(min_length=1, max_length=300)
    status: ConditionStatus = "active"
    source_document_id: str | None = Field(default=None, description="Optional document to link as source")


class ConditionUpdate(ApiModel):
    display_text: str | None = Field(default=None, min_length=1, max_length=300)
    icd10_code: str | None = Field(default=None, max_length=32)
    status: ConditionStatus | None = None
    onset: PartialDate = None
    resolved: PartialDate = None
    recorded_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None

    _s = field_validator("icd10_code", "provider_text")(_strip)


class ConditionRead(ApiModel):
    id: str
    person_id: str
    display_text: str
    icd10_code: str | None
    icd10_title: str | None = None  # official title of the code (if ICD-10-GM is imported)
    status: ConditionStatus
    status_changed_at: datetime
    onset: str | None
    resolved: str | None
    recorded_on: date | None
    provider_id: str | None
    provider_name: str | None = None
    provider_text: str | None
    note: str | None
    origin: str
    sources: list[EntityRef] = Field(default_factory=list)  # linked source documents
    created_at: datetime
    updated_at: datetime


class SourceLinkCreate(ApiModel):
    document_id: str


class IcdCodeRead(ApiModel):
    code: str
    title: str
    terminal: bool | None
    version: str


class IcdStatus(ApiModel):
    count: int
    version: str | None
    source_format: str | None
    imported_at: datetime | None
