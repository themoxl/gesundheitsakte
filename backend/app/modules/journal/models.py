"""Journal records. An absent end denotes a point event, never an unfinished interval."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class JournalEvent(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "journal_event"
    __table_args__ = (
        Index("ix_journal_event_person_start", "person_id", "start_at"),
        UniqueConstraint("person_id", "source", "source_ref"),
        CheckConstraint("end_at IS NULL OR end_at > start_at", name="positive_interval"),
    )

    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    start_at: Mapped[datetime]
    end_at: Mapped[datetime | None]
    description: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(64), default="manual")
    source_ref: Mapped[str | None] = mapped_column(String(256))
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
