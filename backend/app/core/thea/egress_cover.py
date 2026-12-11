"""Follow-up questions without a second egress preview (thea.md §6).

The preview shows what leaves the server. In a conversation the only new thing in a follow-up is usually the
question the person just typed: facts, view text and page image are the ones they already confirmed, and the
earlier answers came from that provider. So a follow-up goes out without the dialog when an earlier package of
the same conversation, sent to the same provider, model and address within ``COVER_TTL``, covers it:

- the system text (instructions, facts, view text) is identical to one already sent,
- every image was already sent,
- every earlier assistant message was sent or received there.

The person's own messages need no cover - they typed them. Anything else (another document, changed values, a
new image, another provider or model, an answer from a local model) brings the preview back. Only hashes are
kept (``ai_egress.context_json["cover"]``), never content.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.contract import AiRequest
from app.core.ai.models import AiEgress
from app.db import utcnow

COVER_TTL = timedelta(hours=12)
PURPOSE = "thea.ask"


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _image_hash(data_base64: str) -> str:
    try:
        return hashlib.sha256(base64.b64decode(data_base64, validate=True)).hexdigest()
    except (binascii.Error, ValueError):
        return _text_hash(data_base64)


def cover_of(request: AiRequest) -> dict[str, list[str]]:
    """What a package hands to the provider, as hashes (stored with the preview)."""
    return {
        "system": [_text_hash(request.system or "")],
        "images": sorted({_image_hash(image.data_base64) for image in request.images}),
        "answers": sorted({_text_hash(m.content) for m in request.messages if m.role == "assistant"}),
    }


def record_answer(row: AiEgress, answer: str) -> None:
    """The answer the provider gave for a sent package: it may appear in the history of the next turn."""
    cover = row.context_json.get("cover")
    if row.status != "sent" or not isinstance(cover, dict):
        return
    answers = sorted({*cover.get("answers", []), _text_hash(answer)})
    row.context_json = {**row.context_json, "cover": {**cover, "answers": answers}}  # reassign: JSON column


def is_covered(session: Session, row: AiEgress, request: AiRequest, *, thread_id: str) -> bool:
    """True if everything in ``request`` already went to the same provider in this conversation."""
    if row.is_local:
        return False
    person = (
        AiEgress.subject_person_id.is_(None)
        if row.subject_person_id is None
        else AiEgress.subject_person_id == row.subject_person_id
    )
    earlier = session.scalars(
        select(AiEgress).where(
            AiEgress.purpose == PURPOSE,
            AiEgress.status == "sent",
            AiEgress.sent_at >= utcnow() - COVER_TTL,
            AiEgress.user_id == row.user_id,
            AiEgress.provider_id == row.provider_id,
            AiEgress.model == row.model,
            AiEgress.url == row.url,
            AiEgress.id != row.id,
            person,
        )
    ).all()
    systems: set[str] = set()
    images: set[str] = set()
    answers: set[str] = set()
    for item in earlier:
        cover = item.context_json.get("cover")
        if item.context_json.get("thread_id") != thread_id or not isinstance(cover, dict):
            continue
        systems.update(cover.get("system", []))
        images.update(cover.get("images", []))
        answers.update(cover.get("answers", []))
    need = cover_of(request)
    return need["system"][0] in systems and set(need["images"]) <= images and set(need["answers"]) <= answers
