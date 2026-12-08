from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin

JOB_STATUSES = ("queued", "running", "done", "failed", "cancelled")


class Job(IdMixin, TimestampMixin, Base):
    __tablename__ = "job"
    __data_version__ = False  # status changes are bookkeeping, not person data (no Thea cache invalidation)
    __table_args__ = (Index("ix_job_status_run_after", "status", "run_after"),)

    type: Mapped[str] = mapped_column(String(80), index=True)  # "<plugin>.<action>"
    status: Mapped[str] = mapped_column(String(16), default="queued")
    target_type: Mapped[str | None] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(String(64), index=True)
    person_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    run_after: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
