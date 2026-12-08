from __future__ import annotations

from app.core.documents import models
from app.core.documents.api import router
from app.core.documents.files import PdfTextLayerSource
from app.core.documents.inbox import INBOX_JOB, inbox_job, schedule_on_startup
from app.core.documents.ocr import OcrMyPdfSource
from app.core.documents.providers import DocumentExport, DocumentSearch, DocumentTimeline, entity_types
from app.core.documents.service import PROCESS_JOB, process_document_job
from app.core.documents.summary import JOB as SUMMARY_JOB
from app.core.documents.summary import summary_job
from app.core.documents.thea import DocumentThea
from app.plugins import Plugin, StartupContext


def _startup(ctx: StartupContext) -> None:
    # OCR (priority 50) is registered at startup and only if no other plugin already provides a source
    # called "ocr". It raises TextSourceUnavailable when OCRmyPDF/Tesseract are not installed.
    if not any(source.name == OcrMyPdfSource.name for source in ctx.registry.text_sources):
        ctx.registry.register_text_source(OcrMyPdfSource())
    if ctx.settings.worker_enabled:  # periodic polling needs the worker thread
        with ctx.db.session() as session:
            schedule_on_startup(session)


plugin = Plugin(
    name="documents",
    router=router,
    models=models,
    entity_types=entity_types,
    timeline_providers=[DocumentTimeline()],
    search_providers=[DocumentSearch()],
    export_providers=[DocumentExport()],
    thea_providers=[DocumentThea()],
    job_handlers={PROCESS_JOB: process_document_job, INBOX_JOB: inbox_job, SUMMARY_JOB: summary_job},
    text_sources=[PdfTextLayerSource()],
    startup=_startup,
    description="Originals (PDF/images), text extraction (text layer, OCR), page images, watch folder, AI summary",
)
