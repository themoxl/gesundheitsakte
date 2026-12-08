"""Tables of the episodes module (``episodes_*``). Temperature readings are core observations (no table here).

Administrations are a pure record ("Gabe"): ``dose_text`` is stored exactly as entered and never parsed,
compared or used to compute anything.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class Episode(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "episodes_episode"
    __table_args__ = (Index("ix_episodes_episode_person_started", "person_id", "started_at"),)

    title: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class Symptom(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "episodes_symptom"
    __table_args__ = (Index("ix_episodes_symptom_person_at", "person_id", "at"),)

    episode_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("episodes_episode.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime]
    symptom: Mapped[str] = mapped_column(String(64))  # slug from the symptom catalog (symptoms.py)
    label: Mapped[str | None] = mapped_column(String(200))  # free text (required for "other")
    intensity: Mapped[int | None]  # 0..3, as perceived by the user
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class Administration(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "episodes_administration"
    __table_args__ = (Index("ix_episodes_administration_person_at", "person_id", "at"),)

    episode_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("episodes_episode.id", ondelete="SET NULL"), index=True
    )
    at: Mapped[datetime]
    medication_label: Mapped[str] = mapped_column(String(200))
    dose_text: Mapped[str | None] = mapped_column(String(200))  # exactly as entered, never interpreted
    ref_type: Mapped[str | None] = mapped_column(String(64))  # optional entity reference (medication, ...)
    ref_id: Mapped[str | None] = mapped_column(String(128))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
