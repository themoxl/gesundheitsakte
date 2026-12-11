"""Document services for other modules.

=====================================================================  =========================================
``store_document(session, person, source, filename=..., kind=...)``    save an original (dedupe by SHA-256 per
                                                                       person) and enqueue text extraction
``get_document_text(session, document_id) -> DocumentText``            extracted text per page with word boxes
``render_page_image(session, document_id, page_no, dpi=150) -> Path``  PNG of one page (cached in derived/)
``document_path(session, document) -> Path``                           absolute path of the original (read-only)
``delete_document(session, document)``                                 remove row, original and derived files
``render_thumbnail(session, document_id, page_no, width=240) -> Path``  small JPEG preview (cached in derived/)
=====================================================================  =========================================
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.documents.classify import KindGuess, guess_kind
from app.core.documents.contract import (
    KIND_AUTO,
    DocumentText,
    PageText,
    TextExtraction,
    TextSourceInput,
    TextSourceUnavailable,
)
from app.core.documents.files import (
    library_relpath,
    make_read_only,
    pdf_page_count,
    remove_file,
    render_image_file,
    render_pdf_page,
    sniff_mime,
)
from app.core.documents.models import Document, DocumentPage
from app.core.documents.ocr import OCR_OPTIONS, OcrOptions
from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.jobs.service import enqueue
from app.core.persons.models import Person
from app.core.providers.models import Provider
from app.db import new_id, session_settings
from app.i18n import DISPLAY_TZ

if TYPE_CHECKING:
    from app.plugins import Registry

log = logging.getLogger(__name__)

PROCESS_JOB = "documents.process"
DEFAULT_DPI = 150
THUMB_WIDTH = 240
CHUNK = 1024 * 1024


class UnsupportedDocument(ValueError):
    """The file type is not accepted (allowed: PDF, PNG, JPEG, WebP, TIFF)."""


@dataclass
class StoredDocument:
    document: Document
    duplicate: bool


def document_path(session: Session, document: Document) -> Path:
    return session_settings(session).data_dir / document.file_path


def store_document(
    session: Session,
    person: Person,
    source: BinaryIO | bytes | Path,
    *,
    filename: str,
    kind: str = "other",
    title: str = "",
    document_date: date | None = None,
    provider_id: str | None = None,
    uploaded_by: str | None = None,
    process: bool = True,
) -> StoredDocument:
    """Store an original under ``library/`` (read-only) and create the ``Document`` row (not committed).

    ``kind="auto"`` stores the document as "other"; after text extraction the job sets the kind from the text when
    it is clear (``kind_auto=True``). Returns the existing document with ``duplicate=True`` if the same file already
    exists for the person.
    """
    classify = kind == KIND_AUTO
    kind = "other" if classify else kind
    settings = session_settings(session)
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    stream: BinaryIO
    if isinstance(source, bytes):
        stream = io.BytesIO(source)
    elif isinstance(source, Path):
        stream = source.open("rb")
    else:
        stream = source
    tmp = settings.tmp_dir / f"upload-{new_id()}"
    hasher, size, head = hashlib.sha256(), 0, b""
    try:
        with tmp.open("wb") as out:
            while chunk := stream.read(CHUNK):
                if not head:
                    head = chunk[:64]
                hasher.update(chunk)
                size += len(chunk)
                out.write(chunk)
    finally:
        if isinstance(source, Path):
            stream.close()
    try:
        mime = sniff_mime(head)
        if mime is None:
            raise UnsupportedDocument("unsupported file type (PDF, PNG, JPEG, WebP, TIFF)")
        sha256 = hasher.hexdigest()
        existing = session.scalar(select(Document).where(Document.person_id == person.id, Document.sha256 == sha256))
        if existing is not None:
            return StoredDocument(existing, True)
        provider = session.get(Provider, provider_id) if provider_id else None
        doc_id = new_id()
        when = document_date or datetime.now(DISPLAY_TZ).date()
        label = title or (provider.name if provider else "") or Path(filename).stem
        relpath = library_relpath(person.slug, kind, when, label, doc_id[:8], mime)
        dest = settings.data_dir / relpath
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():  # practically impossible (short id), but never overwrite an original
            relpath = relpath.replace(f"_{doc_id[:8]}.", f"_{doc_id}.")
            dest = settings.data_dir / relpath
        document = Document(
            id=doc_id,
            person_id=person.id,
            kind=kind,
            title=title or Path(filename).stem[:300],
            document_date=document_date,
            provider_id=provider.id if provider else None,
            file_path=relpath,
            original_filename=Path(filename).name[:300],
            sha256=sha256,
            mime=mime,
            size_bytes=size,
            status="pending" if process else "ready",
            uploaded_by=uploaded_by,
        )
        session.add(document)
        # Row first, file second: if the database refuses the row (e.g. "database is locked"), no original is
        # left in library/ without a row; the temp file is removed below.
        session.flush()
        if process:
            payload = {"classify": True} if classify else None
            enqueue(session, PROCESS_JOB, payload, target=("document", document.id), person_id=person.id)
        os.replace(tmp, dest)
        make_read_only(dest)
        log.info("Stored document %s (%s, %d bytes)", document.id, mime, size)
        return StoredDocument(document, False)
    finally:
        if tmp.exists():
            tmp.unlink()


def get_document_text(session: Session, document_id: str) -> DocumentText:
    document = session.get(Document, document_id)
    if document is None:
        raise LookupError(f"document {document_id} not found")
    pages = [
        PageText(
            page_no=p.page_no,
            text=p.text or "",
            words=p.words_json or [],  # type: ignore[arg-type]
            width=p.width,
            height=p.height,
        )
        for p in document.pages
    ]
    return DocumentText(
        document_id=document.id, text_source=document.text_source, page_count=document.page_count, pages=pages
    )


def render_page_image(session: Session, document_id: str, page_no: int, dpi: int = DEFAULT_DPI) -> Path:
    """PNG of one page, cached under ``derived/<person_id>/<document_id>/page-NNNN@<dpi>.png``."""
    document = session.get(Document, document_id)
    if document is None:
        raise LookupError(f"document {document_id} not found")
    dpi = max(36, min(int(dpi), 600))
    if page_no < 1 or (document.page_count and page_no > document.page_count):
        raise ValueError("page out of range")
    settings = session_settings(session)
    out = settings.derived_dir / document.person_id / document.id / f"page-{page_no:04d}@{dpi}.png"
    if out.exists():
        return out
    source = document_path(session, document)
    if document.mime == "application/pdf":
        return render_pdf_page(source, page_no, dpi, out)
    if page_no != 1:
        raise ValueError("page out of range")
    return render_image_file(source, dpi, out)


def render_thumbnail(session: Session, document_id: str, page_no: int = 1, width: int = THUMB_WIDTH) -> Path:
    """JPEG preview of one page (``width`` px wide), cached as ``derived/<person>/<doc>/thumb-NNNN-w<width>.jpg``."""
    from PIL import Image

    document = session.get(Document, document_id)
    if document is None:
        raise LookupError(f"document {document_id} not found")
    width = max(48, min(int(width), 800))
    settings = session_settings(session)
    out = settings.derived_dir / document.person_id / document.id / f"thumb-{page_no:04d}-w{width}.jpg"
    if out.exists():
        return out
    base = render_page_image(session, document_id, page_no, 72 if width <= 400 else DEFAULT_DPI)
    with Image.open(base) as image:
        image = image.convert("RGB")
        if image.width > width:
            image = image.resize((width, max(1, round(image.height * width / image.width))), Image.Resampling.LANCZOS)
        tmp = out.with_suffix(".tmp")
        image.save(tmp, "JPEG", quality=80)
    os.replace(tmp, out)
    return out


def delete_document(session: Session, document: Document) -> None:
    """Delete row, original and derived files (explicit user action only). Caller commits."""
    settings = session_settings(session)
    remove_file(settings.data_dir / document.file_path)
    derived = settings.derived_dir / document.person_id / document.id
    if derived.is_dir():
        shutil.rmtree(derived, ignore_errors=True)
    session.delete(document)


# --- processing job --------------------------------------------------------------------------
def extract_document(session: Session, document: Document, registry: Registry) -> dict[str, Any]:
    """Count pages, run text sources (by priority), render page images, replace DocumentPage rows.

    Nothing is written to the database until the (slow) text sources and page renders are done: a write would
    open a transaction that holds SQLite's write lock through OCR, and every upload meanwhile fails with
    "database is locked" after the busy timeout.
    """
    settings = session_settings(session)
    path = settings.data_dir / document.file_path
    page_count = pdf_page_count(path) if document.mime == "application/pdf" else 1

    source_input = TextSourceInput(
        document_id=document.id,
        person_id=document.person_id,
        mime=document.mime,
        path=path,
        page_count=page_count,
        render_page=lambda page_no, dpi: render_page_image(session, document.id, page_no, dpi),
    )
    token = OCR_OPTIONS.set(_ocr_options(session, settings.derived_dir / document.person_id / document.id))
    try:
        best = _run_sources(registry, source_input, page_count, document.id)
    finally:
        OCR_OPTIONS.reset(token)
    images = {n: render_page_image(session, document.id, n, DEFAULT_DPI) for n in range(1, page_count + 1)}
    try:
        render_thumbnail(session, document.id, 1)
    except Exception as exc:  # a preview is optional
        log.warning("Thumbnail failed for document %s (%s)", document.id, type(exc).__name__)
    # From here on only short database writes; the job runner commits.
    result = _finish_extraction(session, document, best, page_count, images)
    session.flush()
    from app.core.search.index import index_document

    index_document(session, document)
    return result


def _ocr_options(session: Session, derived_dir: Path) -> OcrOptions:
    from app.core.settings.service import get_setting

    languages = get_setting(session, "documents.ocr_languages", default="deu+eng")
    return OcrOptions(
        enabled=get_setting(session, "documents.ocr_enabled", default=True) is not False,
        languages=languages if isinstance(languages, str) and languages.strip() else "deu+eng",
        derived_dir=derived_dir,
    )


def _run_sources(registry: Registry, source_input: TextSourceInput, page_count: int, document_id: str):
    best: TextExtraction | None = None
    for source in registry.text_sources:
        if not source.supports(source_input):
            continue
        try:
            extraction = source.extract(source_input)
        except TextSourceUnavailable:
            continue
        except Exception as exc:  # one broken source must not break the document
            log.warning("Text source %s failed for document %s (%s)", source.name, document_id, type(exc).__name__)
            continue
        if extraction is None:
            continue
        if extraction.is_sufficient(page_count):
            best = extraction
            break
        if best is None or extraction.char_count() > best.char_count():
            best = extraction
    return best


def _finish_extraction(
    session: Session, document: Document, best: TextExtraction | None, page_count: int, images: dict[int, Path]
) -> dict:
    settings = session_settings(session)
    by_page = {p.page_no: p for p in best.pages} if best else {}
    document.page_count = page_count
    session.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))
    session.expire(document, ["pages"])
    for page_no in range(1, page_count + 1):
        text = by_page.get(page_no)
        image = images[page_no]
        has_text = bool(text and text.text.strip())
        session.add(
            DocumentPage(
                document_id=document.id,
                page_no=page_no,
                text=text.text if text else "",
                words_json=[w.model_dump(by_alias=False) for w in text.words] if text else None,
                width=text.width if text else None,
                height=text.height if text else None,
                image_path=image.relative_to(settings.data_dir).as_posix(),
                text_source=best.source if (best and has_text) else "none",
            )
        )
    chars = best.char_count() if best else 0
    document.text_source = best.source if (best and chars > 0) else "none"
    document.status = "ready"
    document.error = None
    return {"pages": page_count, "textSource": document.text_source, "chars": chars}


def guess_document_kind(document: Document) -> KindGuess | None:
    """Kind suggested by the document's recognised text, title and file name (``None`` if unclear)."""
    text = "\n".join(p.text for p in document.pages if p.text)
    return guess_kind(text, title=document.title, filename=document.original_filename)


def apply_kind_guess(document: Document) -> KindGuess | None:
    """Upload "automatisch erkennen": set the kind if it is still "other" (no person changed it meanwhile)."""
    if document.kind != "other":
        return None
    guess = guess_document_kind(document)
    if guess is not None:
        document.kind, document.kind_auto = guess.kind, True
    return guess


def process_document_job(ctx: JobContext) -> dict[str, Any] | None:
    session = ctx.session
    document = session.get(Document, ctx.target_id) if ctx.target_id else None
    if document is None:
        return {"skipped": "document deleted"}
    document.status, document.error = "processing", None
    session.commit()
    try:
        result = extract_document(session, document, ctx.registry)
        if ctx.payload.get("classify"):
            guess = apply_kind_guess(document)
            result["kind"] = guess.kind if guess else None
        session.commit()
        return result
    except Exception as exc:
        session.rollback()
        document = session.get(Document, ctx.target_id)
        if document is not None:
            document.status, document.error = "error", f"processing failed ({type(exc).__name__})"
            session.commit()
        raise PermanentJobError(f"document processing failed ({type(exc).__name__})") from exc


def reprocess_document(session: Session, document: Document) -> str:
    """Enqueue text extraction again (e.g. after an OCR source was installed). Returns the job id."""
    document.status = "pending"
    job = enqueue(session, PROCESS_JOB, target=("document", document.id), person_id=document.person_id, dedupe=True)
    return job.id
