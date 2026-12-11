"""Contract implementations of the documents core: timeline, search, export, entity types."""

from __future__ import annotations

from datetime import UTC, datetime, time
from urllib.parse import quote

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.documents.models import Document, DocumentPage
from app.core.export.contract import model_rows
from app.core.search.contract import SearchHit
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType, ResolvedEntity
from app.schemas import EntityRef

KIND_LABEL_DE = {
    "lab_report": "Laborbefund",
    "letter": "Arztbrief",
    "examination_report": "Untersuchungsbefund",
    "imaging_report": "Befund Bildgebung",
    "vaccination_record": "Impfpass",
    "prescription": "Rezept",
    "medication_plan": "Medikationsplan",
    "allergy_pass": "Allergiepass",
    "sick_note": "Krankschreibung",
    "invoice": "Rechnung",
    "photo": "Foto",
    "other": "Dokument",
}


def _event_time(document: Document) -> tuple[datetime, str]:
    if document.document_date is not None:
        return datetime.combine(document.document_date, time(12, 0), tzinfo=UTC), "date"
    return document.created_at, "datetime"


class DocumentTimeline:
    module = "documents"

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None):
        events: list[TimelineEvent] = []
        for document in session.scalars(select(Document).where(Document.person_id == person_id)):
            at, precision = _event_time(document)
            if (start and at < start) or (end and at >= end):
                continue
            events.append(
                TimelineEvent(
                    id=f"documents:document:{document.id}",
                    person_id=person_id,
                    module="documents",
                    kind=document.kind,
                    at=at,
                    precision=precision,  # type: ignore[arg-type]
                    title=document.title or KIND_LABEL_DE.get(document.kind, "Dokument"),
                    summary=KIND_LABEL_DE.get(document.kind),
                    icon="document",
                    ref=EntityRef(type="document", id=document.id, label=document.title),
                    url=f"/documents/{document.id}",
                    tags=[document.kind],
                )
            )
        return events


class DocumentSearch:
    """Full-text search over title, file name and page text (FTS5 index, LIKE fallback)."""

    module = "documents"

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        from app.core.search.index import rank_score
        from app.core.search.index import search as fts_search

        found = fts_search(session, query, person_id=person_id, entity_type="document", limit=50)
        if found is None:
            return self._like(session, query, person_id)
        hits: list[SearchHit] = []
        for row in found:
            document = session.get(Document, row.entity_id)
            if document is None:  # row of a deleted person (cascade) - ignored until the next reindex
                continue
            url = f"/documents/{document.id}" + (f"?page={row.sub}&q={quote(query)}" if row.sub else "")
            snippet = row.snippet if row.sub else None
            if row.sub:
                snippet = f"S. {row.sub}: {snippet}" if snippet else f"S. {row.sub}"
            hits.append(
                SearchHit(
                    module="documents",
                    type="document",
                    id=document.id,
                    person_id=document.person_id,
                    title=document.title or document.original_filename,
                    snippet=snippet,
                    at=_event_time(document)[0],
                    url=url,
                    score=rank_score(row.rank),
                )
            )
        return hits

    def _like(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        like = f"%{query}%"
        stmt = (
            select(Document, DocumentPage)
            .outerjoin(DocumentPage, DocumentPage.document_id == Document.id)
            .where(
                or_(Document.title.ilike(like), Document.original_filename.ilike(like), DocumentPage.text.ilike(like))
            )
        )
        if person_id:
            stmt = stmt.where(Document.person_id == person_id)
        hits: dict[str, SearchHit] = {}
        for document, page in session.execute(stmt.limit(200)):
            if document.id in hits:
                continue
            snippet = None
            if page is not None and page.text and query.lower() in page.text.lower():
                index = page.text.lower().index(query.lower())
                snippet = " ".join(page.text[max(0, index - 60) : index + 60 + len(query)].split())
            hits[document.id] = SearchHit(
                module="documents",
                type="document",
                id=document.id,
                person_id=document.person_id,
                title=document.title or document.original_filename,
                snippet=snippet,
                at=_event_time(document)[0],
                url=f"/documents/{document.id}",
                score=1.0 if query.lower() in (document.title or "").lower() else 0.5,
            )
        return list(hits.values())[:50]


class DocumentExport:
    module = "documents"

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict]]:
        documents = model_rows(session, Document, person_id)
        ids = {d["id"] for d in documents}
        pages = [
            {k: v for k, v in row.items() if k != "words_json"}
            for row in model_rows(session, DocumentPage, None, person_attr="")
            if row["document_id"] in ids
        ]
        return {"document": documents, "document_page": pages}


def _resolve_page(session: Session, entity_id: str) -> ResolvedEntity | None:
    """Entity id format ``<document_id>:<page_no>``."""
    document_id, _, page = entity_id.partition(":")
    document = session.get(Document, document_id)
    if document is None or not page.isdigit() or not (1 <= int(page) <= max(document.page_count, 1)):
        return None
    return ResolvedEntity(
        type="document_page",
        id=entity_id,
        person_id=document.person_id,
        label=f"{document.title} · S. {page}",
        url=f"/documents/{document.id}?page={page}",
    )


entity_types = [
    EntityType(name="document", model=Document, label=lambda d: d.title, url="/documents/{id}"),
    EntityType(name="document_page", resolve=_resolve_page),
]
