from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas import ApiModel

NoteLevel = Literal["info", "interesting", "flagged"]
MAX_TAGS = 12
MAX_TAG_LENGTH = 40


def normalize_tags(values: list[str]) -> list[str]:
    """Trim, NFC, drop empties, dedupe case-insensitively (first spelling wins), sort. Same rules as DICOM-Viewer:
    at most 12 tags of at most 40 characters, no commas or control characters."""
    tags: list[str] = []
    seen: set[str] = set()
    for value in values:
        tag = unicodedata.normalize("NFC", str(value)).strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH or "," in tag or any(unicodedata.category(c) == "Cc" for c in tag):
            raise ValueError("a tag has at most 40 characters and no commas")
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise ValueError("at most 12 tags per note")
    return sorted(tags, key=str.casefold)


class NoteCreate(ApiModel):
    target_type: str = Field(min_length=1, max_length=64)
    target_id: str = Field(min_length=1, max_length=128)
    anchor: dict[str, Any] | None = None
    text: str = Field(default="", max_length=20000)
    level: NoteLevel = "info"
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)


class NoteUpdate(ApiModel):
    version: int  # optimistic concurrency: must equal the current version, else 409 version_conflict
    text: str | None = Field(default=None, max_length=20000)
    level: NoteLevel | None = None
    tags: list[str] | None = None
    anchor: dict[str, Any] | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_tags(value)


class NoteRead(ApiModel):
    id: str
    person_id: str | None
    target_type: str
    target_id: str
    anchor: dict[str, Any] | None = Field(default=None, validation_alias="anchor_json")
    text: str
    level: NoteLevel
    tags: list[str]
    version: int
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    # filled when listing with ``resolve=true`` (global notes page): where the note is attached
    target_label: str | None = None
    target_url: str | None = None


class NoteTagCount(ApiModel):
    tag: str
    count: int


class NoteCounts(ApiModel):
    total: int
    info: int
    interesting: int
    flagged: int
