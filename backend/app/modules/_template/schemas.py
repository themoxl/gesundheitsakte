"""API models: always ``XxxCreate`` / ``XxxUpdate`` / ``XxxRead`` deriving from ``ApiModel`` (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import Field

from app.schemas import ApiModel


class TemplateEntryCreate(ApiModel):
    person_id: str
    title: str = Field(min_length=1, max_length=200)
    entry_date: date
    value: float | None = None
    note: str | None = None
    due_date: date | None = None


class TemplateEntryUpdate(ApiModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    entry_date: date | None = None
    value: float | None = None
    note: str | None = None
    due_date: date | None = None


class TemplateEntryRead(ApiModel):
    id: str
    person_id: str
    title: str
    entry_date: date
    value: float | None
    note: str | None
    due_date: date | None
    created_at: datetime
    updated_at: datetime
