"""Notes contract implementations: full-text search hits and Thea rule statements (module ``notes``)."""

from __future__ import annotations

from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.notes.models import Note
from app.core.search.contract import SearchHit
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.i18n import format_date, translator
from app.plugins import registry_of

t = translator("app.core.notes")
MODULE = "notes"
DOCTOR_TAG = "arztfrage"  # Thea cards create notes with this tag (thea.md §4)


def note_title(note: Note, length: int = 80) -> str:
    first = (note.text or "").strip().splitlines()[0] if (note.text or "").strip() else ""
    return first[:length] + ("…" if len(first) > length else "")


def _target_url(session: Session, note: Note) -> str:
    try:
        entity = registry_of(session).resolve_entity(session, note.target_type, note.target_id)
    except RuntimeError:
        entity = None
    return entity.url if entity is not None and entity.url else f"/notes?note={quote(note.id)}"


class NoteSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        from app.core.search.index import rank_score
        from app.core.search.index import search as fts_search

        found = fts_search(session, query, person_id=person_id, entity_type="note", limit=50)
        if found is None:
            stmt = select(Note).where(Note.text.ilike(f"%{query}%"))
            if person_id:
                stmt = stmt.where(Note.person_id == person_id)
            notes = [(n, None, 0.5) for n in session.scalars(stmt.limit(50))]
        else:
            notes = [(session.get(Note, row.entity_id), row.snippet, rank_score(row.rank)) for row in found]
        hits: list[SearchHit] = []
        for note, snippet, score in notes:
            if note is None:
                continue
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="note",
                    id=note.id,
                    person_id=note.person_id,
                    title=note_title(note) or t("search.untitled", "de"),
                    snippet=snippet,
                    at=note.updated_at,
                    url=_target_url(session, note),
                    score=score,
                )
            )
        return hits


def _label(note: Note, lang: str) -> str:
    return f"{t('thea.note', lang)} {format_date(note.created_at, lang)}"


def _sources(notes: list[Note], lang: str) -> list[TheaSource]:
    return [
        TheaSource(id=f"Q{i}", kind="entry", ref=TheaEntityRef(type="note", id=n.id, label=_label(n, lang)))
        for i, n in enumerate(notes[:5], start=1)
    ]


def _plural(key: str, count: int) -> str:
    return f"{key}.one" if count == 1 else f"{key}.other"


class NoteThea:
    """Notes page: flagged notes and open doctor questions (counters + sources, never note text)."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        lang = ctx.lang
        person_ids = [ctx.person_id] if ctx.person_id else ctx.person_ids
        if not person_ids:
            return []
        notes = list(
            session.scalars(select(Note).where(Note.person_id.in_(person_ids)).order_by(Note.created_at.desc()))
        )
        out: list[TheaStatement] = []
        flagged = [n for n in notes if n.level == "flagged"]
        questions = [n for n in notes if any(tag.casefold() == DOCTOR_TAG for tag in n.tags or [])]
        family = ctx.person is None
        if flagged:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["flagged", *[n.id for n in flagged]], ctx.data_version),
                    kind="hinweis",
                    text=t(_plural("thea.flagged", len(flagged)), lang, count=len(flagged)),
                    sources=[] if family else _sources(flagged, lang),
                )
            )
        if questions:
            out.append(
                TheaStatement(
                    id=statement_id("arztfrage", MODULE, ["questions", *[n.id for n in questions]], ctx.data_version),
                    kind="arztfrage",
                    text=t(_plural("thea.questions", len(questions)), lang, count=len(questions)),
                    sources=[] if family else _sources(questions, lang),
                )
            )
        if not notes and not family:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["empty"], ctx.data_version),
                    kind="hinweis",
                    text=t("thea.empty", lang),
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        notes = session.scalars(
            select(Note)
            .where(Note.person_id == ctx.person_id, Note.level == "flagged")
            .order_by(Note.created_at.desc())
        )
        facts: list[TheaFact] = []
        for index, note in enumerate(list(notes)[:10], start=1):
            source = TheaSource(
                id=f"Q{index}", kind="entry", ref=TheaEntityRef(type="note", id=note.id, label=_label(note, ctx.lang))
            )
            facts.append(
                TheaFact(
                    id=f"Q{index}",
                    label=t("thea.note", ctx.lang),
                    value=(note.text or "")[:200],
                    at=note.created_at,
                    source=source,
                )
            )
        return facts
