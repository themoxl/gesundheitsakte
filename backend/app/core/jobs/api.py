from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, accessible_person_ids
from app.core.auth.models import User
from app.core.jobs.models import Job
from app.core.jobs.schemas import JobRead, JobStatus
from app.db import SessionDep
from app.errors import conflict, not_found
from app.schemas import Page

router = APIRouter()


def _visible(session: Session, user: User, job: Job) -> bool:
    ids = accessible_person_ids(session, user)
    return ids is None or (job.person_id is not None and job.person_id in ids)


@router.get("", response_model=Page[JobRead])
def list_jobs(
    user: CurrentUser,
    session: SessionDep,
    status: JobStatus | None = None,
    type: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    person_id: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[JobRead]:
    query = select(Job)
    ids = accessible_person_ids(session, user)
    if ids is not None:
        query = query.where(Job.person_id.in_(ids))
    for column, value in (
        (Job.status, status),
        (Job.type, type),
        (Job.target_type, target_type),
        (Job.target_id, target_id),
        (Job.person_id, person_id),
    ):
        if value is not None:
            query = query.where(column == value)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Job.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[JobRead.model_validate(j) for j in rows], total=total)


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: str, user: CurrentUser, session: SessionDep) -> JobRead:
    job = session.get(Job, job_id)
    if job is None or not _visible(session, user, job):
        raise not_found("job")
    return JobRead.model_validate(job)


@router.post("/{job_id}/retry", response_model=JobRead)
def retry_job(job_id: str, user: CurrentUser, session: SessionDep) -> JobRead:
    job = session.get(Job, job_id)
    if job is None or not _visible(session, user, job):
        raise not_found("job")
    if job.status not in ("failed", "cancelled"):
        raise conflict("job_not_failed", "Only failed or cancelled jobs can be retried")
    job.status, job.attempts, job.error, job.run_after, job.finished_at = "queued", 0, None, None, None
    session.commit()
    return JobRead.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobRead)
def cancel_job(job_id: str, user: CurrentUser, session: SessionDep) -> JobRead:
    job = session.get(Job, job_id)
    if job is None or not _visible(session, user, job):
        raise not_found("job")
    if job.status != "queued":
        raise conflict("job_not_queued", "Only queued jobs can be cancelled")
    job.status = "cancelled"
    session.commit()
    return JobRead.model_validate(job)
