from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas import ApiModel

Category = Literal["laboratory", "vital-signs", "activity", "survey", "other"]
Comparator = Literal["<", ">", "<=", ">="]


class ObservationCodeRead(ApiModel):
    id: str
    category: str
    loinc: str | None
    names: dict[str, str]
    canonical_unit: str | None
    molar_mass: float | None
    plausible_min: float | None
    plausible_max: float | None
    decimals: int | None
    value_type: str
    panel: str | None
    sort_order: int
    description: dict[str, str] | None
    source: str


class ObservationRead(ApiModel):
    id: str
    person_id: str
    category: str
    code: str | None
    loinc: str | None
    value_num: float | None
    comparator: str | None
    value_text: str | None
    unit: str | None
    value_canonical: float | None
    unit_canonical: str | None
    effective_at: datetime
    effective_precision: Literal["date", "datetime"]
    group_id: str | None
    context: dict[str, Any] | None = Field(default=None, validation_alias="context_json")
    note: str | None
    source: str
    source_ref: str | None
    device: str | None
    document_id: str | None
    page_no: int | None
    capture_id: str | None
    extraction_method: str | None
    verified_at: datetime | None
    raw_name: str | None
    raw_value: str | None
    raw_unit: str | None
    raw_reference: str | None
    ref_low: float | None
    ref_high: float | None
    ref_text: str | None
    lab_flag: str | None
    lab_name: str | None
    created_at: datetime
    updated_at: datetime


class ObservationCreate(ApiModel):
    """Manual entry (source=manual, verified immediately)."""

    person_id: str
    category: Category
    code: str
    value_num: float | None = None
    comparator: Comparator | None = None
    value_text: str | None = Field(default=None, max_length=200)
    unit: str | None = None
    effective_at: datetime
    effective_precision: Literal["date", "datetime"] = "datetime"
    group_id: str | None = None
    context: dict[str, Any] | None = None
    note: str | None = None
    device: str | None = None

    @model_validator(mode="after")
    def _value(self) -> ObservationCreate:
        if self.value_num is None and not self.value_text:
            raise ValueError("value_num or value_text is required")
        return self


class ObservationUpdate(ApiModel):
    value_num: float | None = None
    comparator: Comparator | None = None
    value_text: str | None = None
    unit: str | None = None
    effective_at: datetime | None = None
    context: dict[str, Any] | None = None
    note: str | None = None
    verified: bool | None = None


class ObservationSeries(ApiModel):
    code: ObservationCodeRead
    points: list[ObservationRead]


class AliasCreate(ApiModel):
    alias: str = Field(min_length=1, max_length=200)
    lang: str | None = None
