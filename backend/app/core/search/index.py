"""SQLite FTS5 full-text index over document text and notes.

Table ``search_fts`` (virtual, not part of ``Base.metadata`` so Alembic never touches it)::

    entity_type, entity_id, person_id, module, sub   UNINDEXED  (sub = page number for document pages, else 0)
    title, body                                      indexed, tokenizer ``unicode61 remove_diacritics 2``

Kept current automatically:

* notes and document metadata through a Session ``after_flush`` listener (any code path, incl. Thea cards),
* document page text by :func:`index_document`, called by the documents processing job,
* deleting a person removes that person's index entries, including rows deleted by database cascades;
  ``app search-reindex`` rebuilds everything.

The index never leaves the database; snippets are short (``snippet()``), logs contain no text.
"""

from __future__ import annotations

import logging
import re
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain
from typing import Any

from sqlalchemy import event, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

TABLE = "search_fts"
CREATE_SQL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5("
    "entity_type UNINDEXED, entity_id UNINDEXED, person_id UNINDEXED, module UNINDEXED, sub UNINDEXED, "
    "title, body, tokenize = 'unicode61 remove_diacritics 2')"
)
TOKEN_RE = re.compile(r"\w+", re.UNICODE)
MAX_BODY = 200_000  # characters per row (very long OCR text is truncated in the index only)
REINDEX_BATCH = 200  # documents/notes per transaction of a rebuild

_ready: weakref.WeakKeyDictionary[Engine, bool] = weakref.WeakKeyDictionary()


def ensure_fts(connection: Connection) -> bool:
    """Create the FTS table once per engine. Returns ``False`` if FTS5 is not available."""
    engine = connection.engine
    state = _ready.get(engine)
    if state is not None:
        return state
    try:
        connection.execute(text(CREATE_SQL))
        _ready[engine] = True
    except OperationalError:
        log.warning("SQLite FTS5 is not available - full-text search falls back to LIKE")
        _ready[engine] = False
    return _ready[engine]


def fts_query(query: str) -> str | None:
    """User input -> FTS5 MATCH expression: every word as prefix term, all required (AND)."""
    tokens = [t for t in TOKEN_RE.findall(query.lower()) if t]
    if not tokens:
        return None
    return " ".join(f'"{t}"*' for t in tokens[:12])


# --- writing -------------------------------------------------------------------------------------
def _delete(connection: Connection, entity_type: str, entity_id: str, sub: int | None = None) -> None:
    sql = "DELETE FROM search_fts WHERE entity_type = :t AND entity_id = :i"
    params: dict[str, Any] = {"t": entity_type, "i": entity_id}
    if sub is not None:
        sql += " AND sub = :s"
        params["s"] = sub
    connection.execute(text(sql), params)


def _insert(
    connection: Connection,
    entity_type: str,
    entity_id: str,
    person_id: str | None,
    module: str,
    sub: int,
    title: str,
    body: str,
) -> None:
    connection.execute(
        text(
            "INSERT INTO search_fts (entity_type, entity_id, person_id, module, sub, title, body) "
            "VALUES (:t, :i, :p, :m, :s, :title, :body)"
        ),
        {
            "t": entity_type,
            "i": entity_id,
            "p": person_id,
            "m": module,
            "s": sub,
            "title": title,
            "body": body[:MAX_BODY],
        },
    )


def _document_meta(connection: Connection, document: Any) -> None:
    from app.core.documents.providers import KIND_LABEL_DE

    _delete(connection, "document", document.id, 0)
    title = document.title or document.original_filename or ""
    body = " ".join(filter(None, [document.original_filename, KIND_LABEL_DE.get(document.kind, "")]))
    _insert(connection, "document", document.id, document.person_id, "documents", 0, title, body)


def index_document(session: Session, document: Any) -> None:
    """(Re)index metadata and page text of one document. Caller commits."""
    from app.core.documents.models import DocumentPage

    connection = session.connection()
    if not ensure_fts(connection):
        return
    _delete(connection, "document", document.id)
    _document_meta(connection, document)
    pages = session.execute(
        select(DocumentPage.page_no, DocumentPage.text).where(DocumentPage.document_id == document.id)
    ).all()
    title = document.title or document.original_filename or ""
    for page_no, page_text in pages:
        if page_text and page_text.strip():
            _insert(connection, "document", document.id, document.person_id, "documents", page_no, title, page_text)


def _note_row(connection: Connection, note: Any) -> None:
    _delete(connection, "note", note.id)
    tags = " ".join(note.tags or [])
    _insert(connection, "note", note.id, note.person_id, "notes", 0, tags, note.text or "")


def remove_entity(session: Session, entity_type: str, entity_id: str) -> None:
    connection = session.connection()
    if ensure_fts(connection):
        _delete(connection, entity_type, entity_id)


def purge_deleted_persons(connection: Connection) -> None:
    """Remove leftover index entries from older versions that skipped cascaded deletes."""
    connection.execute(
        text("DELETE FROM search_fts WHERE person_id IS NOT NULL AND person_id NOT IN (SELECT id FROM person)")
    )


def reindex_all(
    session: Session, *, checkpoint: Callable[[], None] | None = None, batch_size: int | None = None
) -> dict[str, int]:
    """Rebuild the whole index (job, ``app search-reindex``, API). Caller commits.

    With ``checkpoint`` (e.g. ``session.commit``) the rebuild commits every ``batch_size`` (default
    ``REINDEX_BATCH``) documents/notes and runs the FTS ``optimize`` in its own transaction, so other writers
    (uploads) are not blocked for the whole rebuild. An interrupted rebuild leaves a partial index; running it
    again makes it complete."""
    from app.core.documents.models import Document
    from app.core.notes.models import Note

    batch_size = max(1, batch_size or REINDEX_BATCH)

    def commit() -> None:
        if checkpoint is not None:
            checkpoint()

    if not ensure_fts(session.connection()):
        return {"documents": 0, "notes": 0}
    session.connection().execute(text("DELETE FROM search_fts"))
    document_ids = list(session.scalars(select(Document.id).order_by(Document.id)))
    note_ids = list(session.scalars(select(Note.id).order_by(Note.id)))
    documents = 0
    for start in range(0, len(document_ids), batch_size):
        chunk = document_ids[start : start + batch_size]
        for document in session.scalars(select(Document).where(Document.id.in_(chunk)).order_by(Document.id)):
            index_document(session, document)
            documents += 1
        commit()
    notes = 0
    for start in range(0, len(note_ids), batch_size):
        chunk = note_ids[start : start + batch_size]
        connection = session.connection()  # a commit may hand out another pooled connection
        for note in session.scalars(select(Note).where(Note.id.in_(chunk)).order_by(Note.id)):
            _note_row(connection, note)
            notes += 1
        commit()
    session.connection().execute(text("INSERT INTO search_fts(search_fts) VALUES('optimize')"))
    commit()
    log.info("Search index rebuilt (%d documents, %d notes)", documents, notes)
    return {"documents": documents, "notes": notes}


def index_counts(session: Session) -> dict[str, int]:
    connection = session.connection()
    if not ensure_fts(connection):
        return {}
    rows = connection.execute(text("SELECT entity_type, COUNT(DISTINCT entity_id) FROM search_fts GROUP BY 1")).all()
    return {str(t): int(n) for t, n in rows}


@event.listens_for(Session, "after_flush")
def _sync_index(session: Session, _flush_context: Any) -> None:
    """Keep notes and document metadata in sync with every ORM flush."""
    from app.core.documents.models import Document
    from app.core.notes.models import Note
    from app.core.persons.models import Person

    changed = [obj for obj in chain(session.new, session.dirty) if isinstance(obj, Note | Document)]
    deleted = [obj for obj in session.deleted if isinstance(obj, Note | Document)]
    deleted_persons = [obj.id for obj in session.deleted if isinstance(obj, Person)]
    if not changed and not deleted and not deleted_persons:
        return
    connection = session.connection()
    if not ensure_fts(connection):
        return
    if deleted_persons:
        connection.execute(
            text("DELETE FROM search_fts WHERE person_id = :person_id"),
            [{"person_id": person_id} for person_id in deleted_persons],
        )
    for obj in deleted:
        _delete(connection, "note" if isinstance(obj, Note) else "document", obj.id)
    for obj in changed:
        if isinstance(obj, Note):
            _note_row(connection, obj)
        else:
            _document_meta(connection, obj)


# --- querying ------------------------------------------------------------------------------------
@dataclass
class FtsHit:
    entity_type: str
    entity_id: str
    person_id: str | None
    module: str
    sub: int
    title: str
    snippet: str
    rank: float


def search(
    session: Session, query: str, *, person_id: str | None = None, entity_type: str | None = None, limit: int = 50
) -> list[FtsHit] | None:
    """Best row per entity, ordered by bm25 (title weighted 5x). ``None`` = FTS unavailable."""
    match = fts_query(query)
    connection = session.connection()
    if not ensure_fts(connection):
        return None
    if match is None:
        return []
    sql = (
        "SELECT entity_type, entity_id, person_id, module, sub, title, "
        "snippet(search_fts, 6, '', '', '…', 16) AS snip, bm25(search_fts, 0, 0, 0, 0, 0, 5.0, 1.0) AS rank "
        "FROM search_fts WHERE search_fts MATCH :q"
    )
    params: dict[str, Any] = {"q": match, "lim": limit * 6}
    if person_id is not None:
        sql += " AND person_id = :p"
        params["p"] = person_id
    if entity_type is not None:
        sql += " AND entity_type = :t"
        params["t"] = entity_type
    sql += " ORDER BY rank LIMIT :lim"
    try:
        rows = connection.execute(text(sql), params).all()
    except OperationalError:
        log.warning("Full-text query failed (syntax)")
        return []
    best: dict[tuple[str, str], FtsHit] = {}
    for row in rows:
        key = (str(row[0]), str(row[1]))
        if key in best:
            continue
        best[key] = FtsHit(
            entity_type=key[0],
            entity_id=key[1],
            person_id=row[2],
            module=str(row[3]),
            sub=int(row[4] or 0),
            title=str(row[5] or ""),
            snippet=" ".join(str(row[6] or "").split()),
            rank=float(row[7]),
        )
        if len(best) >= limit:
            break
    return list(best.values())


def rank_score(rank: float) -> float:
    """bm25 (negative, lower = better) -> score in 0..1 (higher = better)."""
    value = -rank if rank < 0 else 0.0
    return round(value / (1.0 + value), 4)
