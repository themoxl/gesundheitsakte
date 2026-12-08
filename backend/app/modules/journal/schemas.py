"""Journal API models, shared by CRUD and imports."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from app.core.notes.schemas import normalize_tags
from app.schemas import ApiModel, EntityRef

JournalEventKind = Literal[
    "sport", "sleep", "stress", "coffee", "meal", "medication", "illness", "observation", "other"
]
JournalEventSource = Literal["manual", "import:apple-health", "import:health-connect", "integration:home-assistant"]


def _title(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Event title must not be empty")
    return cleaned


class JournalEventCreate(ApiModel):
    model_config = ConfigDict(extra="forbid")

    person_id: str
    kind: JournalEventKind
    title: str = Field(min_length=1, max_length=200)
    start_at: AwareDatetime
    end_at: AwareDatetime | None = None
    description: str | None = Field(default=None, max_length=20000)
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def valid_title(cls, value: str) -> str:
        return _title(value)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)

    @model_validator(mode="after")
    def valid_interval(self) -> JournalEventCreate:
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("End time must be after start time; leave it empty for a point event")
        return self


class JournalEventUpdate(ApiModel):
    model_config = ConfigDict(extra="forbid")

    kind: JournalEventKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    description: str | None = Field(default=None, max_length=20000)
    tags: list[str] | None = None

    @field_validator("title")
    @classmethod
    def valid_title(cls, value: str | None) -> str | None:
        return _title(value) if value is not None else None

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str] | None) -> list[str] | None:
        return normalize_tags(value) if value is not None else None

    @model_validator(mode="after")
    def reject_nulls(self) -> JournalEventUpdate:
        for field in ("title", "kind", "start_at", "tags"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class JournalEventRead(ApiModel):
    id: str
    person_id: str
    kind: JournalEventKind
    title: str
    start_at: datetime
    end_at: datetime | None
    description: str | None
    tags: list[str]
    source: JournalEventSource
    source_ref: str | None
    details: dict[str, Any] | None = None
    documents: list[EntityRef] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class JournalDocumentLink(ApiModel):
    document_id: str
