"""Stable bridge contract; health records never include raw documents or free-text notes by default."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from app.core.notes.schemas import normalize_tags
from app.schemas import ApiModel

HaCategory = Literal["vitals", "labs", "reminders", "records", "journal"]
HaAiMode = Literal["disabled", "local", "cloud_required", "off"]
HaJournalKind = Literal["sport", "sleep", "stress", "coffee", "meal", "illness", "observation", "other"]


class HaStatus(ApiModel):
    api_version: Literal[1] = 1
    person_id: str
    person_label: str
    data_version: int
    capabilities: list[str]
    ai_mode: HaAiMode


class HaSensor(ApiModel):
    id: str
    label: str
    category: HaCategory
    value: float | int | str | bool | None
    unit: str | None = None
    at: datetime | None = None
    path: str | None = None


class HaReminder(ApiModel):
    id: str
    title: str
    due_at: datetime
    source_module: str
    path: str


class HaSnapshot(HaStatus):
    generated_at: datetime
    sensors: list[HaSensor]
    reminders: list[HaReminder]


class HaReminderCompleted(ApiModel):
    id: str
    status: Literal["done"] = "done"
    path: str


class HaJournalCreate(ApiModel):
    model_config = ConfigDict(extra="forbid")

    kind: HaJournalKind
    title: str = Field(min_length=1, max_length=200)
    start_at: AwareDatetime
    end_at: AwareDatetime | None = None
    description: str | None = Field(default=None, max_length=20000)
    tags: list[str] = Field(default_factory=list)
    source_ref: str | None = Field(default=None, min_length=1, max_length=256)

    @field_validator("title", "source_ref")
    @classmethod
    def nonblank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Must not be empty")
        return cleaned

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)

    @model_validator(mode="after")
    def valid_interval(self) -> HaJournalCreate:
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("End time must be after start time; leave it empty for a point event")
        return self


class HaJournalCreated(ApiModel):
    id: str
    path: str
    created: bool


class HaLoginLink(ApiModel):
    """One-time link (relative to the app's address) that opens the whole app logged in."""

    path: str
    expires_in: int
