"""API models of the immunizations module (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.schemas import ApiModel, EntityRef

RuleStatusKind = Literal["current", "due_soon", "due", "no_entry", "complete", "open", "not_recorded"]


def _strip(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


def _targets(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    seen: list[str] = []
    for item in value:
        item = item.strip()
        if item and item not in seen:
            seen.append(item)
    return seen


class ImmunizationCreate(ApiModel):
    person_id: str
    administered_on: date
    vaccine_name: str = Field(min_length=1, max_length=200, description="Trade name as recorded")
    product_id: str | None = Field(default=None, description="Catalog product; matched from the name when omitted")
    targets: list[str] | None = Field(default=None, description="Target disease ids; from the product when omitted")
    batch: str | None = Field(default=None, max_length=80)
    dose_number: int | None = Field(default=None, ge=1, le=20)
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None
    source_document_id: str | None = None

    _s = field_validator("batch", "provider_text")(_strip)
    _t = field_validator("targets")(_targets)


class ImmunizationUpdate(ApiModel):
    administered_on: date | None = None
    vaccine_name: str | None = Field(default=None, min_length=1, max_length=200)
    product_id: str | None = None
    targets: list[str] | None = None
    batch: str | None = Field(default=None, max_length=80)
    dose_number: int | None = Field(default=None, ge=1, le=20)
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    note: str | None = None

    _s = field_validator("batch", "provider_text")(_strip)
    _t = field_validator("targets")(_targets)


class ImmunizationRead(ApiModel):
    id: str
    person_id: str
    administered_on: date
    vaccine_name: str
    product_id: str | None
    product_name: str | None = None
    targets: list[str]
    target_names: list[str] = Field(default_factory=list)
    batch: str | None
    dose_number: int | None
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


# --- catalog ---------------------------------------------------------------------------------------
class LocalizedName(ApiModel):
    de: str
    en: str


class CatalogTargetRead(ApiModel):
    id: str
    names: LocalizedName
    aliases: list[str]


class CatalogProductRead(ApiModel):
    id: str
    names: LocalizedName
    aliases: list[str]
    targets: list[str]


class CatalogRuleRead(ApiModel):
    id: str
    names: LocalizedName
    kind: Literal["booster", "window"]
    targets: list[str]
    age_min: int | None
    age_max: int | None
    interval_years: int
    interval_months: int
    doses: int | None
    notes: LocalizedName | None
    source: str
    source_url: str | None
    needs_review: bool
    valid_from: date
    valid_until: date | None


class CatalogRead(ApiModel):
    loaded: bool
    sources: list[str]
    due_soon_days: int
    targets: list[CatalogTargetRead]
    products: list[CatalogProductRead]
    rules: list[CatalogRuleRead]


# --- Impfbuch overview -----------------------------------------------------------------------------
class DoseRead(ApiModel):
    id: str
    administered_on: date
    vaccine_name: str
    dose_number: int | None


class ImmunizationRuleStatusRead(ApiModel):
    rule_id: str
    names: LocalizedName
    kind: Literal["booster", "window"]
    status: RuleStatusKind
    due_on: date | None
    window_end: date | None
    last_dose_id: str | None
    doses_counted: int
    doses_required: int | None
    interval_years: int
    interval_months: int
    age_min: int | None
    age_max: int | None
    notes: LocalizedName | None
    source: str
    source_url: str | None
    needs_review: bool


class TargetStatusRead(ApiModel):
    target_id: str
    names: LocalizedName
    doses: list[DoseRead]
    last_dose_on: date | None
    rules: list[ImmunizationRuleStatusRead]


class ImmunizationOverview(ApiModel):
    person_id: str
    today: date
    catalog_loaded: bool
    birth_date_known: bool
    targets: list[TargetStatusRead]
    due_count: int  # rules with status "due" or "open"
