"""Demo captures: one capture in review per schema that offers a synthetic ``demo_payload`` (optional hook)."""

from __future__ import annotations

import datetime
import logging

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.capture.checks import generic_checks, merge_checks
from app.core.capture.contract import CaptureContext
from app.core.capture.models import Capture
from app.plugins import registry_of

log = logging.getLogger(__name__)


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Purely fictional data, does not commit; tolerates being called on an empty module."""
    person_id = persons.get("mara") or next(iter(persons.values()), None)
    if person_id is None:
        return
    if session.scalar(select(Capture.id).where(Capture.person_id == person_id).limit(1)) is not None:
        return
    try:
        registry = registry_of(session)
    except RuntimeError:
        return
    for schema in registry.capture_schemas.values():
        ctx = CaptureContext(person_id=person_id, today=today, extra={"method": "llm"}, session=session)
        try:
            payload = schema.demo_payload(ctx)
        except Exception:  # an optional hook must not break the demo
            log.warning("demo_payload of %s failed", schema.kind)
            continue
        if payload is None:
            continue
        try:
            payload = schema.normalize(payload, ctx)
            checks = merge_checks(generic_checks(schema, payload, ctx), schema.checks(payload, ctx))
        except (ValidationError, Exception):
            log.warning("demo capture for %s skipped (checks failed)", schema.kind)
            continue
        session.add(
            Capture(
                person_id=person_id,
                module=schema.module,
                kind=schema.kind,
                schema_version=schema.schema_version,
                payload_json=payload.model_dump(mode="json"),
                extracted_json=payload.model_dump(mode="json"),
                checks_json=[c.model_dump(mode="json") for c in checks],
                status="review",
                method="llm",
                model="demo",
                strategy="text",
            )
        )
