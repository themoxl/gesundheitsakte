"""Job contract. Plugins register handlers via ``Plugin(job_handlers={"<plugin>.<action>": handler})``.

A handler receives a :class:`JobContext` (fresh session, payload, target) and returns an optional JSON
result dict. The runner commits after success. Raise :class:`PermanentJobError` for errors that a retry
cannot fix (corrupt file); any other exception is retried with backoff up to ``max_attempts``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.config import Settings
    from app.plugins import Registry


class PermanentJobError(Exception):
    """Fail the job immediately, no retry. The message is stored (keep it free of health values)."""


@dataclass
class JobContext:
    job_id: str
    type: str
    payload: dict[str, Any]
    target_type: str | None
    target_id: str | None
    person_id: str | None
    attempt: int
    session: Session
    settings: Settings
    registry: Registry
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("app.jobs"))


JobHandler = Callable[[JobContext], "dict[str, Any] | None"]
