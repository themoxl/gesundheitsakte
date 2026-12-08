"""Capture services shared by the API and the extraction job: context, normalise + checks, learning on apply."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.auth.models import User
from app.core.capture.checks import generic_checks, merge_checks
from app.core.capture.contract import CaptureContext, CaptureSchema
from app.core.capture.models import Capture
from app.core.documents.models import Document
from app.core.documents.service import get_document_text
from app.core.settings.service import get_setting
from app.errors import ApiError, bad_request
from app.i18n import normalize_lang
from app.plugins import Registry

log = logging.getLogger(__name__)


def schema_for(registry: Registry, kind: str) -> CaptureSchema[Any]:
    schema = registry.capture_schemas.get(kind)
    if schema is None:
        raise bad_request("unknown_capture_kind", f"No capture schema {kind!r}")
    return schema


def build_context(session: Session, user: User | None, capture: Capture) -> CaptureContext:
    text = None
    if capture.document_id and session.get(Document, capture.document_id) is not None:
        text = get_document_text(session, capture.document_id)
    lang = normalize_lang(get_setting(session, "language", user.id if user else None))
    return CaptureContext(
        person_id=capture.person_id,
        user=user,
        document_id=capture.document_id,
        document_text=text,
        lang=lang,
        today=date.today(),
        extra={"capture_id": capture.id, "method": capture.method},
        session=session,
    )


def invalid_payload(exc: ValidationError) -> ApiError:
    return ApiError(
        422,
        "invalid_payload",
        "Payload does not match the capture schema",
        errors=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()],
    )


def run_checks(session: Session, registry: Registry, user: User | None, capture: Capture) -> None:
    """Validate, normalise and check ``capture.payload_json`` in place (status -> review)."""
    schema = schema_for(registry, capture.kind)
    ctx = build_context(session, user, capture)
    try:
        payload = schema.parse(capture.payload_json)
    except ValidationError as exc:
        raise invalid_payload(exc) from exc
    payload = schema.normalize(payload, ctx)
    capture.payload_json = payload.model_dump(mode="json")
    checks = merge_checks(generic_checks(schema, payload, ctx), schema.checks(payload, ctx))
    capture.checks_json = [c.model_dump(mode="json") for c in checks]
    capture.status = "review"
    capture.error = None


def learn_from_corrections(session: Session, schema: CaptureSchema[Any], capture: Capture, ctx: CaptureContext) -> bool:
    """Call ``schema.learn`` when the confirmed payload differs from the AI extraction. Never raises."""
    if not capture.extracted_json or capture.extracted_json == capture.payload_json:
        return False
    try:
        with session.begin_nested():
            schema.learn(schema.parse(capture.extracted_json), schema.parse(capture.payload_json), ctx, session)
    except Exception as exc:  # learning must never block the apply
        log.warning("Capture schema %s learn() failed (%s)", schema.kind, type(exc).__name__)
        return False
    return True
