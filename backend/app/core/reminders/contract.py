"""Reminder contract (plan.md §11). Modules register ``ReminderProvider`` objects; the reminders core
syncs their specs into ``reminder`` rows, idempotent via ``(person_id, source_module, key)``."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from sqlalchemy.orm import Session

from app.schemas import ApiModel, EntityRef


class ReminderSpec(ApiModel):
    """What should exist. ``key`` is stable for the same real-world obligation, e.g.
    ``"checkup:hautkrebs:2027"`` or ``"pharmacy:expiry:<item id>"``."""

    key: str
    title: str
    due_at: datetime
    details: str | None = None
    target: EntityRef | None = None
    rrule: str | None = None


@runtime_checkable
class ReminderProvider(Protocol):
    module: str

    def generate(self, session: Session, person_id: str) -> list[ReminderSpec]:
        """Return all reminders that should currently exist for ``person_id``. Read-only, deterministic."""
        ...
