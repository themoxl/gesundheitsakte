"""Reminder sync and services: turn ``ReminderProvider`` specs into rows (idempotent via ``(person, module, key)``).

Rules: a new spec creates an ``open`` reminder; for an existing *open/snoozed* reminder title/due date are
updated; done/dismissed reminders are left alone (the user decided). A generated open reminder whose spec
disappeared is marked ``dismissed``. Snoozed reminders whose ``snoozed_until`` has passed open again.

=================================================  ===============================================
``sync_reminders(session, registry, person_id)``   sync one person (modules call this)
``sync_all(session, registry)``                    all persons (daily job, startup, admin endpoint)
``reminder_counts(session, person_ids, now)``      open / due soon / overdue / snoozed / done / dismissed
``complete(session, reminder)``                    mark done; a manual repeating reminder gets its next date
=================================================  ===============================================
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jobs.contract import JobContext
from app.core.persons.models import Person
from app.core.reminders.models import Reminder
from app.core.reminders.scheduling import ensure_scheduled, next_local_time, prune_finished, schedule_next
from app.core.settings.service import get_setting, set_setting
from app.db import new_id, utcnow
from app.plugins import Registry

log = logging.getLogger(__name__)

SYNC_JOB = "reminders.sync_all"
DIGEST_JOB = "reminders.digest"
SYNC_HOUR, SYNC_MINUTE = 3, 30
DEFAULT_DUE_SOON_DAYS = 14


def sync_reminders(session: Session, registry: Registry, person_id: str) -> int:
    """Sync all providers for one person. Returns the number of created reminders. Caller commits."""
    created = 0
    for provider in registry.reminder_providers:
        try:
            specs = provider.generate(session, person_id)
        except Exception:
            log.exception("Reminder provider %s failed", provider.module)
            continue
        existing = {
            r.key: r
            for r in session.scalars(
                select(Reminder).where(Reminder.person_id == person_id, Reminder.source_module == provider.module)
            )
        }
        seen: set[str] = set()
        for spec in specs:
            if spec.key in seen:
                continue
            seen.add(spec.key)
            row = existing.get(spec.key)
            if row is None:
                session.add(
                    Reminder(
                        person_id=person_id,
                        source_module=provider.module,
                        key=spec.key,
                        origin="generated",
                        title=spec.title,
                        details=spec.details,
                        due_at=spec.due_at,
                        rrule=spec.rrule,
                        target_type=spec.target.type if spec.target else None,
                        target_id=spec.target.id if spec.target else None,
                    )
                )
                created += 1
            elif row.status in ("open", "snoozed") and (row.title, row.details, row.due_at, row.rrule) != (
                spec.title,
                spec.details,
                spec.due_at,
                spec.rrule,
            ):
                row.title, row.details, row.due_at, row.rrule = spec.title, spec.details, spec.due_at, spec.rrule
        for key, row in existing.items():
            if key not in seen and row.origin == "generated" and row.status in ("open", "snoozed"):
                row.status = "dismissed"
    wake_snoozed(session, [person_id])
    session.flush()
    return created


def sync_all(session: Session, registry: Registry, person_ids: list[str] | None = None) -> dict[str, int]:
    """Sync every person (or the given ones). Caller commits."""
    ids = person_ids if person_ids is not None else list(session.scalars(select(Person.id)))
    created = 0
    for person_id in ids:
        created += sync_reminders(session, registry, person_id)
    set_setting(session, "reminders.last_sync", {"at": utcnow().isoformat(), "persons": len(ids), "created": created})
    log.info("Reminder sync: %d persons, %d new reminders", len(ids), created)
    return {"persons": len(ids), "created": created}


def wake_snoozed(session: Session, person_ids: list[str] | None, now: datetime | None = None) -> int:
    """Snoozed reminders whose ``snoozed_until`` passed become ``open`` again. Caller commits."""
    now = now or utcnow()
    query = select(Reminder).where(Reminder.status == "snoozed", Reminder.snoozed_until <= now)
    if person_ids is not None:
        query = query.where(Reminder.person_id.in_(person_ids))
    rows = list(session.scalars(query))
    for row in rows:
        row.status, row.snoozed_until = "open", None
    return len(rows)


def due_soon_days(session: Session) -> int:
    value = get_setting(session, "reminders.due_soon_days", default=DEFAULT_DUE_SOON_DAYS)
    return value if isinstance(value, int) and 1 <= value <= 365 else DEFAULT_DUE_SOON_DAYS


def reminder_counts(session: Session, person_ids: list[str] | None, now: datetime | None = None) -> dict[str, int]:
    """``open`` counts all open ones; ``overdue``/``due_soon`` are subsets of ``open``."""
    now = now or utcnow()
    soon = now + timedelta(days=due_soon_days(session))
    base = select(Reminder)
    if person_ids is not None:
        base = base.where(Reminder.person_id.in_(person_ids))
    sub = base.subquery()
    by_status = dict(session.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all())
    overdue = (
        session.scalar(select(func.count()).select_from(sub).where(sub.c.status == "open", sub.c.due_at < now)) or 0
    )
    due_soon = (
        session.scalar(
            select(func.count())
            .select_from(sub)
            .where(sub.c.status == "open", sub.c.due_at >= now, sub.c.due_at < soon)
        )
        or 0
    )
    return {
        "open": by_status.get("open", 0),
        "due_soon": due_soon,
        "overdue": overdue,
        "snoozed": by_status.get("snoozed", 0),
        "done": by_status.get("done", 0),
        "dismissed": by_status.get("dismissed", 0),
    }


def next_occurrence(rrule: str, after: datetime) -> datetime | None:
    """Next date of an RFC 5545 RRULE after ``after`` (``None`` when the rule ends)."""
    from dateutil.rrule import rrulestr

    rule = rrulestr(rrule, dtstart=after)
    following = rule.after(after, inc=False)  # pyright: ignore[reportAttributeAccessIssue]
    return following if isinstance(following, datetime) else None


def validate_rrule(rrule: str) -> str:
    from dateutil.rrule import rrulestr

    value = rrule.strip()
    if value.upper().startswith("RRULE:"):
        value = value[6:]
    try:
        rrulestr(value, dtstart=utcnow())
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid rrule") from exc
    return value


def complete(session: Session, reminder: Reminder) -> Reminder | None:
    """Mark done. A manual reminder with ``rrule`` gets its next occurrence as a new open reminder."""
    reminder.status, reminder.snoozed_until, reminder.done_at = "done", None, utcnow()
    if reminder.origin != "manual" or not reminder.rrule:
        return None
    following = next_occurrence(reminder.rrule, reminder.due_at)
    if following is None:
        return None
    nxt = Reminder(
        person_id=reminder.person_id,
        source_module=reminder.source_module,
        key=new_id(),
        origin="manual",
        target_type=reminder.target_type,
        target_id=reminder.target_id,
        title=reminder.title,
        details=reminder.details,
        due_at=following,
        rrule=reminder.rrule,
    )
    session.add(nxt)
    session.flush()
    return nxt


# --- periodic jobs ---------------------------------------------------------------------------------
def sync_job(ctx: JobContext) -> dict[str, Any] | None:
    session = ctx.session
    try:
        return sync_all(session, ctx.registry)
    finally:
        schedule_next(session, SYNC_JOB, next_local_time(SYNC_HOUR, SYNC_MINUTE))
        prune_finished(session, SYNC_JOB, timedelta(days=7))


def schedule_on_startup(session: Session) -> None:
    """Startup: a sync shortly after start (then daily at 03:30) and the digest if enabled."""
    from app.core.reminders.notify import schedule_digest

    ensure_scheduled(session, SYNC_JOB, utcnow() + timedelta(seconds=30), move_earlier=True)
    schedule_digest(session)
    session.commit()
