"""API models (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas import ApiModel

Precision = Literal["day", "month", "year"]
CheckupState = Literal["ok", "due_soon", "due", "not_yet", "done_once", "not_applicable"]
IntervalKind = Literal[
    "once", "every_n_years", "per_calendar_year", "per_half_year", "calendar_year_gap", "child_window"
]
SLUG = r"^[a-z][a-z0-9_]*$"


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class CheckupEntryCreate(ApiModel):
    person_id: str
    rule_id: str | None = Field(default=None, pattern=SLUG, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    done_on: date
    precision: Precision = "day"
    provider_id: str | None = None
    provider_name: str | None = Field(default=None, max_length=200)
    document_id: str | None = None
    notes: str | None = Field(default=None, max_length=10_000)

    _strip = field_validator("title", "provider_name", "notes", "provider_id", "document_id")(_blank_to_none)

    @model_validator(mode="after")
    def _title_or_rule(self) -> CheckupEntryCreate:
        if self.rule_id is None and self.title is None:
            raise ValueError("title is required when no rule is chosen")
        return self


class CheckupEntryUpdate(ApiModel):
    rule_id: str | None = Field(default=None, pattern=SLUG, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    done_on: date | None = None
    precision: Precision | None = None
    provider_id: str | None = None
    provider_name: str | None = Field(default=None, max_length=200)
    document_id: str | None = None
    notes: str | None = Field(default=None, max_length=10_000)

    _strip = field_validator("title", "provider_name", "notes", "provider_id", "document_id")(_blank_to_none)


class CheckupEntryRead(ApiModel):
    id: str
    person_id: str
    rule_id: str | None
    title: str | None
    done_on: date
    precision: Precision
    provider_id: str | None
    provider_name: str | None
    document_id: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class LocalizedText(ApiModel):
    de: str
    en: str


class AgeRangeRead(ApiModel):
    min: int | None
    max: int | None


class OffsetRead(ApiModel):
    years: int
    months: int
    weeks: int
    days: int


class AgeWindowRead(ApiModel):
    start: OffsetRead  # catalog key "from" (inclusive)
    end: OffsetRead  # catalog key "to" (exclusive)
    label: LocalizedText | None


class IntervalRead(ApiModel):
    type: IntervalKind
    years: int | None = None
    max_count: int | None = None
    calendar_years: int | None = None


class CheckupRuleRead(ApiModel):
    id: str
    names: LocalizedText
    group: str | None
    sex: Literal["any", "female", "male"]
    age: AgeRangeRead | None
    window: AgeWindowRead | None
    tolerance: AgeWindowRead | None
    interval: IntervalRead
    source_url: str
    source: str  # catalog file source
    authority: str  # short label, e.g. "G-BA"
    notes: LocalizedText | None
    needs_review: bool
    valid_from: date | None
    valid_until: date | None
    review_by: date | None
    start_unknown: bool
    file: str


class EntrySummaryRead(ApiModel):
    id: str
    done_on: date
    precision: Precision


class CheckupRuleStatusRead(ApiModel):
    rule_id: str
    names: LocalizedText
    group: str | None
    interval_type: IntervalKind
    state: CheckupState
    applicable: bool
    reason_code: str
    reason_params: dict[str, str]
    next_due: date | None
    next_due_precision: Precision
    due_until: date | None
    window_start: date | None
    window_end: date | None  # inclusive
    last_entry: EntrySummaryRead | None
    entry_count: int
    source_url: str
    authority: str
    needs_review: bool
    notes: LocalizedText | None
    review_by: date | None


class CheckupStatusRead(ApiModel):
    person_id: str
    today: date
    birth_date_missing: bool
    sex_missing: bool
    items: list[CheckupRuleStatusRead]


class BonusYearRead(ApiModel):
    year: int
    mode: Literal["year", "half_year"]
    entry_count: int
    first_half: bool | None
    second_half: bool | None
    status: Literal["done", "gap", "tolerated_gap", "exempt", "open"]
    in_streak: bool


class BonusLevelRead(ApiModel):
    years: int
    percent: int


class SourceLinkRead(ApiModel):
    label: str
    url: str


class BonusRead(ApiModel):
    person_id: str
    today: date
    available: bool  # false = the catalog has no bonus configuration
    rule_ids: list[str]
    years: list[BonusYearRead]
    streak_years: int
    streak_start: int | None
    streak_end: int | None
    tolerated_gap_year: int | None
    exempt_years: list[int]
    tolerated_gaps: int
    percent: int | None
    levels: list[BonusLevelRead]
    next_level: BonusLevelRead | None
    years_to_next_level: int | None
    birth_date_missing: bool
    needs_review: bool
    sources: list[SourceLinkRead]
    notes: LocalizedText | None
    unverified_notes: list[LocalizedText]
