"""Router, mounted at ``/api/v1/ecg``: the exam archive (CRUD, report links, the original CSV waveform). Traces,
reconstruction, smartwatch import, comments and the AI selection live in :mod:`app.modules.ecg.studio_api`."""

from datetime import date

import numpy as np
from fastapi import APIRouter, File, Query, Response, UploadFile, status
from sqlalchemy import delete, func, or_, select

from app.core.auth import CurrentUser, ReadablePerson, require_person_access
from app.core.documents.files import content_disposition
from app.core.documents.models import Document
from app.core.links.api import create_link
from app.core.links.models import Link
from app.db import SessionDep
from app.errors import bad_request, not_found
from app.modules.ecg.common import get_exam as load_exam
from app.modules.ecg.common import read_exams
from app.modules.ecg.models import EcgComment, EcgExam, EcgTrace
from app.modules.ecg.schemas import EcgCreate, EcgRead, EcgReportLink, EcgTrendRead, EcgWaveform, EcgWrite
from app.modules.ecg.studio_api import router as studio_router
from app.modules.ecg.traces import new_trace
from app.modules.ecg.waveform import MAX_BYTES, parse_waveform
from app.schemas import Page

router = APIRouter()
_get = load_exam
_read_many = read_exams


@router.get("", response_model=Page[EcgRead])
def list_exams(
    person: ReadablePerson,
    session: SessionDep,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[EcgRead]:
    query = select(EcgExam).where(EcgExam.person_id == person.id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    exams = list(
        session.scalars(
            query.order_by(EcgExam.performed_on.desc(), EcgExam.created_at.desc()).limit(limit).offset(offset)
        )
    )
    return Page(items=_read_many(session, exams), total=total)


@router.get("/trends", response_model=Page[EcgTrendRead])
def trend_entries(
    person: ReadablePerson,
    session: SessionDep,
    date_from: date,
    date_to: date,
    limit: int = Query(1000, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[EcgTrendRead]:
    """ECG dates and reported values in a period, without report texts, comments or signal data."""
    if date_from > date_to:
        raise bad_request("invalid_date_range", "Start date must not be after end date")
    where = (EcgExam.person_id == person.id, EcgExam.performed_on.between(date_from, date_to))
    total = session.scalar(select(func.count()).select_from(EcgExam).where(*where)) or 0
    rows = session.execute(
        select(
            EcgExam.id,
            EcgExam.person_id,
            EcgExam.performed_on,
            EcgExam.kind,
            EcgExam.title,
            EcgExam.heart_rate_bpm,
            EcgExam.qtc_ms,
            EcgExam.qtc_method,
        )
        .where(*where)
        .order_by(EcgExam.performed_on.desc(), EcgExam.id)
        .limit(limit)
        .offset(offset)
    ).mappings()
    return Page(items=[EcgTrendRead.model_validate(row) for row in rows], total=total)


@router.post("", response_model=EcgRead, status_code=status.HTTP_201_CREATED)
def create_exam(body: EcgCreate, user: CurrentUser, session: SessionDep) -> EcgRead:
    require_person_access(session, user, body.person_id, write=True)
    exam = EcgExam(**body.model_dump(by_alias=False))
    session.add(exam)
    session.commit()
    return _read_many(session, [exam])[0]


@router.get("/{exam_id}", response_model=EcgRead)
def get_exam(exam_id: str, user: CurrentUser, session: SessionDep) -> EcgRead:
    return _read_many(session, [_get(session, user, exam_id)])[0]


@router.put("/{exam_id}", response_model=EcgRead)
def update_exam(exam_id: str, body: EcgWrite, user: CurrentUser, session: SessionDep) -> EcgRead:
    exam = _get(session, user, exam_id, write=True)
    for key, value in body.model_dump(by_alias=False).items():
        setattr(exam, key, value)
    session.commit()
    return _read_many(session, [exam])[0]


@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exam(exam_id: str, user: CurrentUser, session: SessionDep) -> None:
    exam = _get(session, user, exam_id, write=True)
    session.execute(delete(EcgComment).where(EcgComment.exam_id == exam.id))
    session.execute(delete(EcgTrace).where(EcgTrace.exam_id == exam.id))
    session.execute(
        delete(Link).where(
            or_(
                (Link.from_type == "ecg_exam") & (Link.from_id == exam.id),
                (Link.to_type == "ecg_exam") & (Link.to_id == exam.id),
            )
        )
    )
    session.delete(exam)
    session.commit()


@router.post("/{exam_id}/reports", response_model=EcgRead, status_code=status.HTTP_201_CREATED)
def link_report(exam_id: str, body: EcgReportLink, user: CurrentUser, session: SessionDep) -> EcgRead:
    exam = _get(session, user, exam_id, write=True)
    document = session.get(Document, body.document_id)
    if document is None or document.person_id != exam.person_id:
        raise bad_request("invalid_document", "Document not found for this person")
    create_link(
        session,
        from_type="ecg_exam",
        from_id=exam.id,
        to_type="document",
        to_id=document.id,
        relation="report",
        person_id=exam.person_id,
        created_by=user.id,
    )
    session.commit()
    return _read_many(session, [exam])[0]


@router.delete("/{exam_id}/reports/{document_id}", response_model=EcgRead)
def unlink_report(exam_id: str, document_id: str, user: CurrentUser, session: SessionDep) -> EcgRead:
    exam = _get(session, user, exam_id, write=True)
    link = session.scalar(
        select(Link).where(
            Link.from_type == "ecg_exam",
            Link.from_id == exam.id,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == "report",
            Link.person_id == exam.person_id,
        )
    )
    if link is None:
        raise not_found("link")
    session.delete(link)
    session.commit()
    return _read_many(session, [exam])[0]


@router.put("/{exam_id}/waveform", response_model=EcgRead)
def upload_waveform(exam_id: str, user: CurrentUser, session: SessionDep, file: UploadFile = File(...)) -> EcgRead:
    exam = _get(session, user, exam_id, write=True)
    if exam.waveform_sample_count:
        raise bad_request("ecg_waveform_exists", "An original waveform is already stored")
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise bad_request("ecg_csv_too_large", "ECG CSV is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise bad_request("invalid_ecg_csv", "Expected UTF-8 CSV") from exc
    waveform = parse_waveform(text)
    exam.waveform_csv = text
    exam.waveform_filename = (file.filename or "ecg.csv")[:300]
    exam.waveform_sample_count = len(waveform.time_ms)
    time_ms = np.array(waveform.time_ms)
    steps = np.diff(time_ms)
    regular = bool(np.allclose(steps, steps[0], rtol=1e-6, atol=1e-9))
    new_trace(
        session,
        exam,
        source="csv",
        label=exam.waveform_filename,
        fs=round(1000.0 / float(steps[0]), 6) if regular and steps[0] > 0 else None,
        leads={name: np.array(values) for name, values in waveform.leads.items()},
        time_ms=None if regular else time_ms,
        t0_ms=waveform.time_ms[0],
        user_id=user.id,
        params={"format": "ga-csv-v1", "t0Ms": waveform.time_ms[0]},
        source_meta={"filename": exam.waveform_filename},
    )
    session.commit()
    return _read_many(session, [exam])[0]


@router.get("/{exam_id}/waveform", response_model=EcgWaveform)
def get_waveform(exam_id: str, user: CurrentUser, session: SessionDep) -> EcgWaveform:
    exam = _get(session, user, exam_id)
    if exam.waveform_csv is None:
        raise not_found("ecg_waveform")
    return parse_waveform(exam.waveform_csv)


@router.get("/{exam_id}/waveform/file")
def download_waveform(exam_id: str, user: CurrentUser, session: SessionDep) -> Response:
    exam = _get(session, user, exam_id)
    if exam.waveform_csv is None:
        raise not_found("ecg_waveform")
    return Response(
        content=exam.waveform_csv,
        media_type="text/csv",
        headers={
            "Content-Disposition": content_disposition(exam.waveform_filename or "ecg.csv", inline=False),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


router.include_router(studio_router)
