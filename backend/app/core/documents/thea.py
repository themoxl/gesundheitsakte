"""Rule statements for documents (thea.md §7): text recognition state, missing dates, notes and links.

Statements carry only counters, titles and dates - never document text. Every countable statement carries the
documents as sources (``entry`` -> document, or ``document_page`` for the page the user is looking at).

Facts for the chat add the page text of the one document the user opened (detail screen), as thea.md §6 allows
for an explicitly chosen document; it goes into the egress preview like every other fact.
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.documents.models import Document
from app.core.thea.contract import (
    PAGE_EXCERPT_MAX_CHARS,
    ResolvedTheaContext,
    TheaAction,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.i18n import format_date, translator

t = translator("app.core.documents")
MODULE = "documents"
MAX_SOURCES = 5
# Page text of the opened document sent along with a question, all pages together (about 6,000-8,000 tokens).
MAX_DOCUMENT_TEXT_CHARS = 24_000


def _label(document: Document, lang: str) -> str:
    title = document.title or document.original_filename or t("thea.untitled", lang)
    if document.document_date:
        return f"{title} {format_date(document.document_date, lang)}"
    return title


def _sources(documents: list[Document], lang: str) -> list[TheaSource]:
    return [
        TheaSource(id=f"Q{i}", kind="entry", ref=TheaEntityRef(type="document", id=d.id, label=_label(d, lang)))
        for i, d in enumerate(documents[:MAX_SOURCES], start=1)
    ]


def _plural(key: str, count: int) -> str:
    return f"{key}.one" if count == 1 else f"{key}.other"


class DocumentThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return self._family(ctx, session)
        out: list[TheaStatement] = []
        selected = [e.id for e in ctx.entities if e.type == "document"]
        if ctx.selection is not None and ctx.selection.type == "document":
            selected = [ctx.selection.id, *[i for i in selected if i != ctx.selection.id]]
        if ctx.ctx.screen == "detail" and selected:
            document = session.get(Document, selected[0])
            if document is not None:
                out.extend(self._detail(ctx, session, document))
            return out
        out.extend(self._list(ctx, session))
        return out

    # --- person list ---------------------------------------------------------------------------
    def _list(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        lang, person_id = ctx.lang, ctx.person_id
        base = select(Document).where(Document.person_id == person_id)
        order = (Document.document_date.desc().nulls_last(), Document.created_at.desc())
        out: list[TheaStatement] = []

        no_text = list(
            session.scalars(base.where(Document.status == "ready", Document.text_source == "none").order_by(*order))
        )
        if no_text:
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, ["no_text", *[d.id for d in no_text]], ctx.data_version),
                    kind="pruefhinweis",
                    text=t(_plural("thea.no_text", len(no_text)), lang, count=len(no_text)),
                    sources=_sources(no_text, lang),
                    target=TheaEntityRef(type="document", id=no_text[0].id, label=_label(no_text[0], lang)),
                    actions=[
                        TheaAction(
                            kind="oeffnen",
                            label=t("thea.open", lang),
                            target=TheaEntityRef(type="document", id=no_text[0].id, label=_label(no_text[0], lang)),
                        )
                    ],
                )
            )
        failed = list(session.scalars(base.where(Document.status == "error").order_by(*order)))
        if failed:
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, ["error", *[d.id for d in failed]], ctx.data_version),
                    kind="pruefhinweis",
                    text=t(_plural("thea.failed", len(failed)), lang, count=len(failed)),
                    sources=_sources(failed, lang),
                )
            )
        busy = session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.person_id == person_id, Document.status.in_(("pending", "processing")))
        )
        if busy:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["busy", str(busy)], ctx.data_version),
                    kind="hinweis",
                    text=t(_plural("thea.processing", busy), lang, count=busy),
                )
            )
        undated = list(session.scalars(base.where(Document.document_date.is_(None)).order_by(Document.created_at)))
        if undated:
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, ["undated", *[d.id for d in undated]], ctx.data_version),
                    kind="pruefhinweis",
                    text=t(_plural("thea.undated", len(undated)), lang, count=len(undated)),
                    sources=_sources(undated, lang),
                )
            )
        return out

    # --- one document --------------------------------------------------------------------------
    def _detail(self, ctx: ResolvedTheaContext, session: Session, document: Document) -> list[TheaStatement]:
        from app.core.links.models import Link
        from app.core.notes.models import Note

        lang = ctx.lang
        page = 1
        if ctx.selection is not None and ctx.selection.type == "document_page":
            _, _, raw = ctx.selection.id.partition(":")
            page = int(raw) if raw.isdigit() else 1
        label = _label(document, lang)
        page_source = TheaSource(
            id="Q1",
            kind="document_page",
            ref=TheaEntityRef(type="document_page", id=f"{document.id}:{page}", label=label),
            locator=t("thea.page", lang, page=page),
        )
        out: list[TheaStatement] = []
        if document.status == "ready" and document.page_count:
            source_name = t(f"thea.source.{document.text_source}", lang)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [document.id, document.text_source], ctx.data_version),
                    kind="fakt",
                    text=t(
                        _plural("thea.pages", document.page_count), lang, count=document.page_count, source=source_name
                    )
                    if document.text_source != "none"
                    else t("thea.detail_no_text", lang),
                    sources=[page_source],
                )
            )
        elif document.status == "error":
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, [document.id, "error"], ctx.data_version),
                    kind="pruefhinweis",
                    text=t("thea.detail_error", lang),
                    sources=[page_source],
                )
            )
        if document.document_date is None:
            out.append(
                TheaStatement(
                    id=statement_id("pruefhinweis", MODULE, [document.id, "undated"], ctx.data_version),
                    kind="pruefhinweis",
                    text=t("thea.detail_undated", lang),
                    sources=_sources([document], lang),
                )
            )
        notes = session.scalar(
            select(func.count())
            .select_from(Note)
            .where(
                Note.target_type.in_(("document", "document_page")),
                or_(Note.target_id == document.id, Note.target_id.like(f"{document.id}:%")),
            )
        )
        if notes:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, [document.id, "notes", str(notes)], ctx.data_version),
                    kind="hinweis",
                    text=t(_plural("thea.notes", notes), lang, count=notes),
                )
            )
        links = session.scalar(
            select(func.count())
            .select_from(Link)
            .where(
                or_(
                    (Link.from_type == "document") & (Link.from_id == document.id),
                    (Link.to_type == "document") & (Link.to_id == document.id),
                )
            )
        )
        if links:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, [document.id, "links", str(links)], ctx.data_version),
                    kind="hinweis",
                    text=t(_plural("thea.links", links), lang, count=links),
                )
            )
        return out

    # --- family (counters only) ----------------------------------------------------------------
    def _family(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if not ctx.person_ids:
            return []
        count = session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.person_id.in_(ctx.person_ids), Document.status == "ready", Document.text_source == "none")
        )
        if not count:
            return []
        return [
            TheaStatement(
                id=statement_id("hinweis", MODULE, ["family_no_text", str(count)], ctx.data_version),
                kind="hinweis",
                text=t(_plural("thea.family_no_text", count), ctx.lang, count=count),
            )
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        ids = [e.id for e in ctx.entities if e.type == "document"][:20]
        if not ids:
            return []
        facts: list[TheaFact] = []
        for index, document in enumerate(session.scalars(select(Document).where(Document.id.in_(ids))), start=1):
            source = TheaSource(
                id=f"Q{index}",
                kind="entry",
                ref=TheaEntityRef(type="document", id=document.id, label=_label(document, ctx.lang)),
            )
            facts.append(
                TheaFact(
                    id=f"Q{index}",
                    label=t(f"thea.kind.{document.kind}", ctx.lang),
                    value=document.title or document.original_filename,
                    at=None,
                    source=source,
                )
            )
        opened = _opened_document(ctx)
        if opened is not None:
            facts.extend(_page_facts(ctx, session, *opened, first_index=len(facts) + 1))
        return facts


def _opened_document(ctx: ResolvedTheaContext) -> tuple[str, int | None] | None:
    """The document the user opened explicitly (detail screen) and the page in view, if any.

    Only then does page text go to the model (thea.md §6: "Keine ganzen Dokumente, außer der Nutzer wählt ein
    Dokument ausdrücklich"); lists and other screens keep titles and dates only.
    """
    if ctx.ctx.screen != "detail":
        return None
    if ctx.selection is not None and ctx.selection.type == "document_page":
        document_id, _, raw = ctx.selection.id.partition(":")
        return document_id, int(raw) if raw.isdigit() else None
    if ctx.selection is not None and ctx.selection.type == "document":
        return ctx.selection.id, None
    first = next((e.id for e in ctx.entities if e.type == "document"), None)
    return (first, None) if first else None


def _page_facts(
    ctx: ResolvedTheaContext, session: Session, document_id: str, page_in_view: int | None, *, first_index: int
) -> list[TheaFact]:
    """Page text of the opened document, one fact per page with the page as locator (preview shows all of it).

    The page in view comes first; the rest follow in order until MAX_DOCUMENT_TEXT_CHARS. Pages that no longer fit
    are named in a closing fact, so Thea can say what she has not read instead of guessing.
    """
    document = session.get(Document, document_id)
    if (
        document is None
        or document.person_id != ctx.person_id
        or document.status != "ready"
        or document.text_source == "none"
    ):
        return []
    pages = [page for page in document.pages if page.text and page.text.strip()]
    pages.sort(key=lambda page: (page.page_no != page_in_view, page.page_no))
    label = _label(document, ctx.lang)
    facts: list[TheaFact] = []
    budget = MAX_DOCUMENT_TEXT_CHARS
    omitted: list[int] = []
    for page in pages:
        text = page.text.strip()
        if budget <= 0:
            omitted.append(page.page_no)
            continue
        excerpt = text[: min(PAGE_EXCERPT_MAX_CHARS, budget)]
        if len(excerpt) < len(text):
            excerpt += " …"
        budget -= len(excerpt)
        fact_id = f"Q{first_index + len(facts)}"
        facts.append(
            TheaFact(
                id=fact_id,
                label=t("thea.page_text", ctx.lang, page=page.page_no),
                value=label,
                source=TheaSource(
                    id=fact_id,
                    kind="document_page",
                    ref=TheaEntityRef(type="document_page", id=f"{document.id}:{page.page_no}", label=label),
                    locator=t("thea.page", ctx.lang, page=page.page_no),
                    excerpt=excerpt,
                ),
            )
        )
    if omitted:
        fact_id = f"Q{first_index + len(facts)}"
        facts.append(
            TheaFact(
                id=fact_id,
                label=t("thea.pages_not_sent", ctx.lang),
                value=", ".join(str(n) for n in sorted(omitted)),
                source=TheaSource(
                    id=fact_id, kind="entry", ref=TheaEntityRef(type="document", id=document.id, label=label)
                ),
            )
        )
    return facts
