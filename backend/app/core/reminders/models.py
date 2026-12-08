from __future__ import annotations

from datetime import datetime

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

REMINDER_STATUSES = ("open", "done", "snoozed", "dismissed")  # offen | erledigt | verschoben | verworfen


class Reminder(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "reminder"
    __table_args__ = (UniqueConstraint("person_id", "source_module", "key"),)

    source_module: Mapped[str] = mapped_column(String(64))  # plugin name, "manual" or "thea"
    key: Mapped[str] = mapped_column(String(200))  # idempotency key from ReminderSpec (or new_id() for manual)
    origin: Mapped[str] = mapped_column(String(16), default="generated")  # generated | manual | thea
    target_type: Mapped[str | None] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(300))
    details: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(index=True)
    rrule: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    snoozed_until: Mapped[datetime | None]
    done_at: Mapped[datetime | None]


class ReminderChannel(IdMixin, TimestampMixin, Base):
    """An Apprise notification target (ntfy, Gotify, Telegram, e-mail ...) for the daily digest.

    The URL usually contains a secret token: it is only readable by admins through the reminders API (masked)
    and never part of the structured export. Not stored in ``app_setting`` because members can read global
    settings.
    """

    __tablename__ = "reminder_channel"

    label: Mapped[str] = mapped_column(String(120), default="")
    url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=True)
    last_sent_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(300))
