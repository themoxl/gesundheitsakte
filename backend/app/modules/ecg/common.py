"""Access helpers and the exam read model shared by the routers."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import User, require_person_access
from app.core.documents.models import Document
from app.core.links.models import Link
from app.core.settings.service import get_setting
from app.errors import not_found
from app.i18n import normalize_lang
from app.modules.ecg.models import EcgComment, EcgExam, EcgTrace
from app.modules.ecg.schemas import EcgRead
from app.schemas import EntityRef


def get_exam(session: Session, user: User, exam_id: str, *, write: bool = False) -> EcgExam:
    exam = session.get(EcgExam, exam_id)
    if exam is None:
        raise not_found("ecg_exam")
    require_person_access(session, user, exam.person_id, write=write)
    return exam


def user_lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


def report_documents(session: Session, exam: EcgExam) -> list[Document]:
    """Documents linked to the exam as reports (oldest link first)."""
    return list(
        session.scalars(
            select(Document)
            .join(Link, (Link.to_id == Document.id) & (Link.person_id == Document.person_id))
            .where(
                Link.from_type == "ecg_exam",
                Link.from_id == exam.id,
                Link.to_type == "document",
                Link.relation == "report",
                Link.person_id == exam.person_id,
            )
            .order_by(Link.created_at)
        )
    )


def read_exams(session: Session, exams: list[EcgExam]) -> list[EcgRead]:
    if not exams:
        return []
    ids = [exam.id for exam in exams]
    reports: dict[str, list[EntityRef]] = {}
    rows = session.execute(
        select(Link.from_id, Document.id, Document.title, Document.original_filename)
        .join(Document, (Link.to_id == Document.id) & (Link.person_id == Document.person_id))
        .where(
            Link.from_type == "ecg_exam",
            Link.from_id.in_(ids),
            Link.to_type == "document",
            Link.relation == "report",
            Link.person_id == exams[0].person_id,
        )
        .order_by(Link.created_at)
    )
    for exam_id, doc_id, title, filename in rows:
        reports.setdefault(exam_id, []).append(EntityRef(type="document", id=doc_id, label=title or filename))
    traces: dict[str, tuple[int, int]] = {}
    for exam_id, source, count in session.execute(
        select(EcgTrace.exam_id, EcgTrace.source, func.count())
        .where(EcgTrace.exam_id.in_(ids))
        .group_by(EcgTrace.exam_id, EcgTrace.source)
    ):
        total, reconstructed = traces.get(exam_id, (0, 0))
        traces[exam_id] = (total + count, reconstructed + (count if source == "digitized" else 0))
    comments = dict(
        session.execute(
            select(EcgComment.exam_id, func.count()).where(EcgComment.exam_id.in_(ids)).group_by(EcgComment.exam_id)
        ).all()
    )
    result = []
    for exam in exams:
        item = EcgRead.model_validate(exam)
        item.reports = reports.get(exam.id, [])
        item.trace_count, item.reconstructed_count = traces.get(exam.id, (0, 0))
        item.comment_count = int(comments.get(exam.id, 0))
        result.append(item)
    return result
