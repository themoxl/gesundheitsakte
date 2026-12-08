"""API models of the vitals module (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.modules.vitals.tabular import ImportOptions
from app.schemas import ApiModel

Bucket = Literal["raw", "day", "week", "month"]


class ComponentRead(ApiModel):
    key: str
    code: str
    required: bool
    unit: str | None
    names: dict[str, str]
    plausible_min: float | None
    plausible_max: float | None
    decimals: int | None


class VitalTypeRead(ApiModel):
    slug: str
    code: str
    unit: str
    names: dict[str, str]
    icon: str
    order: int
    available: bool  # all codes exist in the catalog
    components: list[ComponentRead]


class MeasurementRead(ApiModel):
    id: str  # group id (blood pressure) or observation id
    person_id: str
    type: str
    at: datetime
    values: dict[str, float | None]  # canonical units
    unit: str  # canonical unit of the primary component
    units: dict[str, str | None]  # canonical unit per component
    raw_values: dict[str, float | None]  # as entered / received
    raw_units: dict[str, str | None]
    observation_ids: dict[str, str]
    source: str
    source_ref: str | None
    device: str | None
    note: str | None
    context: dict[str, Any] | None
    verified: bool
    import_id: str | None
    created_at: datetime


class MeasurementCreate(ApiModel):
    person_id: str
    type: str = Field(min_length=1, max_length=40)
    at: datetime
    values: dict[str, float | None]
    unit: str | None = Field(default=None, max_length=32)  # single types: unit of ``values.value``
    note: str | None = Field(default=None, max_length=2000)
    device: str | None = Field(default=None, max_length=120)
    context: dict[str, Any] | None = None

    @field_validator("values")
    @classmethod
    def _keys(cls, value: dict[str, float | None]) -> dict[str, float | None]:
        if not value or len(value) > 5 or any(len(k) > 20 for k in value):
            raise ValueError("values must contain 1-5 components")
        return value


class MeasurementUpdate(ApiModel):
    at: datetime | None = None
    values: dict[str, float | None] | None = None
    unit: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=2000)
    context: dict[str, Any] | None = None


class SeriesPointRead(ApiModel):
    t: datetime
    v: float
    min: float | None
    max: float | None
    n: int
    id: str | None


class SeriesComponentRead(ApiModel):
    key: str
    code: str
    points: list[SeriesPointRead]


class VitalsSeriesRead(ApiModel):
    type: str
    person_id: str
    unit: str
    bucket: Bucket
    truncated: bool
    components: list[SeriesComponentRead]


class TypeOverviewRead(ApiModel):
    type: str
    code: str
    unit: str
    count: int
    latest: MeasurementRead | None


class ImportRowRead(ApiModel):
    row: int
    slot: str | None
    type: str
    at: datetime | None
    values: dict[str, float | None]
    units: dict[str, str | None]
    note: str | None
    device: str | None
    errors: list[str]
    status: Literal["new", "duplicate", "error"]
    duplicate_of: str | None


class ImportCounts(ApiModel):
    new: int = 0
    duplicate: int = 0
    error: int = 0
    total: int = 0


class ImportPreviewRead(ApiModel):
    filename: str
    file_format: str
    sheets: list[str]
    sheet: str
    header_row: int
    headers: list[str]
    sample: list[list[str | None]]  # first data rows as text (for the mapping table)
    layout: Literal["device", "diary", "generic"]
    options: ImportOptions
    rows: list[ImportRowRead]  # first rows of the normalised result
    counts: ImportCounts


class ImportRead(ApiModel):
    id: str
    person_id: str
    kind: str
    filename: str
    file_format: str | None
    layout: str | None
    status: Literal["queued", "running", "done", "failed"]
    created_count: int
    duplicate_count: int
    rejected_count: int
    progress: dict[str, Any] | None
    job_id: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class HaMappingCreate(ApiModel):
    entity_id: str = Field(min_length=3, max_length=255, pattern=r"^[a-z_]+\.[A-Za-z0-9_]+$")
    code: str = Field(min_length=1, max_length=64)
    person_id: str | None = None
    group_key: str | None = Field(default=None, max_length=64)
    unit: str | None = Field(default=None, max_length=32)
    enabled: bool = True
    note: str | None = Field(default=None, max_length=255)


class HaMappingUpdate(ApiModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    person_id: str | None = None
    group_key: str | None = Field(default=None, max_length=64)
    unit: str | None = Field(default=None, max_length=32)
    enabled: bool | None = None
    note: str | None = Field(default=None, max_length=255)


class HaMappingRead(ApiModel):
    id: str
    entity_id: str
    code: str
    person_id: str | None
    group_key: str | None
    unit: str | None
    enabled: bool
    note: str | None
    created_at: datetime
