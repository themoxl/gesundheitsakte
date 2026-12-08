"""Tables of the vitals module. Measurements themselves live in the core ``observation`` table; the module
only keeps import records (file imports, Apple Health jobs) and the Home Assistant entity mapping."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class VitalsImport(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One file import (XLSX/CSV table or Apple Health export). Apple Health runs as a background job."""

    __tablename__ = "vitals_import"

    kind: Mapped[str] = mapped_column(String(16))  # table | apple_health
    filename: Mapped[str] = mapped_column(String(255), default="")
    file_format: Mapped[str | None] = mapped_column(String(16))  # xlsx | xls | csv | xml | zip
    layout: Mapped[str | None] = mapped_column(String(16))  # device | diary | generic (tables)
    status: Mapped[str] = mapped_column(String(16), default="done")  # queued | running | done | failed
    created_count: Mapped[int] = mapped_column(default=0)
    duplicate_count: Mapped[int] = mapped_column(default=0)
    rejected_count: Mapped[int] = mapped_column(default=0)
    progress: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # {"records": n, "bytes": b, "totalBytes": t}
    options: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # mapping (tables) / selected types (Apple)
    job_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("job.id", ondelete="SET NULL"))
    error: Mapped[str | None] = mapped_column(Text)  # technical, never values
    finished_at: Mapped[datetime | None]
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class VitalsHaMapping(IdMixin, TimestampMixin, Base):
    """Home Assistant ``entity_id`` -> observation code (plan.md §9: HA pushes via ``rest_command``).

    ``person_id`` is optional: without it the token's person (or the payload's ``person_id``) is used.
    Sensors with the same ``group_key`` and measurement time form one blood-pressure panel.
    """

    __tablename__ = "vitals_ha_mapping"

    entity_id: Mapped[str] = mapped_column(String(255), unique=True)
    code: Mapped[str] = mapped_column(String(64), ForeignKey("observation_code.id", ondelete="CASCADE"))
    person_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)
    group_key: Mapped[str | None] = mapped_column(String(64))
    unit: Mapped[str | None] = mapped_column(String(32))  # overrides the unit sent by HA
    enabled: Mapped[bool] = mapped_column(default=True)
    note: Mapped[str | None] = mapped_column(String(255))
