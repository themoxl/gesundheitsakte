"""Explicit context from the journal and notes on objects the user is looking at."""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.notes.models import Note
from app.core.settings.service import get_setting
from app.core.thea.contract import ResolvedTheaContext, TheaEntityRef, TheaFact, TheaSource

JOURNAL_CONTEXT_MODULES = frozenset({"vitals", "trends", "ecg"})
MAX_JOURNAL_FACTS = 15
MAX_SELECTION_NOTES = 4
NOTE_TARGETS = frozenset({"vital_measurement", "observation", "ecg_exam"})


def journal_context(session: Session, resolved: ResolvedTheaContext) -> ResolvedTheaContext | None:
    """Only a chosen person's explicit chart/exam period; not unrelated family or default pages."""
    date_range = resolved.ctx.range
    if (
        resolved.person is None
        or resolved.module not in JOURNAL_CONTEXT_MODULES
        or date_range is None
        or (date_range.from_ is None and date_range.to is None)
    ):
        return None
    disabled = get_setting(session, "thea.modules", resolved.user.id) or {}
    if isinstance(disabled, dict) and disabled.get("journal") is False:
        return None
    selection = resolved.selection if resolved.selection and resolved.selection.type == "journal_event" else None
    return replace(
        resolved,
        selection=selection,
        entities=[entity for entity in resolved.entities if entity.type == "journal_event"],
    )


def selection_note_facts(session: Session, resolved: ResolvedTheaContext) -> list[TheaFact]:
    """Only attached notes of one selected, resolved entity owned by this person; no global note search."""
    selected = resolved.selection
    if (
        resolved.person_id is None
        or selected is None
        or selected.person_id != resolved.person_id
        or selected.type not in NOTE_TARGETS
    ):
        return []
    out: list[TheaFact] = []
    for note in session.scalars(
        select(Note)
        .where(Note.person_id == resolved.person_id, Note.target_type == selected.type, Note.target_id == selected.id)
        .order_by(Note.updated_at.desc())
        .limit(MAX_SELECTION_NOTES)
    ):
        if not note.text.strip():
            continue
        qid = f"Q{len(out) + 1}"
        label = "Eigene Notiz zum ausgewählten Eintrag" if resolved.lang == "de" else "User note on the selected entry"
        out.append(
            TheaFact(
                id=qid,
                label=label,
                value=note.text[:1000],
                at=note.created_at,
                source=TheaSource(
                    id=qid,
                    kind="entry",
                    ref=TheaEntityRef(type="note", id=note.id, label=label, url=f"/notes?note={note.id}"),
                    locator=", ".join(note.tags) if note.tags else None,
                ),
            )
        )
    return out
