"""ECG studio routes (included into ``/api/v1/ecg``): traces as first-class data, reconstruction from scans
("Übersetzen") and vector PDFs, smartwatch import, signal analysis, comments and the AI selection ("KI-Auswahl").

Every route checks person access (403 ``person_access_denied``); reading needs ``read``, changing ``write``. A
reconstruction preview (``save: false``) only needs read access and stores nothing.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import date
from typing import Annotated

import numpy as np
from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.api import provider_error, run_async
from app.core.ai.contract import AiChatResult, ProviderError
from app.core.ai.models import AiEgress, AiProviderConfig
from app.core.ai.schemas import AiPreviewRead
from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.documents.service import document_path, render_page_image
from app.core.notes.models import Note
from app.db import SessionDep
from app.deps import SettingsDep
from app.errors import ApiError, bad_request, not_found
from app.i18n import translator
from app.modules.ecg import ai, plot
from app.modules.ecg.common import get_exam, read_exams, report_documents, user_lang
from app.modules.ecg.digitize import ALGORITHM as DIGITIZE_ALGORITHM
from app.modules.ecg.digitize import DigitizeError, DigitizeParams, digitize
from app.modules.ecg.models import EcgComment, EcgExam, EcgTrace
from app.modules.ecg.schemas import (
    MAX_AI_WINDOW_MS,
    EcgAiAnswer,
    EcgAiAskRequest,
    EcgAiPreviewRequest,
    EcgAnalysisRead,
    EcgAnalysisSummary,
    EcgCommentCreate,
    EcgCommentLevel,
    EcgCommentRead,
    EcgCommentTarget,
    EcgCommentUpdate,
    EcgDigitizeRequest,
    EcgLeadAnalysis,
    EcgRead,
    EcgReconstructionResult,
    EcgRect,
    EcgShape,
    EcgSourceDocument,
    EcgTagCount,
    EcgTraceData,
    EcgTraceRead,
    EcgTraceUpdate,
    EcgVectorRequest,
)
from app.modules.ecg.smartwatch import MAX_BYTES as SMARTWATCH_MAX_BYTES
from app.modules.ecg.smartwatch import SmartwatchEcg, parse_apple_csv
from app.modules.ecg.traces import (
    build_trace,
    comment_counts,
    ensure_analysis,
    exam_traces,
    new_trace,
    trace_data,
    trace_read,
    unpack,
)
from app.modules.ecg.vector import ALGORITHM as VECTOR_ALGORITHM
from app.modules.ecg.vector import VectorError, VectorParams, extract
from app.schemas import Page

router = APIRouter()
t = translator(__package__)
PNG = {"content": {"image/png": {}}}
PDF_DPI = 300


# --- helpers ---------------------------------------------------------------------------------------
def _trace(session: Session, user: User, trace_id: str, *, write: bool = False) -> EcgTrace:
    trace = session.get(EcgTrace, trace_id)
    if trace is None:
        raise not_found("ecg_trace")
    require_person_access(session, user, trace.person_id, write=write)
    return trace


def _document(session: Session, exam: EcgExam, document_id: str) -> Document:
    document = session.get(Document, document_id)
    if document is None or document.person_id != exam.person_id:
        raise bad_request("invalid_document", "Document not found for this person")
    return document


def _page_image(session: Session, document: Document, page_no: int) -> tuple[Image.Image, float | None]:
    """The rendered page (PDF at 300 dpi, images as stored) and the px/mm of a 1:1 PDF page (fallback)."""
    if document.mime == "application/pdf":
        dpi, fallback = PDF_DPI, PDF_DPI / 25.4
    elif document.mime.startswith("image/"):
        dpi, fallback = 150, None
    else:
        raise bad_request("ecg_unsupported_document", "Only PDF pages and images can be read")
    try:
        path = render_page_image(session, document.id, page_no, dpi)
    except ValueError as exc:
        raise ApiError(404, "page_not_found", "Page out of range") from exc
    except OSError as exc:
        raise ApiError(404, "file_missing", "Original file is missing in DATA_DIR") from exc
    image = Image.open(path)
    image.load()
    return image, fallback


def _box(size: tuple[int, int], rect: EcgRect) -> tuple[int, int, int, int]:
    width, height = size
    x0, y0 = round(rect.x * width), round(rect.y * height)
    x1, y1 = round((rect.x + rect.w) * width), round((rect.y + rect.h) * height)
    return x0, y0, max(x0 + 1, min(width, x1)), max(y0 + 1, min(height, y1))


def _png_response(image: Image.Image) -> Response:
    return Response(
        content=plot.png_bytes(image), media_type="image/png", headers={"Cache-Control": "private, max-age=300"}
    )


def _lead_names(given: list[str], count: int, fallback: str = "K") -> list[str]:
    names = list(given[:count])
    used = set(names)
    index = 1
    while len(names) < count:
        candidate = f"{fallback}{index}"
        index += 1
        if candidate not in used:
            names.append(candidate)
            used.add(candidate)
    return names


def _summaries(trace: EcgTrace) -> list[EcgAnalysisSummary]:
    analysis = ensure_analysis(trace)
    keep = set(EcgAnalysisSummary.model_fields)
    return [EcgAnalysisSummary(**{k: v for k, v in lead.items() if k in keep}) for lead in analysis.get("leads", [])]


def _result(
    session: Session, trace: EcgTrace, *, save: bool, warnings: list[str], params: dict
) -> EcgReconstructionResult:
    if save:
        session.add(trace)
        session.commit()
    return EcgReconstructionResult(
        trace=trace_read(trace) if save else None,
        data=trace_data(trace),
        source=trace.source,  # type: ignore[arg-type]
        quality=trace.quality,
        params=params,
        warnings=warnings,
        analysis=_summaries(trace),
    )


# --- source pages -----------------------------------------------------------------------------------
@router.get("/{exam_id}/sources", response_model=list[EcgSourceDocument])
def list_sources(exam_id: str, user: CurrentUser, session: SessionDep) -> list[EcgSourceDocument]:
    """Linked report documents with their page count (for the "Original" view)."""
    exam = get_exam(session, user, exam_id)
    return [
        EcgSourceDocument(
            document_id=doc.id,
            label=doc.title or doc.original_filename,
            mime=doc.mime,
            page_count=max(1, doc.page_count or 1),
        )
        for doc in report_documents(session, exam)
    ]


@router.get("/{exam_id}/sources/{document_id}/pages/{page_no}/crop", response_class=Response, responses={200: PNG})
def source_crop(
    exam_id: str,
    document_id: str,
    page_no: int,
    user: CurrentUser,
    session: SessionDep,
    x: float = Query(0, ge=0, le=1),
    y: float = Query(0, ge=0, le=1),
    w: float = Query(1, gt=0, le=1),
    h: float = Query(1, gt=0, le=1),
    max_side: int = Query(1600, ge=64, le=4000),
) -> Response:
    """A region of an original page as PNG (side-by-side view, AI selection thumbnails)."""
    exam = get_exam(session, user, exam_id)
    image, _ = _page_image(session, _document(session, exam, document_id), page_no)
    try:
        rect = EcgRect(x=x, y=y, w=min(w, 1 - x), h=min(h, 1 - y))
    except ValueError as exc:
        raise bad_request("invalid_crop", "Invalid crop") from exc
    crop = image.crop(_box(image.size, rect))
    crop.thumbnail((max_side, max_side))
    return _png_response(crop.convert("RGB"))


# --- traces -------------------------------------------------------------------------------------------
@router.get("/{exam_id}/traces", response_model=list[EcgTraceRead])
def list_traces(exam_id: str, user: CurrentUser, session: SessionDep) -> list[EcgTraceRead]:
    exam = get_exam(session, user, exam_id)
    traces = exam_traces(session, exam.id)
    counts = comment_counts(session, [trace.id for trace in traces])
    return [trace_read(trace, counts.get(trace.id, 0)) for trace in traces]


@router.get("/traces/{trace_id}", response_model=EcgTraceRead)
def get_trace(trace_id: str, user: CurrentUser, session: SessionDep) -> EcgTraceRead:
    trace = _trace(session, user, trace_id)
    return trace_read(trace, comment_counts(session, [trace.id]).get(trace.id, 0))


@router.patch("/traces/{trace_id}", response_model=EcgTraceRead)
def update_trace(trace_id: str, body: EcgTraceUpdate, user: CurrentUser, session: SessionDep) -> EcgTraceRead:
    """Rename the trace or its leads (same number of leads; comments follow the rename)."""
    trace = _trace(session, user, trace_id, write=True)
    if body.label is not None:
        trace.label = body.label.strip()
    if body.leads is not None:
        old = list(trace.leads or [])
        if len(body.leads) != len(old):
            raise bad_request("ecg_lead_count", "The number of leads cannot change")
        mapping = dict(zip(old, body.leads, strict=True))
        data = dict(trace.data or {})
        data["leads"] = {mapping[name]: values for name, values in (data.get("leads") or {}).items()}
        trace.data = data
        trace.leads = list(body.leads)
        if trace.analysis:
            analysis = dict(trace.analysis)
            analysis["leads"] = [
                {**lead, "lead": mapping.get(lead["lead"], lead["lead"])} for lead in analysis["leads"]
            ]
            analysis["primary"] = mapping.get(analysis.get("primary") or "", analysis.get("primary"))
            trace.analysis = analysis
            summary = dict(trace.analysis_summary or {})
            if summary:
                summary["lead"] = mapping.get(summary.get("lead", ""), summary.get("lead"))
                trace.analysis_summary = summary
        for comment in session.scalars(select(EcgComment).where(EcgComment.trace_id == trace.id)):
            if comment.lead in mapping:
                comment.lead = mapping[comment.lead]
    session.commit()
    return trace_read(trace, comment_counts(session, [trace.id]).get(trace.id, 0))


@router.delete("/traces/{trace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trace(trace_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Delete a trace and its comments. A CSV trace also removes the archived original CSV of the exam."""
    trace = _trace(session, user, trace_id, write=True)
    if trace.source == "csv":
        exam = session.get(EcgExam, trace.exam_id)
        if exam is not None:
            exam.waveform_csv = None
            exam.waveform_filename = None
            exam.waveform_sample_count = 0
    for comment in session.scalars(select(EcgComment).where(EcgComment.trace_id == trace.id)):
        session.delete(comment)
    session.delete(trace)
    session.commit()


@router.get("/traces/{trace_id}/data", response_model=EcgTraceData)
def get_trace_data(trace_id: str, user: CurrentUser, session: SessionDep) -> EcgTraceData:
    return trace_data(_trace(session, user, trace_id))


@router.get("/traces/{trace_id}/analysis", response_model=EcgAnalysisRead)
def get_trace_analysis(trace_id: str, user: CurrentUser, session: SessionDep) -> EcgAnalysisRead:
    """Signal analysis per lead (automatically calculated, no diagnosis); cached with the trace."""
    trace = _trace(session, user, trace_id)
    before = trace.analysis
    analysis = ensure_analysis(trace)
    if analysis is not before:
        session.commit()
    return EcgAnalysisRead(
        trace_id=trace.id,
        primary=analysis.get("primary"),
        leads=[EcgLeadAnalysis(**lead) for lead in analysis.get("leads", [])],
    )


@router.get("/traces/{trace_id}/original", response_class=Response, responses={200: PNG})
def trace_original(
    trace_id: str, user: CurrentUser, session: SessionDep, max_side: int = Query(4000, ge=64, le=8000)
) -> Response:
    """The region of the original page a trace was reconstructed from (provenance, side-by-side view)."""
    trace = _trace(session, user, trace_id)
    if not trace.document_id or not trace.page_no or not trace.crop:
        raise not_found("ecg_trace_original")
    document = session.get(Document, trace.document_id)
    if document is None or document.person_id != trace.person_id:
        raise not_found("ecg_trace_original")
    image, _ = _page_image(session, document, trace.page_no)
    crop = image.crop(_box(image.size, EcgRect(**trace.crop)))
    crop.thumbnail((max_side, max_side))
    return _png_response(crop.convert("RGB"))


@router.get("/traces/{trace_id}/plot", response_class=Response, responses={200: PNG})
def trace_plot(
    trace_id: str,
    user: CurrentUser,
    session: SessionDep,
    lead: str | None = Query(None, max_length=16),
    from_ms: float = Query(0, ge=0),
    to_ms: float | None = Query(None, ge=0),
    max_side: int = Query(1200, ge=64, le=1600),
) -> Response:
    """A time window (≤ 12 s) plotted on ECG paper, 25 mm/s · 10 mm/mV (thumbnails, AI selection)."""
    trace = _trace(session, user, trace_id)
    time_ms, leads, _fs = unpack(trace)
    end = min(to_ms if to_ms is not None else from_ms + 10000, from_ms + MAX_AI_WINDOW_MS)
    if lead is not None and lead not in leads:
        raise bad_request("ecg_unknown_lead", "Unknown lead")
    chosen = {lead: leads[lead]} if lead else leads
    caption = t("plot.reconstructed", "de") if trace.source == "digitized" else ""
    image = plot.plot_window(time_ms, chosen, from_ms, max(end, from_ms + 1), caption=caption, max_side=max_side)
    return _png_response(image)


@router.post("/{exam_id}/traces/digitize", response_model=EcgReconstructionResult)
def digitize_trace(
    exam_id: str, body: EcgDigitizeRequest, user: CurrentUser, session: SessionDep
) -> EcgReconstructionResult:
    """ "Übersetzen": reconstruct a curve from a region of a scan/photo/PDF page. ``save: false`` = preview.

    The result is always labelled as reconstructed (``reconstructed: true``) - never original data, not diagnostic.
    """
    exam = get_exam(session, user, exam_id, write=body.save)
    document = _document(session, exam, body.document_id)
    image, fallback = _page_image(session, document, body.page_no)
    box = _box(image.size, body.crop)
    params = DigitizeParams(
        speed=body.paper_speed,
        gain=body.gain,
        bands=body.bands,
        band_ranges=body.band_ranges,
        detect_calibration=body.detect_calibration,
        px_per_mm=body.px_per_mm,
        fallback_px_per_mm=fallback,
    )
    try:
        result, scale = digitize(image.crop(box), params)
    except DigitizeError as exc:
        raise bad_request(exc.code, str(exc)) from exc
    names = _lead_names(body.leads, len(result.leads))
    provenance = result.params(params, scale) | {"pageRenderDpi": PDF_DPI if fallback else None}
    trace = build_trace(
        exam,
        source="digitized",
        label=body.label.strip() or t("trace.digitized_label", user_lang(session, user), page=body.page_no),
        fs=result.fs,
        leads={name: lead.values for name, lead in zip(names, result.leads, strict=True)},
        user_id=user.id,
        document_id=document.id,
        page_no=body.page_no,
        crop=body.crop.model_dump(),
        params=provenance,
        algorithm=DIGITIZE_ALGORITHM,
        quality=round(result.quality, 3),
    )
    return _result(session, trace, save=body.save, warnings=result.warnings, params=provenance)


@router.post("/{exam_id}/traces/vector", response_model=EcgReconstructionResult)
def vector_trace(
    exam_id: str, body: EcgVectorRequest, user: CurrentUser, session: SessionDep
) -> EcgReconstructionResult:
    """Read the vector curves of a device-generated PDF page (higher fidelity than a scan)."""
    exam = get_exam(session, user, exam_id, write=body.save)
    document = _document(session, exam, body.document_id)
    if document.mime != "application/pdf":
        raise bad_request("ecg_not_a_pdf", "Vector curves can only be read from PDF documents")
    path = document_path(session, document)
    if not path.is_file():
        raise ApiError(404, "file_missing", "Original file is missing in DATA_DIR")
    crop = body.crop
    params = VectorParams(
        speed=body.paper_speed,
        gain=body.gain,
        crop=(crop.x, crop.y, crop.w, crop.h) if crop else None,
        layout=body.layout,
        detect_calibration=body.detect_calibration,
    )
    try:
        result = extract(path, body.page_no, params)
    except VectorError as exc:
        if exc.code == "page_not_found":
            raise ApiError(404, "page_not_found", "Page out of range") from exc
        raise bad_request(exc.code, str(exc)) from exc
    except Exception as exc:  # pdfplumber/pdfminer raise many types for broken files
        raise bad_request("ecg_pdf_unreadable", "The PDF page could not be read") from exc
    names = _lead_names(body.leads, len(result.rows))
    coverage = [float(np.isfinite(row.values).mean()) if row.values.size else 0.0 for row in result.rows]
    provenance = {
        "algorithm": VECTOR_ALGORITHM,
        "paperSpeedMmS": body.paper_speed,
        "gainMmMv": [row.gain for row in result.rows],
        "gainRequested": body.gain,
        "layout": body.layout,
        "ptPerMm": round(result.pt_per_mm, 5),
        "gridMethod": result.grid_method,
        "polylines": result.polylines,
        "points": [row.points for row in result.rows],
        "calibration": [row.calibration for row in result.rows],
        "coverage": [round(c, 3) for c in coverage],
        "fs": result.fs,
        "warnings": result.warnings,
    }
    full = EcgRect(x=0, y=0, w=1, h=1)
    trace = build_trace(
        exam,
        source="pdf_vector",
        label=body.label.strip() or t("trace.vector_label", user_lang(session, user), page=body.page_no),
        fs=result.fs,
        leads={name: row.values for name, row in zip(names, result.rows, strict=True)},
        user_id=user.id,
        document_id=document.id,
        page_no=body.page_no,
        crop=(crop or full).model_dump(),
        params=provenance,
        algorithm=VECTOR_ALGORITHM,
        quality=round(float(np.mean(coverage)), 3) if coverage else None,
    )
    return _result(session, trace, save=body.save, warnings=result.warnings, params=provenance)


async def _read_upload(file: UploadFile) -> str:
    raw = await file.read(SMARTWATCH_MAX_BYTES + 1)
    if len(raw) > SMARTWATCH_MAX_BYTES:
        raise bad_request("ecg_csv_too_large", "The file is too large")
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise bad_request("invalid_smartwatch_csv", "Unreadable text encoding")


def _smartwatch_trace(session: Session, exam: EcgExam, parsed: SmartwatchEcg, filename: str, user: User) -> EcgTrace:
    meta = {key: value for key, value in parsed.meta.items() if value}
    return new_trace(
        session,
        exam,
        source="smartwatch",
        label=(meta.get("device") or filename or "Smartwatch")[:200],
        fs=parsed.fs,
        leads={parsed.lead: np.array(parsed.values_mv)},
        user_id=user.id,
        params={"format": "apple_health_csv", "rawUnit": parsed.raw_unit},
        source_meta=meta | {"filename": filename[:300]},
    )


@router.post("/{exam_id}/traces/smartwatch", response_model=EcgTraceRead, status_code=status.HTTP_201_CREATED)
async def import_smartwatch_trace(
    exam_id: str, user: CurrentUser, session: SessionDep, file: UploadFile = File(...)
) -> EcgTraceRead:
    """Add an Apple Health ECG export (CSV) to an exam. Name and date of birth of the export are not stored."""
    exam = get_exam(session, user, exam_id, write=True)
    parsed = parse_apple_csv(await _read_upload(file))
    trace = _smartwatch_trace(session, exam, parsed, file.filename or "ecg.csv", user)
    session.commit()
    return trace_read(trace)


@router.post("/import/smartwatch", response_model=EcgRead, status_code=status.HTTP_201_CREATED)
async def import_smartwatch_exam(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    file: UploadFile = File(...),
) -> EcgRead:
    """Create a wearable ECG from an Apple Health export: date from the recording, device as "recorded by"."""
    require_person_access(session, user, person_id, write=True)
    parsed = parse_apple_csv(await _read_upload(file))
    lang = user_lang(session, user)
    exam = EcgExam(
        person_id=person_id,
        kind="wearable",
        title=t("kind.wearable", lang),
        performed_on=parsed.recorded_at.date() if parsed.recorded_at else date.today(),
        recorded_by=(parsed.meta.get("device") or None),
        duration_minutes=round(len(parsed.values_mv) / parsed.fs / 60.0, 2),
    )
    session.add(exam)
    session.flush()
    _smartwatch_trace(session, exam, parsed, file.filename or "ecg.csv", user)
    session.commit()
    return read_exams(session, [exam])[0]


# --- comments -------------------------------------------------------------------------------------
def ai_signature(secret: bytes, user_id: str, exam_id: str, text: str) -> str:
    return hmac.new(secret, f"ecg-ai|{user_id}|{exam_id}|{text}".encode(), hashlib.sha256).hexdigest()


def _comment_read(comment: EcgComment, labels: dict[str, str]) -> EcgCommentRead:
    return EcgCommentRead(
        id=comment.id,
        exam_id=comment.exam_id,
        person_id=comment.person_id,
        target=comment.target,  # type: ignore[arg-type]
        document_id=comment.document_id,
        page_no=comment.page_no,
        shape=EcgShape(**comment.shape) if comment.shape else None,
        trace_id=comment.trace_id,
        trace_label=labels.get(comment.trace_id or ""),
        lead=comment.lead,
        from_ms=comment.from_ms,
        to_ms=comment.to_ms,
        kind=comment.kind,  # type: ignore[arg-type]
        level=comment.level,  # type: ignore[arg-type]
        tags=list(comment.tags or []),
        text=comment.text,
        created_by=comment.created_by,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def _labels(session: Session, exam_id: str) -> dict[str, str]:
    return dict(session.execute(select(EcgTrace.id, EcgTrace.label).where(EcgTrace.exam_id == exam_id)).all())


def _check_range(
    trace: EcgTrace, lead: str | None, low: float | None, high: float | None
) -> tuple[float | None, float | None]:
    if lead is not None and lead not in (trace.leads or []):
        raise bad_request("ecg_unknown_lead", "Unknown lead")
    if low is None:
        return None, None
    high = low if high is None else high
    if high < low:
        raise bad_request("ecg_invalid_range", "The end must not lie before the start")
    end = (trace.params or {}).get("t0Ms", 0) + trace.duration_ms + 1000
    if high > end:
        raise bad_request("ecg_invalid_range", "The range lies outside the trace")
    return low, high


@router.get("/{exam_id}/comments", response_model=Page[EcgCommentRead])
def list_comments(
    exam_id: str,
    user: CurrentUser,
    session: SessionDep,
    target: EcgCommentTarget | None = None,
    trace_id: str | None = None,
    document_id: str | None = None,
    page_no: int | None = Query(None, ge=1),
    level: EcgCommentLevel | None = None,
    kind: str | None = Query(None, pattern="^(user|ai)$"),
    tag: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200, description="Text contains (case-insensitive)"),
) -> Page[EcgCommentRead]:
    """All comments of the exam (oldest first), filterable by target, trace, page, level, kind, tag and text."""
    exam = get_exam(session, user, exam_id)
    query = select(EcgComment).where(EcgComment.exam_id == exam.id)
    if target:
        query = query.where(EcgComment.target == target)
    if trace_id:
        query = query.where(EcgComment.trace_id == trace_id)
    if document_id:
        query = query.where(EcgComment.document_id == document_id)
    if page_no is not None:
        query = query.where(EcgComment.page_no == page_no)
    if level:
        query = query.where(EcgComment.level == level)
    if kind:
        query = query.where(EcgComment.kind == kind)
    rows = list(session.scalars(query.order_by(EcgComment.created_at)))
    if tag and tag.strip():
        wanted = tag.strip().casefold()
        rows = [c for c in rows if any(x.casefold() == wanted for x in c.tags or [])]
    if q and q.strip():
        needle = q.strip().casefold()
        rows = [c for c in rows if needle in (c.text or "").casefold()]
    labels = _labels(session, exam.id)
    return Page(items=[_comment_read(c, labels) for c in rows], total=len(rows))


@router.post("/{exam_id}/comments", response_model=EcgCommentRead, status_code=status.HTTP_201_CREATED)
def create_comment(
    exam_id: str, body: EcgCommentCreate, request: Request, user: CurrentUser, session: SessionDep
) -> EcgCommentRead:
    exam = get_exam(session, user, exam_id, write=True)
    comment = EcgComment(
        person_id=exam.person_id,
        exam_id=exam.id,
        target=body.target,
        kind=body.kind,
        level=body.level,
        tags=body.tags,
        text=body.text.strip() if body.kind == "user" else body.text,
        created_by=user.id,
    )
    if body.kind == "ai":
        expected = ai_signature(request.app.state.secret, user.id, exam.id, body.text)
        if not body.ai_signature or not hmac.compare_digest(expected, body.ai_signature):
            raise bad_request("ecg_ai_signature", "Only an answer from the AI selection can be saved as AI comment")
    if body.target == "page":
        if not body.document_id or body.page_no is None:
            raise bad_request("ecg_comment_anchor", "A page comment needs a document and a page")
        document = _document(session, exam, body.document_id)
        pages = 1 if document.mime.startswith("image/") else document.page_count
        if pages and body.page_no > pages:
            raise ApiError(404, "page_not_found", "Page out of range")
        comment.document_id, comment.page_no = document.id, body.page_no
        comment.shape = body.shape.model_dump(mode="json", exclude_none=True) if body.shape else None
    elif body.target == "trace":
        trace = session.get(EcgTrace, body.trace_id or "")
        if trace is None or trace.exam_id != exam.id:
            raise bad_request("ecg_comment_anchor", "A trace comment needs a trace of this exam")
        comment.trace_id, comment.lead = trace.id, body.lead
        comment.from_ms, comment.to_ms = _check_range(trace, body.lead, body.from_ms, body.to_ms)
    session.add(comment)
    session.commit()
    return _comment_read(comment, _labels(session, exam.id))


def _comment(session: Session, user: User, comment_id: str, *, write: bool) -> EcgComment:
    comment = session.get(EcgComment, comment_id)
    if comment is None:
        raise not_found("comment")
    require_person_access(session, user, comment.person_id, write=write)
    return comment


@router.patch("/comments/{comment_id}", response_model=EcgCommentRead)
def update_comment(comment_id: str, body: EcgCommentUpdate, user: CurrentUser, session: SessionDep) -> EcgCommentRead:
    comment = _comment(session, user, comment_id, write=True)
    changes = body.model_fields_set
    if "text" in changes and body.text is not None:
        if comment.kind == "ai" and body.text != comment.text:
            raise bad_request("ecg_ai_comment_readonly", "The text of a saved AI answer cannot be changed")
        comment.text = body.text.strip() if comment.kind == "user" else comment.text
    if "shape" in changes and comment.target == "page":
        comment.shape = body.shape.model_dump(mode="json", exclude_none=True) if body.shape else None
    if comment.target == "trace" and changes & {"lead", "from_ms", "to_ms"}:
        trace = session.get(EcgTrace, comment.trace_id or "")
        if trace is None:
            raise not_found("ecg_trace")
        lead = body.lead if "lead" in changes else comment.lead
        low = body.from_ms if "from_ms" in changes else comment.from_ms
        high = body.to_ms if "to_ms" in changes else comment.to_ms
        comment.lead = lead
        comment.from_ms, comment.to_ms = _check_range(trace, lead, low, high)
    if body.level is not None:
        comment.level = body.level
    if body.tags is not None:
        comment.tags = body.tags
    session.commit()
    return _comment_read(comment, _labels(session, comment.exam_id))


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(comment_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_comment(session, user, comment_id, write=True))
    session.commit()


@router.get("/comments/tags", response_model=list[EcgTagCount])
def comment_tags(person: ReadablePerson, session: SessionDep) -> list[EcgTagCount]:
    """Tags already used by the person (ECG comments first, then other notes) - suggestions for the input."""
    counts: dict[str, list] = {}
    sources = (
        session.scalars(select(EcgComment.tags).where(EcgComment.person_id == person.id)),
        session.scalars(select(Note.tags).where(Note.person_id == person.id)),
    )
    for weight, source in enumerate(sources):
        for tags in source:
            for tag in tags or []:
                entry = counts.setdefault(tag.casefold(), [tag, 0, weight])
                entry[1] += 1
    ordered = sorted(counts.values(), key=lambda e: (e[2], -e[1], e[0].casefold()))
    return [EcgTagCount(tag=tag, count=count) for tag, count, _weight in ordered]


# --- AI selection ---------------------------------------------------------------------------------
@router.post("/ai/preview", response_model=AiPreviewRead, status_code=status.HTTP_201_CREATED)
def ai_preview(body: EcgAiPreviewRequest, user: CurrentUser, session: SessionDep) -> AiPreviewRead:
    """Egress preview (shared ``ai_egress``): renders the selected page regions and curve windows and stores the
    exact outgoing package. 409 ``ai_off`` without a vision-capable provider, 403 ``local_only`` for a blocked cloud
    provider. The browser shows it in the shared ``EgressPreviewDialog`` and confirms it via ``/ai/ask``."""
    require_person_access(session, user, body.person_id)
    exam = get_exam(session, user, body.exam_id)
    if exam.person_id != body.person_id:
        raise bad_request("exam_person_mismatch", "The exam belongs to another person")
    provider = ai.vision_provider(session, exam.person_id)
    try:
        request = ai.build_request(
            session,
            exam=exam,
            items=body.items,
            question=body.question,
            include_measurements=body.include_measurements,
            include_analysis=body.include_analysis,
            include_comments=body.include_comments,
            lang=user_lang(session, user),
            page_image=lambda document, page_no: _page_image(session, document, page_no)[0],
        )
    except ValueError as exc:
        raise bad_request(str(exc), "Invalid selection") from exc
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=request,
            purpose=ai.PURPOSE,
            person_id=exam.person_id,
            user_id=user.id,
            context={"exam_id": exam.id},
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return egress.preview_read(session, row)


@router.post("/ai/ask", response_model=EcgAiAnswer)
def ai_ask(
    body: EcgAiAskRequest, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> EcgAiAnswer:
    """Send exactly the confirmed package (hash-checked, one-shot) and return the guarded answer.

    409 ``preview_stale`` (expired, used, other user or hash mismatch), 403 ``local_only``, 502 ``ai_provider_error``.
    """
    row = session.get(AiEgress, body.preview_id)
    if row is None or row.purpose != ai.PURPOSE:
        raise not_found("preview")
    if row.subject_person_id:
        require_person_access(session, user, row.subject_person_id)
    exam_id = (row.context_json or {}).get("exam_id")
    exam = get_exam(session, user, exam_id if isinstance(exam_id, str) else "")
    row = egress.confirm(
        session,
        preview_id=row.id,
        sha256=body.sha256,
        user_id=user.id,
        purpose=ai.PURPOSE,
        person_id=row.subject_person_id,
        context={"exam_id": exam.id},
    )
    try:
        result = run_async(egress.send(session, row))
    except ProviderError as exc:
        session.commit()
        raise provider_error(exc) from exc
    session.commit()
    answer = result.text if isinstance(result, AiChatResult) else (result.raw_text or "")
    text, replaced = ai.guard(answer.strip(), user_lang(session, user), settings.catalog_dir)
    config = session.get(AiProviderConfig, row.provider_id) if row.provider_id else None
    return EcgAiAnswer(
        text=text,
        model=result.model,
        provider=config.name if config else row.provider_kind,
        replaced=replaced,
        exam_id=exam.id,
        signature=ai_signature(request.app.state.secret, user.id, exam.id, text),
    )
