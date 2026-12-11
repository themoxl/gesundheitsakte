"""Thea tables (thea.md §4/§6). Person references are named ``subject_person_id`` (not ``person_id``) on purpose:
chat messages, dismissals and caches must not bump ``person.data_version`` (that would invalidate the caches)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin, utcnow


class TheaDismissal(IdMixin, Base):
    """A statement the user hid - until its fingerprint changes (data_version is part of the id)."""

    __tablename__ = "thea_dismissal"
    __table_args__ = (UniqueConstraint("user_id", "statement_id"),)

    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    statement_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class TheaStatementCache(IdMixin, TimestampMixin, Base):
    """AI statements per context hash + data_version + model (``thea_statement_cache``)."""

    __tablename__ = "thea_statement_cache"

    cache_key: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    subject_person_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True
    )
    module: Mapped[str] = mapped_column(String(64))
    data_version: Mapped[int] = mapped_column(default=0)
    provider_id: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120), default="")
    state: Mapped[str] = mapped_column(String(16), default="queued")  # queued | running | ready | error
    error: Mapped[str | None] = mapped_column(String(80))
    job_id: Mapped[str | None] = mapped_column(String(32))
    statements_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class TheaThread(IdMixin, TimestampMixin, Base):
    """One conversation of a user about one person (``subject_person_id`` None = family, no values)."""

    __tablename__ = "thea_thread"

    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    subject_person_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200), default="")
    archived: Mapped[bool] = mapped_column(default=False)


class TheaMessage(IdMixin, Base):
    __tablename__ = "thea_message"

    thread_id: Mapped[str] = mapped_column(String(32), ForeignKey("thea_thread.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="done")  # done | cancelled | error | refused
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    card_id: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(120))
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class TheaCard(IdMixin, TimestampMixin, Base):
    """A proposal (reminder or doctor's question note). Only the human's "Übernehmen" writes anything."""

    __tablename__ = "thea_card"

    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    subject_person_id: Mapped[str] = mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("thea_thread.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16))  # arztfrage | erinnerung | erfassen
    title: Mapped[str] = mapped_column(String(300))
    details: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(16), default="offen")  # offen | uebernommen | verworfen | veraltet
    statement_id: Mapped[str | None] = mapped_column(String(64))
    result_type: Mapped[str | None] = mapped_column(String(32))
    result_id: Mapped[str | None] = mapped_column(String(32))
    # The record the card is about (the open document, the selected examination): an "arztfrage" note is attached
    # to it, an "erfassen" card leads to reading its values.
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    target_label: Mapped[str | None] = mapped_column(String(300))
    target_url: Mapped[str | None] = mapped_column(String(300))
