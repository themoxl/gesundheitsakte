"""Job queue: enqueue from anywhere, run in the in-process worker thread (plan.md §2)."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.jobs.models import Job
from app.db import Database, utcnow

log = logging.getLogger("app.jobs")

_WAKE = threading.Event()


def enqueue(
    session: Session,
    job_type: str,
    payload: dict[str, Any] | None = None,
    target: tuple[str, str] | None = None,
    *,
    person_id: str | None = None,
    max_attempts: int = 3,
    run_after: datetime | None = None,
    dedupe: bool = False,
) -> Job:
    """Add a job to the session (the caller commits). ``dedupe=True`` returns an existing queued/running
    job with the same type and target instead of adding a new one."""
    if dedupe and target is not None:
        existing = session.scalar(
            select(Job).where(
                Job.type == job_type,
                Job.target_type == target[0],
                Job.target_id == target[1],
                Job.status.in_(("queued", "running")),
            )
        )
        if existing is not None:
            return existing
    job = Job(
        type=job_type,
        payload=payload or {},
        target_type=target[0] if target else None,
        target_id=target[1] if target else None,
        person_id=person_id,
        max_attempts=max_attempts,
        run_after=run_after,
    )
    session.add(job)
    session.flush()
    _WAKE.set()
    return job


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(300, 5 * 2 ** max(0, attempts - 1)))


class JobRunner:
    """Claims and runs jobs. Used by the worker thread and synchronously by tests (``run_until_idle``)."""

    def __init__(self, db: Database, registry: Any, settings: Any) -> None:
        self.db = db
        self.registry = registry
        self.settings = settings

    def recover_stale(self) -> int:
        """Jobs left ``running`` by a crash are queued again (called at startup)."""
        with self.db.session() as session:
            result = session.execute(update(Job).where(Job.status == "running").values(status="queued"))
            session.commit()
            return getattr(result, "rowcount", 0) or 0

    def claim_next(self) -> str | None:
        with self.db.session() as session:
            for _ in range(5):
                now = utcnow()
                job_id = session.scalar(
                    select(Job.id)
                    .where(Job.status == "queued", or_(Job.run_after.is_(None), Job.run_after <= now))
                    .order_by(Job.created_at)
                    .limit(1)
                )
                if job_id is None:
                    return None
                result = session.execute(
                    update(Job)
                    .where(Job.id == job_id, Job.status == "queued")
                    .values(status="running", attempts=Job.attempts + 1, started_at=now, updated_at=now)
                )
                session.commit()
                if getattr(result, "rowcount", 0) == 1:
                    return job_id
            return None

    def run_job(self, job_id: str) -> None:
        with self.db.session() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            handler = self.registry.job_handlers.get(job.type)
            if handler is None:
                job.status, job.error, job.finished_at = "failed", f"unknown job type {job.type!r}", utcnow()
                session.commit()
                log.warning("Job %s has unknown type %s", job.id, job.type)
                return
            ctx = JobContext(
                job_id=job.id,
                type=job.type,
                payload=dict(job.payload or {}),
                target_type=job.target_type,
                target_id=job.target_id,
                person_id=job.person_id,
                attempt=job.attempts,
                session=session,
                settings=self.settings,
                registry=self.registry,
            )
            try:
                result = handler(ctx)
            except Exception as exc:
                session.rollback()
                self._failed(session, job_id, exc)
                return
            job = session.get(Job, job_id)
            if job is not None:
                job.status, job.result, job.error, job.finished_at = "done", result, None, utcnow()
            session.commit()
            log.info("Job %s (%s) done", job_id, ctx.type)

    def _failed(self, session: Session, job_id: str, exc: Exception) -> None:
        job = session.get(Job, job_id)
        if job is None:
            return
        job.error = f"{type(exc).__name__}: {exc}"[:2000]
        permanent = isinstance(exc, PermanentJobError)
        if not permanent and job.attempts < job.max_attempts:
            job.status = "queued"
            job.run_after = utcnow() + _backoff(job.attempts)
        else:
            job.status = "failed"
            job.finished_at = utcnow()
        session.commit()
        log.warning("Job %s (%s) failed (%s), status %s", job.id, job.type, type(exc).__name__, job.status)
        log.debug("Job failure details", exc_info=exc)

    def run_until_idle(self, max_jobs: int = 1000) -> int:
        """Run queued jobs until none is due. Returns the number of jobs run (tests use this)."""
        count = 0
        while count < max_jobs:
            job_id = self.claim_next()
            if job_id is None:
                break
            self.run_job(job_id)
            count += 1
        return count


class JobWorker(threading.Thread):
    """Background thread polling the job table."""

    def __init__(self, runner: JobRunner, poll_seconds: float = 1.0) -> None:
        super().__init__(name="job-worker", daemon=True)
        self.runner = runner
        self.poll_seconds = poll_seconds
        self._stop_event = threading.Event()

    def run(self) -> None:
        log.info("Job worker started")
        while not self._stop_event.is_set():
            try:
                ran = self.runner.run_until_idle(max_jobs=20)
            except Exception:  # pragma: no cover - keep the worker alive
                log.exception("Job worker loop error")
                ran = 0
            if ran == 0:
                _WAKE.wait(self.poll_seconds)
                _WAKE.clear()
        log.info("Job worker stopped")

    def stop(self, timeout: float = 10.0) -> None:
        self._stop_event.set()
        _WAKE.set()
        self.join(timeout)
