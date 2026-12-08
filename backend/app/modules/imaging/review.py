"""Review data of a study: marked slices, comments with scope, checklist (+ templates), viewing progress, the
user's own summary and the JSON backup ("Notizenspeicher") with an idempotent merge on import.

Services never commit (the API does). Texts are the user's own - except comments of kind ``ai`` (saved, guarded AI
answers, always labelled as such); nothing here judges images."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.errors import ApiError, bad_request
from app.i18n import translator
from app.modules.imaging import ai
from app.modules.imaging.models import (
    ImagingChecklistItem,
    ImagingChecklistTemplate,
    ImagingComment,
    ImagingMark,
    ImagingReview,
    ImagingSeries,
    ImagingSeriesProgress,
    ImagingStudy,
)
from app.modules.imaging.providers import series_label, study_label
from app.modules.imaging.review_schemas import (
    ImagingChecklistItemRead,
    ImagingChecklistQuestion,
    ImagingChecklistTemplateRead,
    ImagingCommentRead,
    ImagingExportChecklistItem,
    ImagingExportComment,
    ImagingExportMark,
    ImagingExportProgress,
    ImagingExportSeries,
    ImagingExportStudy,
    ImagingExportSummary,
    ImagingImportCount,
    ImagingMarkRead,
    ImagingProgressRead,
    ImagingReviewExport,
    ImagingReviewRead,
    ImagingSeriesProgressRead,
    ImagingShape,
)

t = translator(__package__)
DEFAULT_TEMPLATE_ID = "default"
DEFAULT_QUESTIONS = 8
HEX_ID = re.compile(r"^[0-9a-f]{32}$")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


# --- small helpers ----------------------------------------------------------------------------------
def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def first_line(text: str, length: int = 120) -> str:
    line = next((part.strip() for part in (text or "").splitlines() if part.strip()), "")
    return line[:length] + ("…" if len(line) > length else "")


def image_series(study: ImagingStudy) -> dict[str, ImagingSeries]:
    return {s.id: s for s in study.series if s.is_image}


def _newest(values: Iterable[datetime | None]) -> datetime | None:
    present = [aware(v) for v in values if v is not None]
    return max((v for v in present if v is not None), default=None)


# --- ranges (viewing progress) ----------------------------------------------------------------------
def merge_ranges(ranges: Iterable[Sequence[int]], count: int | None = None) -> list[list[int]]:
    """Sorted, merged, closed ranges; clipped to ``0..count-1`` when ``count`` is given."""
    clean: list[tuple[int, int]] = []
    for item in ranges:
        if len(item) < 2:
            continue
        low, high = int(min(item[0], item[1])), int(max(item[0], item[1]))
        if count is not None:
            low, high = max(low, 0), min(high, count - 1)
        if low < 0 or high < low:
            continue
        clean.append((low, high))
    clean.sort()
    merged: list[list[int]] = []
    for low, high in clean:
        if merged and low <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    return merged


def range_count(ranges: Iterable[Sequence[int]]) -> int:
    return sum(high - low + 1 for low, high in ranges)


def indices_to_ranges(indices: Iterable[int]) -> list[list[int]]:
    return merge_ranges([i, i] for i in indices)


# --- comments ---------------------------------------------------------------------------------------
def comment_target(
    study: ImagingStudy,
    scope: str,
    series_id: str | None,
    from_index: int | None,
    to_index: int | None,
) -> tuple[str | None, int | None, int | None]:
    """Validate scope + series + indices against the study; returns the normalised ``(series_id, from, to)``.

    400 ``comment_series_required`` / ``comment_series_not_in_study`` / ``comment_index_required`` /
    ``comment_index_out_of_range``."""
    if scope == "study":
        return None, None, None
    if not series_id:
        raise bad_request("comment_series_required", "This scope needs a series")
    series = image_series(study).get(series_id)
    if series is None:
        raise bad_request("comment_series_not_in_study", "The series is not part of this study")
    if scope == "series":
        return series.id, None, None
    if from_index is None:
        raise bad_request("comment_index_required", "This scope needs a slice index")
    end = from_index if scope == "slice" or to_index is None else to_index
    low, high = min(from_index, end), max(from_index, end)
    if high >= max(series.frame_count, 1):
        raise bad_request("comment_index_out_of_range", "The slice index is outside the series")
    return series.id, low, high


def comment_applies(comment: ImagingComment, series_id: str, index: int) -> bool:
    """Does the comment belong to the shown slice ("Zu diesem Bild")?"""
    if comment.scope == "study":
        return True
    if comment.series_id != series_id:
        return False
    if comment.scope == "series":
        return True
    low = comment.from_index if comment.from_index is not None else -1
    high = comment.to_index if comment.to_index is not None else low
    return low <= index <= high


def comment_read(comment: ImagingComment, series: dict[str, ImagingSeries]) -> ImagingCommentRead:
    owner = series.get(comment.series_id) if comment.series_id else None
    shape = ImagingShape.model_validate(comment.shape) if comment.shape else None
    return ImagingCommentRead(
        id=comment.id,
        study_id=comment.study_id,
        person_id=comment.person_id,
        series_id=comment.series_id,
        series_label=series_label(owner) if owner else None,
        scope=comment.scope,  # type: ignore[arg-type]
        from_index=comment.from_index,
        to_index=comment.to_index,
        sop_uid=comment.sop_uid,
        frame=comment.frame,
        shape=shape,
        title=comment.title,
        kind=comment.kind,  # type: ignore[arg-type]
        ai_model=comment.ai_model,
        level=comment.level,  # type: ignore[arg-type]
        tags=list(comment.tags or []),
        text=comment.text,
        created_by=comment.created_by,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def study_comments(session: Session, study_id: str) -> list[ImagingComment]:
    return list(
        session.scalars(
            select(ImagingComment).where(ImagingComment.study_id == study_id).order_by(ImagingComment.created_at)
        )
    )


# --- marks ------------------------------------------------------------------------------------------
def mark_reads(session: Session, study: ImagingStudy, marks: Sequence[ImagingMark]) -> list[ImagingMarkRead]:
    series = image_series(study)
    comments = [c for c in study_comments(session, study.id) if c.scope in ("slice", "range")]
    out: list[ImagingMarkRead] = []
    for mark in marks:
        owner = series.get(mark.series_id)
        if owner is None:
            continue
        here = [c for c in comments if comment_applies(c, mark.series_id, mark.frame_index)]
        here.sort(key=lambda c: (c.scope != "slice", c.created_at))
        preview = next((c.title or first_line(c.text) for c in here if c.title or first_line(c.text)), None)
        out.append(
            ImagingMarkRead(
                id=mark.id,
                study_id=mark.study_id,
                series_id=mark.series_id,
                index=mark.frame_index,
                sop_uid=mark.sop_uid,
                frame=mark.frame,
                series_label=series_label(owner),
                series_number=owner.series_number,
                frame_count=owner.frame_count,
                comment_count=len(here),
                comment_preview=preview,
                created_at=mark.created_at,
            )
        )
    return out


def study_marks(session: Session, study: ImagingStudy) -> list[ImagingMark]:
    order = {s.id: (s.series_number is None, s.series_number or 0, s.id) for s in study.series}
    rows = list(session.scalars(select(ImagingMark).where(ImagingMark.study_id == study.id)))
    return sorted(rows, key=lambda m: (order.get(m.series_id, (True, 0, m.series_id)), m.frame_index))


# --- checklist --------------------------------------------------------------------------------------
def checklist_items(session: Session, study_id: str) -> list[ImagingChecklistItem]:
    return list(
        session.scalars(
            select(ImagingChecklistItem)
            .where(ImagingChecklistItem.study_id == study_id)
            .order_by(ImagingChecklistItem.position, ImagingChecklistItem.created_at)
        )
    )


def checklist_read(item: ImagingChecklistItem) -> ImagingChecklistItemRead:
    return ImagingChecklistItemRead(
        id=item.id,
        study_id=item.study_id,
        position=item.position,
        question=item.question,
        hint=item.hint,
        answer=item.answer,  # type: ignore[arg-type]
        note=item.note,
        answered_at=item.answered_at,
        updated_at=item.updated_at,
    )


def replace_checklist(
    session: Session, study: ImagingStudy, questions: Sequence[ImagingChecklistQuestion]
) -> list[ImagingChecklistItem]:
    """Builder save: keep answers of kept ids, update texts and order, add new questions, remove missing ones."""
    existing = {item.id: item for item in checklist_items(session, study.id)}
    kept: set[str] = set()
    result: list[ImagingChecklistItem] = []
    for position, question in enumerate(questions):
        item = existing.get(question.id) if question.id else None
        if item is None or item.id in kept:
            item = ImagingChecklistItem(person_id=study.person_id, study_id=study.id)
            session.add(item)
        if item.question != question.question:
            item.question = question.question
        if item.hint != question.hint:
            item.hint = question.hint
        if item.position != position:
            item.position = position
        if item.id:
            kept.add(item.id)
        result.append(item)
    for item_id, item in existing.items():
        if item_id not in kept:
            session.delete(item)
    session.flush()
    return result


def default_template(lang: str) -> ImagingChecklistTemplateRead:
    questions = [
        ImagingChecklistQuestion(
            id=f"default-{n}",
            question=t(f"checklist.default.q{n}.question", lang),
            hint=t(f"checklist.default.q{n}.hint", lang),
        )
        for n in range(1, DEFAULT_QUESTIONS + 1)
    ]
    return ImagingChecklistTemplateRead(
        id=DEFAULT_TEMPLATE_ID,
        person_id=None,
        name=t("checklist.default.name", lang),
        builtin=True,
        questions=questions,
        updated_at=None,
    )


def template_read(template: ImagingChecklistTemplate) -> ImagingChecklistTemplateRead:
    questions = []
    for raw in template.questions or []:
        try:
            questions.append(ImagingChecklistQuestion.model_validate({**raw, "id": None}))
        except ValueError:
            continue
    return ImagingChecklistTemplateRead(
        id=template.id,
        person_id=template.person_id,
        name=template.name,
        builtin=False,
        questions=questions,
        updated_at=template.updated_at,
    )


def template_questions(questions: Sequence[ImagingChecklistQuestion]) -> list[dict[str, Any]]:
    return [{"question": q.question, "hint": q.hint} for q in questions]


# --- progress ---------------------------------------------------------------------------------------
def progress_rows(session: Session, study_id: str) -> dict[str, ImagingSeriesProgress]:
    rows = session.scalars(select(ImagingSeriesProgress).where(ImagingSeriesProgress.study_id == study_id))
    return {row.series_id: row for row in rows}


def record_viewed(
    session: Session, series: ImagingSeries, ranges: Iterable[Sequence[int]], *, at: datetime | None = None
) -> ImagingSeriesProgress:
    """Union the viewed stack positions into the series' progress row (created on first use)."""
    now = at or utcnow()
    row = session.scalar(select(ImagingSeriesProgress).where(ImagingSeriesProgress.series_id == series.id))
    if row is None:
        row = ImagingSeriesProgress(
            person_id=series.person_id, study_id=series.study_id, series_id=series.id, viewed=[], viewed_count=0
        )
        session.add(row)
    merged = merge_ranges([*(row.viewed or []), *ranges], series.frame_count)
    if merged != (row.viewed or []):
        row.viewed = merged
        row.viewed_count = range_count(merged)
    if row.viewed_count:
        row.first_viewed_at = row.first_viewed_at or now
        row.last_viewed_at = now
        if row.completed_at is None and series.frame_count and row.viewed_count >= series.frame_count:
            row.completed_at = now
    return row


def series_status(viewed_count: int, frame_count: int) -> str:
    if viewed_count <= 0:
        return "unseen"
    return "complete" if frame_count and viewed_count >= frame_count else "viewed"


def progress_read(session: Session, study: ImagingStudy) -> ImagingProgressRead:
    rows = progress_rows(session, study.id)
    images = sorted(image_series(study).values(), key=lambda s: (s.series_number is None, s.series_number or 0))
    items: list[ImagingSeriesProgressRead] = []
    for series in images:
        row = rows.get(series.id)
        viewed = merge_ranges(row.viewed or [], series.frame_count) if row else []
        count = range_count(viewed)
        items.append(
            ImagingSeriesProgressRead(
                series_id=series.id,
                frame_count=series.frame_count,
                viewed_count=count,
                status=series_status(count, series.frame_count),  # type: ignore[arg-type]
                viewed=[[low, high] for low, high in viewed],
                first_viewed_at=row.first_viewed_at if row else None,
                last_viewed_at=row.last_viewed_at if row else None,
                completed_at=row.completed_at if row else None,
            )
        )
    return ImagingProgressRead(
        study_id=study.id,
        series=items,
        series_total=len(items),
        series_viewed=sum(1 for i in items if i.status != "unseen"),
        series_complete=sum(1 for i in items if i.status == "complete"),
        frames_total=sum(i.frame_count for i in items),
        frames_viewed=sum(i.viewed_count for i in items),
    )


# --- review header ----------------------------------------------------------------------------------
def get_review(session: Session, study: ImagingStudy, *, create: bool = False) -> ImagingReview | None:
    review = session.scalar(select(ImagingReview).where(ImagingReview.study_id == study.id))
    if review is None and create:
        review = ImagingReview(person_id=study.person_id, study_id=study.id, summary="")
        session.add(review)
    return review


def review_read(session: Session, study: ImagingStudy) -> ImagingReviewRead:
    review = get_review(session, study)
    mark_newest = session.scalar(select(func.max(ImagingMark.created_at)).where(ImagingMark.study_id == study.id))
    comment_newest = session.scalar(
        select(func.max(ImagingComment.updated_at)).where(ImagingComment.study_id == study.id)
    )
    items = checklist_items(session, study.id)
    last_change = _newest(
        [
            mark_newest,
            comment_newest,
            *(i.updated_at for i in items),
            review.summary_updated_at if review else None,
        ]
    )
    exported = aware(review.exported_at) if review else None
    return ImagingReviewRead(
        study_id=study.id,
        summary=review.summary if review else "",
        summary_updated_at=review.summary_updated_at if review else None,
        exported_at=review.exported_at if review else None,
        imported_at=review.imported_at if review else None,
        last_change_at=last_change,
        changed_since_export=last_change is not None and (exported is None or last_change > exported),
        mark_count=session.scalar(select(func.count()).where(ImagingMark.study_id == study.id)) or 0,
        comment_count=session.scalar(select(func.count()).where(ImagingComment.study_id == study.id)) or 0,
        checklist_total=len(items),
        checklist_open=sum(1 for i in items if i.answer == "open"),
    )


def reset_progress(session: Session, study: ImagingStudy) -> None:
    session.execute(delete(ImagingSeriesProgress).where(ImagingSeriesProgress.study_id == study.id))


# --- JSON backup ------------------------------------------------------------------------------------
def build_export(session: Session, study: ImagingStudy, *, now: datetime | None = None) -> ImagingReviewExport:
    series = image_series(study)
    ordered = sorted(series.values(), key=lambda s: (s.series_number is None, s.series_number or 0))
    review = get_review(session, study)
    progress = progress_rows(session, study.id)
    return ImagingReviewExport(
        exported_at=now or utcnow(),
        study=ImagingExportStudy(study_uid=study.study_uid, label=study_label(study), study_date=study.study_date),
        series=[
            ImagingExportSeries(
                series_uid=s.series_uid, series_number=s.series_number, label=series_label(s), frame_count=s.frame_count
            )
            for s in ordered
        ],
        marks=[
            ImagingExportMark(
                series_uid=series[m.series_id].series_uid,
                index=m.frame_index,
                sop_uid=m.sop_uid,
                frame=m.frame,
                created_at=m.created_at,
            )
            for m in study_marks(session, study)
            if m.series_id in series
        ],
        comments=[
            ImagingExportComment(
                id=c.id,
                scope=c.scope,  # type: ignore[arg-type]
                series_uid=series[c.series_id].series_uid if c.series_id in series else None,
                from_index=c.from_index,
                to_index=c.to_index,
                sop_uid=c.sop_uid,
                frame=c.frame,
                shape=ImagingShape.model_validate(c.shape) if c.shape else None,
                title=c.title,
                kind=c.kind,  # type: ignore[arg-type]
                ai_model=c.ai_model,
                level=c.level,  # type: ignore[arg-type]
                tags=list(c.tags or []),
                text=c.text,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c in study_comments(session, study.id)
            if c.scope == "study" or c.series_id in series
        ],
        checklist=[
            ImagingExportChecklistItem(
                id=i.id,
                position=i.position,
                question=i.question,
                hint=i.hint,
                answer=i.answer,  # type: ignore[arg-type]
                note=i.note,
                answered_at=i.answered_at,
                updated_at=i.updated_at,
            )
            for i in checklist_items(session, study.id)
        ],
        progress=[
            ImagingExportProgress(
                series_uid=series[p.series_id].series_uid,
                viewed=[(low, high) for low, high in p.viewed or []],
                first_viewed_at=p.first_viewed_at,
                last_viewed_at=p.last_viewed_at,
                completed_at=p.completed_at,
            )
            for p in progress.values()
            if p.series_id in series and p.viewed
        ],
        summary=ImagingExportSummary(text=review.summary, updated_at=review.summary_updated_at)
        if review and review.summary
        else None,
    )


def _local_id(session: Session, model: type[Any], study_id: str, incoming: str) -> tuple[str, Any]:
    """Map a backup id to this study: same id if free or already ours, else a stable derived id (so importing the
    same file twice never duplicates). Returns ``(id, existing_row_or_None)``."""
    candidate = incoming if HEX_ID.match(incoming) else None
    if candidate is not None:
        row = session.get(model, candidate)
        if row is None or row.study_id == study_id:
            return candidate, row
    derived = hashlib.sha256(f"{study_id}:{incoming}".encode()).hexdigest()[:32]
    return derived, session.get(model, derived)


def _newer(incoming: datetime | None, current: datetime | None) -> bool:
    return (aware(incoming) or EPOCH) > (aware(current) or EPOCH)


class ImportReport:
    def __init__(self) -> None:
        self.marks = ImagingImportCount()
        self.comments = ImagingImportCount()
        self.checklist = ImagingImportCount()
        self.progress = ImagingImportCount()
        self.summary = ImagingImportCount()
        self.skipped = 0


def _ai_comment_ok(comment: ImagingExportComment, catalog_dir: Path | None) -> bool:
    """A backup entry labelled as AI answer must still pass the answer guard (a backup file can be edited)."""
    texts = [comment.text, comment.title or ""]
    return not any(text.strip() and ai.guard(text, "de", catalog_dir)[1] for text in texts)


def import_review(
    session: Session,
    study: ImagingStudy,
    bundle: ImagingReviewExport,
    user_id: str,
    catalog_dir: Path | None = None,
) -> ImportReport:
    """Merge a backup into the study (never deletes; newer ``updatedAt`` wins; repeatable without duplicates).
    Comments of kind ``ai`` whose text or title fails the answer guard are skipped.

    400 ``review_study_mismatch`` if the backup belongs to another study (DICOM Study Instance UID)."""
    if bundle.study.study_uid != study.study_uid:
        raise bad_request("review_study_mismatch", "The backup belongs to another study")
    report = ImportReport()
    by_uid = {s.series_uid: s for s in image_series(study).values()}
    now = utcnow()

    marks = {
        (m.series_id, m.frame_index)
        for m in session.scalars(select(ImagingMark).where(ImagingMark.study_id == study.id))
    }
    for entry in bundle.marks:
        series = by_uid.get(entry.series_uid)
        if series is None or entry.index >= max(series.frame_count, 1):
            report.skipped += 1
            continue
        if (series.id, entry.index) in marks:
            report.marks.unchanged += 1
            continue
        session.add(
            ImagingMark(
                person_id=study.person_id,
                study_id=study.id,
                series_id=series.id,
                frame_index=entry.index,
                sop_uid=entry.sop_uid,
                frame=entry.frame,
                created_by=user_id,
                created_at=aware(entry.created_at) or now,
                updated_at=aware(entry.created_at) or now,
            )
        )
        marks.add((series.id, entry.index))
        report.marks.added += 1

    for comment in bundle.comments:
        series = by_uid.get(comment.series_uid) if comment.series_uid else None
        if comment.scope != "study" and series is None:
            report.skipped += 1
            continue
        if comment.kind == "ai" and not _ai_comment_ok(comment, catalog_dir):
            report.skipped += 1
            continue
        try:
            series_id, low, high = comment_target(
                study, comment.scope, series.id if series else None, comment.from_index, comment.to_index
            )
        except ApiError:
            report.skipped += 1
            continue
        local_id, row = _local_id(session, ImagingComment, study.id, comment.id)
        values = {
            "scope": comment.scope,
            "series_id": series_id,
            "from_index": low,
            "to_index": high,
            "sop_uid": comment.sop_uid if low is not None else None,
            "frame": comment.frame if low is not None else None,
            "shape": comment.shape.model_dump(mode="json", exclude_none=True)
            if comment.shape and low is not None
            else None,
            "title": comment.title,
            "kind": comment.kind,
            "ai_model": comment.ai_model if comment.kind == "ai" else None,
            "level": comment.level,
            "tags": list(comment.tags),
            "text": comment.text,
        }
        if row is None:
            session.add(
                ImagingComment(
                    id=local_id,
                    person_id=study.person_id,
                    study_id=study.id,
                    created_by=user_id,
                    created_at=aware(comment.created_at) or now,
                    updated_at=aware(comment.updated_at) or now,
                    **values,
                )
            )
            report.comments.added += 1
        elif _newer(comment.updated_at, row.updated_at):
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = aware(comment.updated_at) or now
            report.comments.updated += 1
        else:
            report.comments.unchanged += 1

    items = checklist_items(session, study.id)
    position = max((i.position for i in items), default=-1) + 1
    for entry in sorted(bundle.checklist, key=lambda e: e.position):
        local_id, row = _local_id(session, ImagingChecklistItem, study.id, entry.id)
        values = {
            "question": entry.question,
            "hint": entry.hint,
            "answer": entry.answer,
            "note": entry.note,
            "answered_at": aware(entry.answered_at),
        }
        if row is None:
            session.add(
                ImagingChecklistItem(
                    id=local_id,
                    person_id=study.person_id,
                    study_id=study.id,
                    position=position,
                    updated_at=aware(entry.updated_at) or now,
                    **values,
                )
            )
            position += 1
            report.checklist.added += 1
        elif _newer(entry.updated_at, row.updated_at):
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = aware(entry.updated_at) or now
            report.checklist.updated += 1
        else:
            report.checklist.unchanged += 1

    for entry in bundle.progress:
        series = by_uid.get(entry.series_uid)
        if series is None:
            report.skipped += 1
            continue
        current = session.scalar(select(ImagingSeriesProgress).where(ImagingSeriesProgress.series_id == series.id))
        before = merge_ranges(current.viewed or [], series.frame_count) if current else []
        merged = merge_ranges([*before, *entry.viewed], series.frame_count)
        if merged == before:
            report.progress.unchanged += 1
            continue
        previous_last = aware(current.last_viewed_at) if current else None
        row = record_viewed(session, series, merged, at=aware(entry.last_viewed_at) or now)
        row.last_viewed_at = _newest([previous_last, row.last_viewed_at])
        row.first_viewed_at = min(
            (v for v in (aware(row.first_viewed_at), aware(entry.first_viewed_at)) if v is not None), default=None
        )
        if current is None:
            report.progress.added += 1
        else:
            report.progress.updated += 1

    if bundle.summary and bundle.summary.text.strip():
        review = get_review(session, study, create=True)
        assert review is not None
        if not review.summary.strip():
            review.summary = bundle.summary.text
            review.summary_updated_at = aware(bundle.summary.updated_at) or now
            report.summary.added += 1
        elif review.summary != bundle.summary.text and _newer(bundle.summary.updated_at, review.summary_updated_at):
            review.summary = bundle.summary.text
            review.summary_updated_at = aware(bundle.summary.updated_at) or now
            report.summary.updated += 1
        else:
            report.summary.unchanged += 1
    review = get_review(session, study, create=True)
    assert review is not None
    review.imported_at = now
    session.flush()
    return report
