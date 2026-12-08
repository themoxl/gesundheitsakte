"""API models of the procedures module (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.schemas import ApiModel, EntityRef

ProcedureKind = Literal["mri", "ct", "xray", "ultrasound", "endoscopy", "surgery", "function_test", "other"]


def _strip(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class ProcedureCreate(ApiModel):
    person_id: str
    kind: ProcedureKind = "other"
    title: str = Field(min_length=1, max_length=300)
    body_region: str | None = Field(default=None, max_length=200)
    performed_on: date
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    indication: str | None = None
    findings_summary: str | None = Field(default=None, description="Verbatim summary ('Beurteilung') of the report")
    note: str | None = None
    report_document_id: str | None = Field(default=None, description="Optional report document to link")

    _s = field_validator("title", "body_region", "provider_text")(_strip)


class ProcedureUpdate(ApiModel):
    kind: ProcedureKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body_region: str | None = Field(default=None, max_length=200)
    performed_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    indication: str | None = None
    findings_summary: str | None = None
    note: str | None = None

    _s = field_validator("title", "body_region", "provider_text")(_strip)


class ImagingStudyRef(ApiModel):
    id: str
    label: str = ""
    url: str | None = None
    available: bool = True  # False: linked study can no longer be resolved (module missing or study deleted)


class ProcedureRead(ApiModel):
    id: str
    person_id: str
    kind: ProcedureKind
    title: str
    body_region: str | None
    performed_on: date
    provider_id: str | None
    provider_name: str | None = None
    provider_text: str | None
    indication: str | None
    findings_summary: str | None
    note: str | None
    origin: str
    reports: list[EntityRef] = Field(default_factory=list)
    imaging_studies: list[ImagingStudyRef] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ReportLinkCreate(ApiModel):
    document_id: str


class ImagingLinkCreate(ApiModel):
    study_id: str


class ImagingStudyOptions(ApiModel):
    available: bool  # False = no imaging module (entity type "imaging_study") registered
    items: list[ImagingStudyRef] = Field(default_factory=list)
