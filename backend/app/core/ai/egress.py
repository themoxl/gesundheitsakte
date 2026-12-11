"""Egress preview ("Ausgangsvorschau", plan.md §8): no cloud call without the user having seen the exact payload.

1. ``create_preview`` builds the vendor body for an :class:`AiRequest`, stores it with ``sha256`` and a TTL
   (10 min) and returns what the UI shows (messages, schema, image thumbnails + hashes, exact payload).
2. The user confirms; the caller passes ``preview_id`` + ``sha256`` to ``confirm`` (checks owner, purpose,
   person, context, TTL, hash - otherwise ``409 preview_stale``).
3. ``send`` posts exactly the stored body (byte for byte) and then deletes body and display data.

Local providers may use previews too (``requires_confirmation`` is then false) but do not need them.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.ai.contract import AiChatResult, AiExtractResult, AiRequest, ProviderError
from app.core.ai.models import AiEgress, AiProviderConfig
from app.core.ai.netpolicy import host_of
from app.core.ai.providers import HttpProvider, PreparedCall
from app.core.ai.schemas import AiPreviewRead, EgressImageInfo, EgressMessageInfo, EgressProviderInfo
from app.core.ai.service import build_provider, ensure_allowed
from app.core.auth.deps import can_access_person
from app.core.auth.models import User
from app.db import utcnow
from app.errors import ApiError, not_found

log = logging.getLogger("app.ai")

PREVIEW_TTL = timedelta(minutes=10)
THUMB_SIZE = (240, 240)


def payload_hash(method: str, url: str, body_text: str) -> str:
    return hashlib.sha256(f"{method} {url}\n{body_text}".encode()).hexdigest()


def _thumbnail(data_base64: str) -> tuple[str | None, int, str]:
    try:
        raw = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError):
        return None, 0, ""
    digest = hashlib.sha256(raw).hexdigest()
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as image:
            image.thumbnail(THUMB_SIZE)
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=70)
        thumb = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:  # not an image we can read - no thumbnail
        thumb = None
    return thumb, len(raw), digest


def _display_payload(body_text: str, images: list[tuple[str, str]]) -> str:
    """Pretty payload with base64 image data replaced by ``<Bild n: sha256 …, n Bytes>`` placeholders."""
    replacements = {data: f"<Bild {i + 1}: sha256 {digest[:16]}…>" for i, (data, digest) in enumerate(images)}

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, str):
            for data, placeholder in replacements.items():
                if data and data in node:
                    node = node.replace(data, placeholder)
            return node
        return node

    return json.dumps(walk(json.loads(body_text)), ensure_ascii=False, indent=2)


def purge_expired(session: Session) -> None:
    """Clear the payloads of expired previews, including confirmed requests waiting for a worker."""
    session.execute(
        update(AiEgress)
        .where(AiEgress.status.in_(("pending", "confirmed")), AiEgress.expires_at <= utcnow())
        .values(status="expired", body_text=None, display_json=None, context_json={})
    )


def create_preview(
    session: Session,
    *,
    provider: HttpProvider,
    request: AiRequest,
    purpose: str,
    person_id: str | None,
    user_id: str | None,
    context: dict[str, Any] | None = None,
) -> AiEgress:
    """Store the exact outgoing body of ``request`` for ``provider``. Caller commits."""
    purge_expired(session)
    prepared: PreparedCall = provider.prepare(request)
    body_text = prepared.body_text()
    images: list[EgressImageInfo] = []
    image_hashes: list[tuple[str, str]] = []
    for image in request.images:
        thumb, size, digest = _thumbnail(image.data_base64)
        images.append(EgressImageInfo(label=image.label, mime=image.mime, bytes=size, sha256=digest, thumbnail=thumb))
        image_hashes.append((image.data_base64, digest))
    display = {
        "system": provider.system_text(request, prepared.native_schema),
        "messages": [
            EgressMessageInfo(role=m.role, text=m.content).model_dump(by_alias=True)
            for m in request.messages
            if m.role != "system"
        ],
        "images": [i.model_dump(by_alias=True) for i in images],
        "schema": request.output_schema,
        "payload": _display_payload(body_text, image_hashes),
    }
    row = AiEgress(
        expires_at=utcnow() + PREVIEW_TTL,
        status="pending",
        purpose=purpose,
        subject_person_id=person_id,
        user_id=user_id,
        provider_id=provider.id,
        provider_kind=provider.kind,
        is_local=provider.is_local,
        model=prepared.model,
        method=prepared.method,
        url=prepared.url,
        task=prepared.task,
        structured=prepared.structured,
        sha256=payload_hash(prepared.method, prepared.url, body_text),
        bytes_out=len(body_text.encode("utf-8")),
        body_text=body_text,
        display_json=display,
        context_json=context or {},
    )
    session.add(row)
    session.flush()
    log.info("Egress preview %s created (%s, %d bytes)", row.id, purpose, row.bytes_out)
    return row


def preview_read(session: Session, row: AiEgress, *, covered: bool = False) -> AiPreviewRead:
    """``covered``: an earlier confirmed package already holds everything in this one (Thea follow-ups)."""
    display = row.display_json or {}
    config = session.get(AiProviderConfig, row.provider_id) if row.provider_id else None
    return AiPreviewRead(
        id=row.id,
        sha256=row.sha256,
        expires_at=row.expires_at,
        purpose=row.purpose,
        person_id=row.subject_person_id,
        provider=EgressProviderInfo(
            id=row.provider_id,
            name=config.name if config else row.provider_kind,
            kind=row.provider_kind,
            model=row.model,
            is_local=row.is_local,
            host=host_of(row.url),
        ),
        method=row.method,
        url=row.url,
        task=row.task,
        bytes=row.bytes_out,
        system=display.get("system", ""),
        messages=[EgressMessageInfo.model_validate(m) for m in display.get("messages", [])],
        images=[EgressImageInfo.model_validate(i) for i in display.get("images", [])],
        schema=display.get("schema"),
        payload_text=display.get("payload", ""),
        requires_confirmation=not row.is_local and not covered,
    )


def stale(message: str = "The preview expired or does not match; create a new preview") -> ApiError:
    return ApiError(409, "preview_stale", message)


def confirm(
    session: Session,
    *,
    preview_id: str,
    sha256: str,
    user_id: str | None,
    purpose: str,
    person_id: str | None,
    context: dict[str, Any] | None = None,
) -> AiEgress:
    """Validate the user's confirmation; marks the preview ``confirmed``. Caller commits."""
    row = session.get(AiEgress, preview_id)
    if row is None:
        raise not_found("preview")
    if row.user_id != user_id or row.purpose != purpose or row.subject_person_id != person_id:
        raise stale("The preview belongs to another request")
    if row.status != "pending" or row.body_text is None:
        raise stale("The preview was already used or expired")
    if row.expires_at <= utcnow():
        raise stale("The preview expired")
    if row.sha256 != sha256 or payload_hash(row.method, row.url, row.body_text) != sha256:
        raise stale("The confirmed hash does not match the stored payload")
    for key, value in (context or {}).items():
        if row.context_json.get(key) != value:
            raise stale("The preview was created for different content")
    row.status, row.confirmed_at = "confirmed", utcnow()
    row.display_json = None
    return row


async def send(session: Session, row: AiEgress) -> AiChatResult | AiExtractResult:
    """Send exactly the stored body of a confirmed preview. Re-checks "Nur lokal" at send time."""
    if row.status != "confirmed" or row.body_text is None or row.expires_at <= utcnow():
        raise ProviderError("preview_stale", "Die bestätigte Vorschau ist nicht mehr verfügbar.")
    owner = session.get(User, row.user_id) if row.user_id is not None else None
    person_id = row.subject_person_id
    if (
        owner is None
        or not owner.is_active
        or (person_id is not None and not can_access_person(session, owner, person_id))
    ):
        row.status, row.body_text, row.display_json = "failed", None, None
        row.context_json = {}
        raise ProviderError("preview_access_revoked", "Der Zugriff für diese Vorschau wurde entzogen.")
    config = session.get(AiProviderConfig, row.provider_id) if row.provider_id else None
    if config is None or not config.enabled:
        raise ProviderError("provider_missing", "Der KI-Anbieter dieser Vorschau ist nicht mehr eingerichtet.")
    provider = build_provider(session, config, purpose=row.purpose, person_id=row.subject_person_id, egress_id=row.id)
    ensure_allowed(session, provider, row.subject_person_id)
    prepared = PreparedCall(
        method=row.method,
        url=row.url,
        body={},
        task=row.task,  # type: ignore[arg-type]
        model=row.model,
        structured=row.structured,
        native_schema=True,
    )
    try:
        result = await provider.send(prepared, body_text=row.body_text)
    except ProviderError as exc:
        if not exc.retryable:  # a retry (job backoff) may send the same body again
            row.status = "failed"
            row.body_text, row.display_json = None, None
        raise
    row.status, row.sent_at = "sent", utcnow()
    row.body_text, row.display_json = None, None
    log.info("Egress %s sent (%s)", row.id, row.purpose)
    return result
