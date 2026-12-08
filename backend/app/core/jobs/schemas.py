from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from app.schemas import ApiModel

JobStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class JobRead(ApiModel):
    id: str
    type: str
    status: JobStatus
    target_type: str | None
    target_id: str | None
    person_id: str | None
    attempts: int
    max_attempts: int
    error: str | None
    result: dict[str, Any] | None
    run_after: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
