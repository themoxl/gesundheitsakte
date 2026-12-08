from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin

NOTE_LEVELS = ("info", "interesting", "flagged")


class Note(IdMixin, TimestampMixin, Base):
    """A note on anything (generalised from DICOM-Viewer): ``target`` = registered entity type + id,
    ``anchor_json`` = position inside it (page + bbox, DICOM SOPInstanceUID + frame + point ...)."""

    __tablename__ = "note"
    __table_args__ = (Index("ix_note_target", "target_type", "target_id"),)

    person_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True
    )  # derived from the target; None for global targets (provider)
    target_type: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str] = mapped_column(String(128))
    anchor_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    text: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(16), default="info")  # info | interesting | flagged
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)  # e.g. ["arztfrage"]
    version: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
