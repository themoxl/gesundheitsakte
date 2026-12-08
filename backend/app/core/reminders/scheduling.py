"""Small helpers for periodic background work on top of the job queue (no extra thread).

A periodic task is a *system job* (no person, target ``("system", <job type>)``) that re-enqueues itself
with ``run_after`` when it finishes. Exactly one queued job per type exists at a time:

    ensure_scheduled(session, "reminders.sync_all", at)    # startup / settings change
    schedule_next(session, "reminders.sync_all", at)       # at the end of the handler
    cancel_scheduled(session, "documents.inbox_scan")      # feature switched off

Used by reminders (daily sync, digest), documents (watch folder) and search. Jobs scheduled in the future
are never picked up by ``run_jobs(app)`` in tests, so the schedules stay invisible there.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.jobs.models import Job
from app.core.jobs.service import enqueue
from app.db import utcnow
from app.i18n import DISPLAY_TZ

SYSTEM_TARGET = "system"


def _queued(session: Session, job_type: str) -> list[Job]:
    return list(
        session.scalars(
            select(Job).where(Job.type == job_type, Job.status == "queued").order_by(Job.run_after.is_(None).desc())
        )
    )


def ensure_scheduled(session: Session, job_type: str, run_after: datetime, *, move_earlier: bool = False) -> Job:
    """Make sure one queued job of ``job_type`` exists. ``move_earlier``: pull an existing later run forward."""
    existing = _queued(session, job_type)
    if existing:
        job = existing[0]
        for extra in existing[1:]:  # never more than one queued run
            extra.status = "cancelled"
        if move_earlier and (job.run_after is None or job.run_after > run_after):
            job.run_after = run_after
        return job
    return enqueue(session, job_type, {}, target=(SYSTEM_TARGET, job_type), run_after=run_after, max_attempts=1)


def schedule_next(session: Session, job_type: str, run_after: datetime) -> Job:
    """Called by the running handler: queue the next run (the running job itself does not count)."""
    return ensure_scheduled(session, job_type, run_after)


def cancel_scheduled(session: Session, job_type: str) -> int:
    jobs = _queued(session, job_type)
    for job in jobs:
        job.status = "cancelled"
        job.finished_at = utcnow()
    return len(jobs)


def next_run(session: Session, job_type: str) -> datetime | None:
    jobs = _queued(session, job_type)
    return jobs[0].run_after if jobs else None


def prune_finished(session: Session, job_type: str, older_than: timedelta) -> None:
    """Delete finished rows of a periodic job type (keeps the job table small)."""
    cutoff = utcnow() - older_than
    session.execute(
        delete(Job).where(
            Job.type == job_type, Job.status.in_(("done", "cancelled", "failed")), Job.updated_at < cutoff
        )
    )


def next_local_time(hour: int, minute: int = 0, now: datetime | None = None) -> datetime:
    """Next occurrence of ``hour:minute`` in Europe/Berlin, returned as aware UTC datetime."""
    now = (now or utcnow()).astimezone(DISPLAY_TZ)
    candidate = datetime.combine(now.date(), time(hour % 24, minute % 60), tzinfo=DISPLAY_TZ)
    if candidate <= now:
        candidate = datetime.combine(now.date() + timedelta(days=1), time(hour % 24, minute % 60), tzinfo=DISPLAY_TZ)
    return candidate.astimezone(UTC)


def local_today(now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(DISPLAY_TZ).date()
