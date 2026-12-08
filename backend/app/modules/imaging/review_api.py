"""Review routes (included into the imaging router, ``/api/v1/imaging``): marked slices, comments with scope (own
comments and saved AI answers, ``kind = "ai"``: signed by ``/ai/ask``, text locked), checklist + templates, viewing
progress, own summary and the JSON backup. Reads need read access to the study's person, every change needs write
access (403 ``person_access_denied``)."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, can_access_person, require_person_access
from app.core.auth.models import User
from app.core.notes.models import Note
from app.core.settings.service import get_setting
from app.db import SessionDep, utcnow
from app.deps import SettingsDep
from app.errors import bad_request, not_found
from app.i18n import normalize_lang
from app.modules.imaging import ai, review
from app.modules.imaging.models import (
    ImagingChecklistItem,
    ImagingChecklistTemplate,
    ImagingComment,
    ImagingMark,
    ImagingSeries,
    ImagingStudy,
)
from app.modules.imaging.review_schemas import (
    ImagingChecklistItemRead,
    ImagingChecklistItemUpdate,
    ImagingChecklistPut,
    ImagingChecklistTemplateCreate,
    ImagingChecklistTemplateRead,
    ImagingChecklistTemplateUpdate,
    ImagingCommentCreate,
    ImagingCommentKind,
    ImagingCommentLevel,
    ImagingCommentRead,
    ImagingCommentUpdate,
    ImagingMarkCreate,
    ImagingMarkRead,
    ImagingProgressRead,
    ImagingProgressViewed,
    ImagingReviewExport,
    ImagingReviewImportResult,
    ImagingReviewRead,
    ImagingSeriesProgressRead,
    ImagingSummaryPut,
    ImagingTagCount,
)
from app.schemas import Page

router = APIRouter()


def _study(session: Session, user: User, study_id: str, *, write: bool = False) -> ImagingStudy:
    study = session.get(ImagingStudy, study_id)
    if study is None:
        raise not_found("study")
    require_person_access(session, user, study.person_id, write=write)
    return study


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


# --- review header ----------------------------------------------------------------------------------
@router.get("/studies/{study_id}/review", response_model=ImagingReviewRead)
def get_review(study_id: str, user: CurrentUser, session: SessionDep) -> ImagingReviewRead:
    """Own summary, "zuletzt gesichert" and counters of the study's review data."""
    return review.review_read(session, _study(session, user, study_id))


@router.put("/studies/{study_id}/review/summary", response_model=ImagingReviewRead)
def put_summary(study_id: str, body: ImagingSummaryPut, user: CurrentUser, session: SessionDep) -> ImagingReviewRead:
    """The user's own written summary of the study ("Eigene Zusammenfassung")."""
    study = _study(session, user, study_id, write=True)
    row = review.get_review(session, study, create=True)
    assert row is not None
    text = body.summary.strip()
    if text != row.summary:
        row.summary = text
        row.summary_updated_at = utcnow()
    session.commit()
    return review.review_read(session, study)


@router.post("/studies/{study_id}/review/export", response_model=ImagingReviewExport)
def export_review(study_id: str, user: CurrentUser, session: SessionDep) -> ImagingReviewExport:
    """JSON backup of marks, comments, checklist, progress and own summary. With write access the time is
    remembered as "zuletzt gesichert"."""
    study = _study(session, user, study_id)
    now = utcnow()
    bundle = review.build_export(session, study, now=now)
    if can_access_person(session, user, study.person_id, write=True):
        row = review.get_review(session, study, create=True)
        assert row is not None
        row.exported_at = now
        session.commit()
    return bundle


@router.post("/studies/{study_id}/review/import", response_model=ImagingReviewImportResult)
def import_review(
    study_id: str, body: ImagingReviewExport, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> ImagingReviewImportResult:
    """Merge a JSON backup (never deletes, newer ``updatedAt`` wins, importing twice changes nothing). Saved AI
    answers (``kind = "ai"``) that fail the answer guard are skipped. 400 ``review_study_mismatch`` when the backup
    belongs to another study."""
    study = _study(session, user, study_id, write=True)
    report = review.import_review(session, study, body, user.id, settings.catalog_dir)
    session.commit()
    return ImagingReviewImportResult(
        marks=report.marks,
        comments=report.comments,
        checklist=report.checklist,
        progress=report.progress,
        summary=report.summary,
        skipped=report.skipped,
        review=review.review_read(session, study),
    )


# --- marks ------------------------------------------------------------------------------------------
@router.get("/studies/{study_id}/marks", response_model=Page[ImagingMarkRead])
def list_marks(study_id: str, user: CurrentUser, session: SessionDep) -> Page[ImagingMarkRead]:
    study = _study(session, user, study_id)
    items = review.mark_reads(session, study, review.study_marks(session, study))
    return Page(items=items, total=len(items))


@router.post(
    "/studies/{study_id}/marks",
    response_model=ImagingMarkRead,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The slice was already marked"}},
)
def create_mark(
    study_id: str, body: ImagingMarkCreate, user: CurrentUser, session: SessionDep, response: Response
) -> ImagingMarkRead:
    """Mark a slice (idempotent: an already marked slice answers 200 with the existing mark)."""
    study = _study(session, user, study_id, write=True)
    series = review.image_series(study).get(body.series_id)
    if series is None:
        raise bad_request("mark_series_not_in_study", "The series is not part of this study")
    if body.index >= max(series.frame_count, 1):
        raise bad_request("mark_index_out_of_range", "The slice index is outside the series")
    mark = session.scalar(
        select(ImagingMark).where(ImagingMark.series_id == series.id, ImagingMark.frame_index == body.index)
    )
    if mark is None:
        mark = ImagingMark(
            person_id=study.person_id,
            study_id=study.id,
            series_id=series.id,
            frame_index=body.index,
            sop_uid=body.sop_uid,
            frame=body.frame,
            created_by=user.id,
        )
        session.add(mark)
        session.commit()
    else:
        response.status_code = status.HTTP_200_OK
    return review.mark_reads(session, study, [mark])[0]


@router.delete("/marks/{mark_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mark(mark_id: str, user: CurrentUser, session: SessionDep) -> None:
    mark = session.get(ImagingMark, mark_id)
    if mark is None:
        raise not_found("mark")
    require_person_access(session, user, mark.person_id, write=True)
    session.delete(mark)
    session.commit()


# --- comments ---------------------------------------------------------------------------------------
@router.get("/studies/{study_id}/comments", response_model=Page[ImagingCommentRead])
def list_comments(
    study_id: str,
    user: CurrentUser,
    session: SessionDep,
    series_id: str | None = Query(None, description="With ``index``: only comments that apply to that slice"),
    index: int | None = Query(None, ge=0),
    level: ImagingCommentLevel | None = None,
    kind: ImagingCommentKind | None = Query(None, description="Only own comments (user) or saved AI answers (ai)"),
    tag: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200, description="Title or text contains (case-insensitive)"),
) -> Page[ImagingCommentRead]:
    """All comments of the study (oldest first). ``series_id`` + ``index`` = "Zu diesem Bild" (slice, range,
    whole series and whole study); ``series_id`` alone = comments on that series."""
    study = _study(session, user, study_id)
    rows = review.study_comments(session, study.id)
    if series_id and index is not None:
        rows = [c for c in rows if review.comment_applies(c, series_id, index)]
    elif series_id:
        rows = [c for c in rows if c.series_id == series_id]
    if level:
        rows = [c for c in rows if c.level == level]
    if kind:
        rows = [c for c in rows if c.kind == kind]
    if tag and tag.strip():
        wanted = tag.strip().casefold()
        rows = [c for c in rows if any(x.casefold() == wanted for x in c.tags or [])]
    if q and q.strip():
        needle = q.strip().casefold()
        rows = [c for c in rows if needle in (c.text or "").casefold() or needle in (c.title or "").casefold()]
    series = review.image_series(study)
    return Page(items=[review.comment_read(c, series) for c in rows], total=len(rows))


@router.post("/studies/{study_id}/comments", response_model=ImagingCommentRead, status_code=status.HTTP_201_CREATED)
def create_comment(
    study_id: str, body: ImagingCommentCreate, request: Request, user: CurrentUser, session: SessionDep
) -> ImagingCommentRead:
    """A new comment. ``kind = "ai"`` saves an answer (or image point) of ``/ai/ask`` exactly as returned, with its
    ``signature`` as ``aiSignature`` and its ``aiModel`` (400 ``imaging_ai_signature`` otherwise); the text of such
    a comment stays unchanged. For own comments (``kind = "user"``) ``aiSignature`` and ``aiModel`` are ignored."""
    study = _study(session, user, study_id, write=True)
    ai_comment = body.kind == "ai"
    if ai_comment and not ai.signature_ok(
        request.app.state.secret, user.id, study.id, body.ai_model, body.text, body.ai_signature
    ):
        raise bad_request("imaging_ai_signature", "Only an answer from the AI selection can be saved as AI comment")
    series_id, low, high = review.comment_target(study, body.scope, body.series_id, body.from_index, body.to_index)
    anchored = low is not None
    comment = ImagingComment(
        person_id=study.person_id,
        study_id=study.id,
        series_id=series_id,
        scope=body.scope,
        from_index=low,
        to_index=high,
        sop_uid=body.sop_uid if anchored else None,
        frame=body.frame if anchored else None,
        shape=body.shape.model_dump(mode="json", exclude_none=True) if body.shape and anchored else None,
        title=body.title,
        kind=body.kind,
        ai_model=body.ai_model if ai_comment else None,
        level=body.level,
        tags=body.tags,
        text=body.text if ai_comment else body.text.strip(),
        created_by=user.id,
    )
    session.add(comment)
    session.commit()
    return review.comment_read(comment, review.image_series(study))


def _comment(session: Session, user: User, comment_id: str, *, write: bool) -> ImagingComment:
    comment = session.get(ImagingComment, comment_id)
    if comment is None:
        raise not_found("comment")
    require_person_access(session, user, comment.person_id, write=write)
    return comment


@router.get("/comments/{comment_id}", response_model=ImagingCommentRead)
def get_comment(comment_id: str, user: CurrentUser, session: SessionDep) -> ImagingCommentRead:
    comment = _comment(session, user, comment_id, write=False)
    study = session.get(ImagingStudy, comment.study_id)
    return review.comment_read(comment, review.image_series(study) if study else {})


@router.patch("/comments/{comment_id}", response_model=ImagingCommentRead)
def update_comment(
    comment_id: str, body: ImagingCommentUpdate, user: CurrentUser, session: SessionDep
) -> ImagingCommentRead:
    """Partial update. ``title`` null/empty removes the heading. The text of a saved AI answer cannot change
    (400 ``imaging_ai_text_locked``; sending the unchanged text is fine) - title, level, tags, shape and scope can."""
    comment = _comment(session, user, comment_id, write=True)
    study = session.get(ImagingStudy, comment.study_id)
    if study is None:
        raise not_found("study")
    changes = body.model_fields_set
    if comment.kind == "ai" and body.text is not None and body.text.strip() != comment.text.strip():
        raise bad_request("imaging_ai_text_locked", "The text of a saved AI answer cannot be changed")
    if changes & {"scope", "series_id", "from_index", "to_index"}:
        scope = body.scope if "scope" in changes and body.scope else comment.scope
        series_id = body.series_id if "series_id" in changes else comment.series_id
        low = body.from_index if "from_index" in changes else comment.from_index
        high = body.to_index if "to_index" in changes else comment.to_index
        series_id, low, high = review.comment_target(study, scope, series_id, low, high)
        comment.scope, comment.series_id, comment.from_index, comment.to_index = scope, series_id, low, high
        if low is None:
            comment.sop_uid = comment.frame = comment.shape = None
    anchored = comment.from_index is not None
    if "sop_uid" in changes and anchored:
        comment.sop_uid = body.sop_uid
    if "frame" in changes and anchored:
        comment.frame = body.frame
    if "shape" in changes:
        comment.shape = body.shape.model_dump(mode="json", exclude_none=True) if body.shape and anchored else None
    if "title" in changes:
        comment.title = body.title
    if body.level is not None:
        comment.level = body.level
    if body.tags is not None:
        comment.tags = body.tags
    if body.text is not None and comment.kind != "ai":
        comment.text = body.text.strip()
    session.commit()
    return review.comment_read(comment, review.image_series(study))


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(comment_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_comment(session, user, comment_id, write=True))
    session.commit()


@router.get("/comment-tags", response_model=list[ImagingTagCount])
def comment_tags(person: ReadablePerson, session: SessionDep) -> list[ImagingTagCount]:
    """Tags already used by the person (imaging comments first, then other notes) - suggestions for the input."""
    counts: dict[str, list] = {}
    sources = (
        session.scalars(select(ImagingComment.tags).where(ImagingComment.person_id == person.id)),
        session.scalars(select(Note.tags).where(Note.person_id == person.id)),
    )
    for weight, source in enumerate(sources):
        for tags in source:
            for tag in tags or []:
                entry = counts.setdefault(tag.casefold(), [tag, 0, weight])
                entry[1] += 1
    ordered = sorted(counts.values(), key=lambda e: (e[2], -e[1], e[0].casefold()))
    return [ImagingTagCount(tag=tag, count=count) for tag, count, _weight in ordered]


# --- checklist --------------------------------------------------------------------------------------
def _checklist_page(session: Session, study: ImagingStudy) -> Page[ImagingChecklistItemRead]:
    items = [review.checklist_read(i) for i in review.checklist_items(session, study.id)]
    return Page(items=items, total=len(items))


@router.get("/studies/{study_id}/checklist", response_model=Page[ImagingChecklistItemRead])
def get_checklist(study_id: str, user: CurrentUser, session: SessionDep) -> Page[ImagingChecklistItemRead]:
    return _checklist_page(session, _study(session, user, study_id))


@router.put("/studies/{study_id}/checklist", response_model=Page[ImagingChecklistItemRead])
def put_checklist(
    study_id: str, body: ImagingChecklistPut, user: CurrentUser, session: SessionDep
) -> Page[ImagingChecklistItemRead]:
    """Save the builder: order = list order; items with a known ``id`` keep their answers; new questions get an
    id; questions missing from the list are removed (with their answers)."""
    study = _study(session, user, study_id, write=True)
    review.replace_checklist(session, study, body.items)
    session.commit()
    return _checklist_page(session, study)


@router.patch("/checklist-items/{item_id}", response_model=ImagingChecklistItemRead)
def answer_checklist_item(
    item_id: str, body: ImagingChecklistItemUpdate, user: CurrentUser, session: SessionDep
) -> ImagingChecklistItemRead:
    item = session.get(ImagingChecklistItem, item_id)
    if item is None:
        raise not_found("checklist_item")
    require_person_access(session, user, item.person_id, write=True)
    if body.answer is not None and body.answer != item.answer:
        item.answer = body.answer
        item.answered_at = None if body.answer == "open" else utcnow()
    if body.note is not None:
        item.note = body.note.strip()
    session.commit()
    return review.checklist_read(item)


# --- checklist templates ----------------------------------------------------------------------------
@router.get("/checklist-templates", response_model=Page[ImagingChecklistTemplateRead])
def list_templates(
    person: ReadablePerson, user: CurrentUser, session: SessionDep
) -> Page[ImagingChecklistTemplateRead]:
    """The built-in neutral template (``id = "default"``) followed by the person's saved templates."""
    rows = session.scalars(
        select(ImagingChecklistTemplate)
        .where(ImagingChecklistTemplate.person_id == person.id)
        .order_by(ImagingChecklistTemplate.name)
    )
    items = [review.default_template(_lang(session, user)), *(review.template_read(r) for r in rows)]
    return Page(items=items, total=len(items))


@router.post("/checklist-templates", response_model=ImagingChecklistTemplateRead, status_code=status.HTTP_201_CREATED)
def create_template(
    body: ImagingChecklistTemplateCreate, user: CurrentUser, session: SessionDep
) -> ImagingChecklistTemplateRead:
    """Save a question list as template (also used to import a template from JSON)."""
    require_person_access(session, user, body.person_id, write=True)
    template = ImagingChecklistTemplate(
        person_id=body.person_id, name=body.name.strip(), questions=review.template_questions(body.questions)
    )
    session.add(template)
    session.commit()
    return review.template_read(template)


def _template(session: Session, user: User, template_id: str) -> ImagingChecklistTemplate:
    template = session.get(ImagingChecklistTemplate, template_id)
    if template is None:
        raise not_found("checklist_template")
    require_person_access(session, user, template.person_id, write=True)
    return template


@router.patch("/checklist-templates/{template_id}", response_model=ImagingChecklistTemplateRead)
def update_template(
    template_id: str, body: ImagingChecklistTemplateUpdate, user: CurrentUser, session: SessionDep
) -> ImagingChecklistTemplateRead:
    template = _template(session, user, template_id)
    if body.name is not None:
        template.name = body.name.strip()
    if body.questions is not None:
        template.questions = review.template_questions(body.questions)
    session.commit()
    return review.template_read(template)


@router.delete("/checklist-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(template_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_template(session, user, template_id))
    session.commit()


# --- viewing progress -------------------------------------------------------------------------------
@router.get("/studies/{study_id}/progress", response_model=ImagingProgressRead)
def get_progress(study_id: str, user: CurrentUser, session: SessionDep) -> ImagingProgressRead:
    """Per series: nicht angesehen / angesehen / vollständig durchgeblättert, plus totals."""
    return review.progress_read(session, _study(session, user, study_id))


@router.post("/series/{series_id}/progress", response_model=ImagingSeriesProgressRead)
def record_progress(
    series_id: str, body: ImagingProgressViewed, user: CurrentUser, session: SessionDep
) -> ImagingSeriesProgressRead:
    """Record viewed stack positions (the viewer sends them in batches while scrolling). Idempotent union."""
    series = session.get(ImagingSeries, series_id)
    if series is None or not series.is_image:
        raise not_found("series")
    require_person_access(session, user, series.person_id, write=True)
    ranges = [*review.indices_to_ranges(body.indices), *body.ranges]
    row = review.record_viewed(session, series, ranges)
    session.commit()
    viewed = review.merge_ranges(row.viewed or [], series.frame_count)
    return ImagingSeriesProgressRead(
        series_id=series.id,
        frame_count=series.frame_count,
        viewed_count=row.viewed_count,
        status=review.series_status(row.viewed_count, series.frame_count),  # type: ignore[arg-type]
        viewed=[[low, high] for low, high in viewed],
        first_viewed_at=row.first_viewed_at,
        last_viewed_at=row.last_viewed_at,
        completed_at=row.completed_at,
    )


@router.delete("/studies/{study_id}/progress", status_code=status.HTTP_204_NO_CONTENT)
def reset_progress(study_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Start the review over (forget which slices were seen)."""
    review.reset_progress(session, _study(session, user, study_id, write=True))
    session.commit()
