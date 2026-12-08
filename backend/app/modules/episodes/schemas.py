"""API models of the episodes module (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.modules.episodes.symptoms import SYMPTOMS
from app.schemas import ApiModel

EpisodeStatus = Literal["open", "closed"]
TemperatureSite = Literal["oral", "ear", "forehead", "rectal", "axillary"]


# --- episodes ----------------------------------------------------------------------------------
class EpisodeCreate(ApiModel):
    person_id: str
    title: str = Field(min_length=1, max_length=200)
    started_at: datetime
    ended_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=20000)

    @model_validator(mode="after")
    def _order(self) -> EpisodeCreate:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be before started_at")
        return self


class EpisodeUpdate(ApiModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    started_at: datetime | None = None
    ended_at: datetime | None = None  # explicit null re-opens the episode
    notes: str | None = Field(default=None, max_length=20000)


class EpisodeStats(ApiModel):
    reading_count: int = 0
    max_temperature: float | None = None
    max_temperature_at: datetime | None = None
    symptom_count: int = 0
    administration_count: int = 0
    last_administration_at: datetime | None = None


class EpisodeRead(ApiModel):
    id: str
    person_id: str
    title: str
    started_at: datetime
    ended_at: datetime | None
    notes: str | None
    status: EpisodeStatus
    stats: EpisodeStats
    created_at: datetime
    updated_at: datetime


# --- symptoms ----------------------------------------------------------------------------------
class SymptomCreate(ApiModel):
    person_id: str
    episode_id: str | None = None
    at: datetime
    symptom: str = Field(min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=200)
    intensity: int | None = Field(default=None, ge=0, le=3)
    note: str | None = Field(default=None, max_length=5000)

    @field_validator("symptom")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in SYMPTOMS:
            raise ValueError("unknown symptom")
        return value

    @model_validator(mode="after")
    def _other_needs_label(self) -> SymptomCreate:
        if self.symptom == "other" and not (self.label or "").strip():
            raise ValueError("label is required for symptom 'other'")
        return self


class SymptomUpdate(ApiModel):
    at: datetime | None = None
    symptom: str | None = Field(default=None, min_length=1, max_length=64)
    label: str | None = Field(default=None, max_length=200)
    intensity: int | None = Field(default=None, ge=0, le=3)
    note: str | None = Field(default=None, max_length=5000)

    @field_validator("symptom")
    @classmethod
    def _known(cls, value: str | None) -> str | None:
        if value is not None and value not in SYMPTOMS:
            raise ValueError("unknown symptom")
        return value


class SymptomRead(ApiModel):
    id: str
    person_id: str
    episode_id: str | None
    at: datetime
    symptom: str
    label: str | None
    display: str
    intensity: int | None
    note: str | None
    created_at: datetime


# --- administrations ---------------------------------------------------------------------------
class AdministrationCreate(ApiModel):
    """A record of what was given. ``dose_text`` is stored exactly as typed."""

    person_id: str
    episode_id: str | None = None
    at: datetime
    medication_label: str = Field(min_length=1, max_length=200)
    dose_text: str | None = Field(default=None, max_length=200)
    ref_type: str | None = Field(default=None, max_length=64)
    ref_id: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def _ref_pair(self) -> AdministrationCreate:
        if (self.ref_type is None) != (self.ref_id is None):
            raise ValueError("ref_type and ref_id go together")
        return self


class AdministrationUpdate(ApiModel):
    at: datetime | None = None
    medication_label: str | None = Field(default=None, min_length=1, max_length=200)
    dose_text: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=5000)


class AdministrationRead(ApiModel):
    id: str
    person_id: str
    episode_id: str | None
    at: datetime
    medication_label: str
    dose_text: str | None
    ref_type: str | None
    ref_id: str | None
    ref_label: str | None = None
    ref_url: str | None = None
    note: str | None
    created_at: datetime


# --- temperature readings (core observations) --------------------------------------------------
class TemperatureCreate(ApiModel):
    value: float
    at: datetime
    site: TemperatureSite | None = None
    note: str | None = Field(default=None, max_length=2000)


class TemperatureReading(ApiModel):
    id: str  # observation id
    value: float
    unit: str
    at: datetime
    site: str | None
    note: str | None
    source: str
    linked: bool  # created from this episode (deletable here)


class EpisodeDetail(ApiModel):
    episode: EpisodeRead
    readings: list[TemperatureReading]
    symptoms: list[SymptomRead]
    administrations: list[AdministrationRead]
    last_administration: AdministrationRead | None
    max_reading: TemperatureReading | None
    temperature_plausible_min: float | None
    temperature_plausible_max: float | None


class SymptomCatalogItem(ApiModel):
    id: str
    names: dict[str, str]
