"""Contract implementations: entity types, timeline, Thea (facts only), export, search, summary.

Review data counts for Thea (comments, progress, checklist) and the user's own texts (comments, checklist
answers, own summary) become facts and search hits. Saved AI answers (comments of kind ``ai``) are always labelled
"KI-Kommentar" / "AI comment", never presented as the user's own observation. Image data never leaves through these
providers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, time

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.core.body.contract import BodyProvider
from app.core.body.derive import derive_body_region, derive_dicom
from app.core.export.contract import ModelExportProvider
from app.core.links.models import Link
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType, ResolvedEntity
from app.i18n import format_date, format_number, translator
from app.modules.imaging.models import (
    ImagingChecklistItem,
    ImagingChecklistTemplate,
    ImagingComment,
    ImagingInstance,
    ImagingMark,
    ImagingReview,
    ImagingSeries,
    ImagingSeriesProgress,
    ImagingStudy,
)
from app.plugins import registry_of
from app.schemas import EntityRef

MODULE = "imaging"
t = translator(__package__)


def study_label(study: ImagingStudy, lang: str = "de") -> str:
    name = study.title or study.description or " / ".join(study.modalities) or t("study.fallback", lang)
    return name


def series_label(series: ImagingSeries, lang: str = "de") -> str:
    if series.description:
        return series.description
    return t("series.fallback", lang, number=series.series_number if series.series_number is not None else "–")


def study_url(study_id: str) -> str:
    return f"/imaging/studies/{study_id}"


def _resolve_series(session: Session, series_id: str) -> ResolvedEntity | None:
    series = session.get(ImagingSeries, series_id)
    if series is None:
        return None
    return ResolvedEntity(
        type="imaging_series",
        id=series.id,
        person_id=series.person_id,
        label=series_label(series),
        url=f"{study_url(series.study_id)}?series={series.id}",
    )


def comment_url(comment: ImagingComment) -> str:
    query = f"?comment={comment.id}"
    if comment.series_id:
        query += f"&series={comment.series_id}"
        if comment.from_index is not None:
            query += f"&index={comment.from_index}"
    return f"{study_url(comment.study_id)}{query}"


def comment_kind_label(comment: ImagingComment, lang: str = "de") -> str:
    """ "Kommentar" or "KI-Kommentar" (saved AI answer)."""
    return t("comment.kind.ai" if comment.kind == "ai" else "comment.kind.user", lang)


def comment_label(comment: ImagingComment, series: ImagingSeries | None, lang: str = "de") -> str:
    kind = comment_kind_label(comment, lang)
    if comment.scope == "study" or series is None:
        return t("comment.label_study", lang, kind=kind)
    name = series_label(series, lang)
    if comment.scope == "series":
        return t("comment.label_series", lang, kind=kind, series=name)
    low = (comment.from_index or 0) + 1
    high = (comment.to_index if comment.to_index is not None else comment.from_index or 0) + 1
    if comment.scope == "range" and high != low:
        return t("comment.label_range", lang, kind=kind, series=name, low=low, high=high)
    return t("comment.label_slice", lang, kind=kind, series=name, slice=low)


def comment_text(comment: ImagingComment) -> str:
    """Title and text in one line ("Halsgefäße: …"), whitespace collapsed."""
    text = " ".join((comment.text or "").split())
    if comment.title:
        return f"{comment.title}: {text}" if text else comment.title
    return text


def comment_location(comment: ImagingComment, series: ImagingSeries | None, lang: str) -> str:
    """ "Serie „T2 tra“ · Schicht 3" / "… · Schichten 3–7" / "Serie „T2 tra“" / "ganze Untersuchung"."""
    if comment.scope == "study" or series is None:
        return t("comment.where_study", lang)
    name = series_label(series, lang)
    if comment.scope == "series":
        return t("comment.where_series", lang, series=name)
    low = (comment.from_index or 0) + 1
    high = (comment.to_index if comment.to_index is not None else comment.from_index or 0) + 1
    if comment.scope == "range" and high != low:
        return t("comment.where_range", lang, series=name, low=low, high=high)
    return t("comment.where_slice", lang, series=name, slice=low)


def _resolve_comment(session: Session, comment_id: str) -> ResolvedEntity | None:
    comment = session.get(ImagingComment, comment_id)
    if comment is None:
        return None
    series = session.get(ImagingSeries, comment.series_id) if comment.series_id else None
    return ResolvedEntity(
        type="imaging_comment",
        id=comment.id,
        person_id=comment.person_id,
        label=comment_label(comment, series),
        url=comment_url(comment),
    )


study_entity = EntityType(name="imaging_study", model=ImagingStudy, label=study_label, url="/imaging/studies/{id}")
series_entity = EntityType(name="imaging_series", model=ImagingSeries, resolve=_resolve_series)
comment_entity = EntityType(name="imaging_comment", model=ImagingComment, resolve=_resolve_comment)


def _imaging_assignments(session: Session, ids: Mapping[str, str]) -> dict[str, tuple[Assignment, ...]]:
    query = (
        select(
            ImagingStudy.id,
            ImagingStudy.person_id,
            ImagingStudy.description,
            ImagingStudy.title,
            ImagingSeries.body_part,
        )
        .outerjoin(
            ImagingSeries,
            and_(
                ImagingSeries.study_id == ImagingStudy.id,
                ImagingSeries.person_id == ImagingStudy.person_id,
                ImagingSeries.is_image.is_(True),
                ImagingSeries.body_part.is_not(None),
            ),
        )
        .where(ImagingStudy.id.in_(ids))
        .distinct()
        .order_by(ImagingStudy.id, ImagingSeries.body_part)
    )
    metadata: dict[str, tuple[str, str | None, list[str]]] = {}
    for study_id, person_id, description, title, body_part in session.execute(query):
        if ids[study_id] != person_id:
            continue
        _, _, body_parts = metadata.setdefault(study_id, (description, title, []))
        if body_part:
            body_parts.append(body_part)

    assignments = {}
    for study_id, (description, title, body_parts) in metadata.items():
        # A whole-body study often has region-specific series. Its title or a standard whole-body tag
        # is authoritative for the study's overall scope.
        from_description = derive_body_region(description)
        whole = next((part for part in from_description if part.area == "whole_body"), None)
        from_series = tuple(dict.fromkeys(part for value in body_parts for part in derive_dicom(value)))
        whole = whole or next((part for part in from_series if part.area == "whole_body"), None)
        # Without a usable series tag, the study description or the user's own title names the region.
        derived = (whole,) if whole else from_series or from_description or derive_body_region(title)
        if derived:
            assignments[study_id] = derived
    return assignments


imaging_body = BodyProvider(ref_type=study_entity.name, derive=_imaging_assignments)


def _at(study: ImagingStudy) -> tuple[datetime, str]:
    if study.study_date is not None:
        return datetime.combine(study.study_date, time(12, 0), tzinfo=UTC), "date"
    return study.created_at, "datetime"


class ImagingTimeline:
    module = MODULE

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None
    ) -> list[TimelineEvent]:
        events = []
        for study in session.scalars(select(ImagingStudy).where(ImagingStudy.person_id == person_id)):
            at, precision = _at(study)
            if (start and at < start) or (end and at >= end):
                continue
            label = study_label(study)
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:imaging_study:{study.id}",
                    person_id=person_id,
                    module=MODULE,
                    kind="imaging_study",
                    at=at,
                    precision=precision,  # type: ignore[arg-type]
                    title=label,
                    summary=" / ".join(study.modalities) or None,
                    icon="scan",
                    ref=EntityRef(type="imaging_study", id=study.id, label=label),
                    url=study_url(study.id),
                    tags=list(study.modalities or []),
                )
            )
        return events


def _links(session: Session, study: ImagingStudy) -> list[Link]:
    return list(
        session.scalars(
            select(Link).where(
                or_(
                    and_(Link.from_type == "imaging_study", Link.from_id == study.id),
                    and_(Link.to_type == "imaging_study", Link.to_id == study.id),
                )
            )
        )
    )


def _report_labels(session: Session, study: ImagingStudy) -> list[TheaEntityRef]:
    """Linked reports/procedures that resolve (other module present) and belong to the same person."""
    try:
        registry = registry_of(session)
    except RuntimeError:
        registry = None
    refs: list[TheaEntityRef] = []
    for link in _links(session, study):
        outgoing = link.from_type == "imaging_study" and link.from_id == study.id
        other_type, other_id = (link.to_type, link.to_id) if outgoing else (link.from_type, link.from_id)
        entity = registry.resolve_entity(session, other_type, other_id) if registry else None
        if entity is not None and entity.person_id in (None, study.person_id):
            refs.append(TheaEntityRef(type=other_type, id=other_id, label=entity.label or other_type))
    return refs


class ImagingThea:
    """Facts only: modality, date, series count, linked report, note counts. Never image interpretation."""

    module = MODULE

    def _studies(self, ctx: ResolvedTheaContext, session: Session) -> list[ImagingStudy]:
        assert ctx.person is not None
        ids = ctx.entity_ids("imaging_study")
        if ctx.selection is not None and ctx.selection.type == "imaging_study":
            ids = [ctx.selection.id, *[i for i in ids if i != ctx.selection.id]]
        series_ids = ctx.entity_ids("imaging_series")
        if ctx.selection is not None and ctx.selection.type == "imaging_series":
            series_ids.insert(0, ctx.selection.id)
        for series_id in series_ids:
            series = session.get(ImagingSeries, series_id)
            if series is not None and series.study_id not in ids:
                ids.append(series.study_id)
        if ids:
            rows = {s.id: s for s in session.scalars(select(ImagingStudy).where(ImagingStudy.id.in_(ids)))}
            return [rows[i] for i in ids if i in rows and rows[i].person_id == ctx.person.id]
        return []

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        library = ctx.ctx.screen == "library" and ctx.selection is None
        studies = [] if library else self._studies(ctx, session)
        out: list[TheaStatement] = []
        if not studies:  # library screen: count + latest study
            rows = list(
                session.scalars(
                    select(ImagingStudy)
                    .where(ImagingStudy.person_id == ctx.person.id)
                    .order_by(ImagingStudy.study_date.desc().nulls_last(), ImagingStudy.created_at.desc())
                )
            )
            if not rows:
                return []
            latest = rows[0]
            ref = TheaEntityRef(type="imaging_study", id=latest.id, label=study_label(latest, lang))
            text = t(
                "thea.library",
                lang,
                count=len(rows),
                modality=" / ".join(latest.modalities) or "–",
                date=format_date(latest.study_date, lang) if latest.study_date else t("thea.no_date", lang),
            )
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [latest.id, str(len(rows))], ctx.data_version),
                    kind="fakt",
                    text=text[:200],
                    sources=[TheaSource(id="Q1", kind="entry", ref=ref)],
                    target=ref,
                )
            )
            return out
        study = studies[0]
        ref = TheaEntityRef(type="imaging_study", id=study.id, label=study_label(study, lang))
        source = TheaSource(id="Q1", kind="entry", ref=ref)
        out.append(
            TheaStatement(
                id=statement_id("fakt", MODULE, [study.id], ctx.data_version),
                kind="fakt",
                text=t(
                    "thea.study",
                    lang,
                    modality=" / ".join(study.modalities) or "–",
                    date=format_date(study.study_date, lang) if study.study_date else t("thea.no_date", lang),
                    series=format_number(study.series_count, lang),
                    frames=format_number(study.frame_count, lang),
                )[:200],
                sources=[source],
                target=ref,
            )
        )
        reports = _report_labels(session, study)
        if reports:
            report = reports[0]
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [study.id, report.id], ctx.data_version),
                    kind="fakt",
                    text=t("thea.report", lang, label=report.label)[:200],
                    sources=[TheaSource(id="Q2", kind="entry", ref=report)],
                    target=report,
                    actions=[],
                )
            )
        else:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, [study.id, "no_report"], ctx.data_version),
                    kind="hinweis",
                    text=t("thea.no_report", lang),
                    target=ref,
                )
            )
        out.extend(self._review_statements(ctx, session, study))
        return out

    def _review_statements(
        self, ctx: ResolvedTheaContext, session: Session, study: ImagingStudy
    ) -> list[TheaStatement]:
        """Counters of the review data: comments per series / for the whole study, questions for the doctor,
        viewing progress and open checklist questions. Never the comment texts themselves."""
        lang = ctx.lang
        out: list[TheaStatement] = []
        study_ref = TheaEntityRef(type="imaging_study", id=study.id, label=study_label(study, lang))
        series = {s.id: s for s in study.series if s.is_image}
        comments = list(session.scalars(select(ImagingComment).where(ImagingComment.study_id == study.id)))
        per_series: dict[str, int] = {}
        for comment in comments:
            if comment.series_id in series:
                per_series[comment.series_id] = per_series.get(comment.series_id, 0) + 1
        for series_id, count in sorted(per_series.items(), key=lambda item: (-item[1], item[0]))[:2]:
            item = series[series_id]
            ref = TheaEntityRef(type="imaging_series", id=item.id, label=series_label(item, lang))
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [item.id, f"comments:{count}"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.comments", lang, count=count, series=series_label(item, lang))[:200],
                    sources=[TheaSource(id="Q1", kind="entry", ref=ref)],
                    target=ref,
                )
            )
        whole = sum(1 for c in comments if c.scope == "study")
        if whole:
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [study.id, f"study_comments:{whole}"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.study_comments", lang, count=whole)[:200],
                    sources=[TheaSource(id="Q1", kind="entry", ref=study_ref)],
                    target=study_ref,
                )
            )
        questions = [c for c in comments if c.level == "question"]
        if questions:
            sources = [
                TheaSource(
                    id=f"Q{i}",
                    kind="entry",
                    ref=TheaEntityRef(
                        type="imaging_comment", id=c.id, label=comment_label(c, series.get(c.series_id or ""), lang)
                    ),
                )
                for i, c in enumerate(questions[:5], start=1)
            ]
            out.append(
                TheaStatement(
                    id=statement_id(
                        "arztfrage", MODULE, [study.id, *sorted(c.id for c in questions)], ctx.data_version
                    ),
                    kind="arztfrage",
                    text=t("thea.questions", lang, count=len(questions))[:200],
                    sources=sources,
                    target=study_ref,
                )
            )
        progress = session.scalars(select(ImagingSeriesProgress).where(ImagingSeriesProgress.study_id == study.id))
        viewed = {p.series_id: p.viewed_count for p in progress if p.series_id in series and p.viewed_count > 0}
        if viewed:
            complete = sum(1 for sid, n in viewed.items() if series[sid].frame_count and n >= series[sid].frame_count)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [study.id, f"progress:{len(viewed)}:{complete}"], ctx.data_version),
                    kind="fakt",
                    text=t("thea.progress", lang, viewed=len(viewed), total=len(series), complete=complete)[:200],
                    sources=[TheaSource(id="Q1", kind="entry", ref=study_ref)],
                    target=study_ref,
                )
            )
        answers = list(
            session.scalars(select(ImagingChecklistItem.answer).where(ImagingChecklistItem.study_id == study.id))
        )
        if answers:
            still_open = sum(1 for a in answers if a == "open")
            out.append(
                TheaStatement(
                    id=statement_id(
                        "hinweis", MODULE, [study.id, f"checklist:{still_open}:{len(answers)}"], ctx.data_version
                    ),
                    kind="hinweis",
                    text=t("thea.checklist", lang, open=still_open, total=len(answers))[:200],
                    target=study_ref,
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        explicit = self._studies(ctx, session)
        studies = explicit or list(
            session.scalars(
                select(ImagingStudy)
                .where(ImagingStudy.person_id == ctx.person.id)
                .order_by(ImagingStudy.study_date.desc().nulls_last())
                .limit(10)
            )
        )
        facts: list[TheaFact] = []

        def add(label: str, value: str, ref: TheaEntityRef, at: datetime | None = None) -> None:
            fact_id = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=fact_id,
                    label=label,
                    value=value,
                    at=at,
                    source=TheaSource(id=fact_id, kind="entry", ref=ref),
                )
            )

        for study in studies:
            ref = TheaEntityRef(type="imaging_study", id=study.id, label=study_label(study, lang))
            at = _at(study)[0] if study.study_date else None
            add(t("facts.modality", lang), " / ".join(study.modalities) or "–", ref, at)
            if study.study_date:
                add(t("facts.date", lang), format_date(study.study_date, lang), ref, at)
            add(t("facts.series_count", lang), str(study.series_count), ref, at)
            for report in _report_labels(session, study):
                add(t("facts.report", lang), report.label, report, at)
        for study in explicit[:1]:  # the user's own texts only for the study on screen
            _own_texts(session, study, lang, add)
        return facts


def _own_texts(
    session: Session, study: ImagingStudy, lang: str, add: Callable[[str, str, TheaEntityRef, datetime | None], None]
) -> None:
    """The user's own words as facts: own summary, comments (newest 20), answered checklist questions. Saved AI
    answers among the comments are labelled as such ("KI-Kommentar …, nicht die eigene Beobachtung")."""
    ref = TheaEntityRef(type="imaging_study", id=study.id, label=study_label(study, lang))
    review = session.scalar(select(ImagingReview).where(ImagingReview.study_id == study.id))
    if review is not None and review.summary.strip():
        add(t("facts.summary", lang), review.summary.strip()[:600], ref, review.summary_updated_at)
    series = {s.id: s for s in study.series if s.is_image}
    comments = session.scalars(
        select(ImagingComment)
        .where(
            ImagingComment.study_id == study.id,
            or_(ImagingComment.text != "", and_(ImagingComment.title.is_not(None), ImagingComment.title != "")),
        )
        .order_by(ImagingComment.updated_at.desc())
        .limit(20)
    )
    for comment in comments:
        owner = series.get(comment.series_id or "")
        where = comment_location(comment, owner, lang)
        key = "facts.comment_ai" if comment.kind == "ai" else "facts.comment"
        label = t(key, lang, where=where, level=t(f"comment.level.{comment.level}", lang))
        comment_ref = TheaEntityRef(type="imaging_comment", id=comment.id, label=comment_label(comment, owner, lang))
        add(label, comment_text(comment)[:400], comment_ref, comment.updated_at)
    items = session.scalars(
        select(ImagingChecklistItem)
        .where(ImagingChecklistItem.study_id == study.id, ImagingChecklistItem.answer != "open")
        .order_by(ImagingChecklistItem.position)
        .limit(30)
    )
    for item in items:
        answer = t(f"checklist.answer.{item.answer}", lang)
        value = f"{answer} – {' '.join(item.note.split())[:300]}" if item.note.strip() else answer
        add(t("facts.checklist", lang, question=item.question[:200]), value, ref, item.answered_at)


imaging_export = ModelExportProvider(
    module=MODULE,
    models=[
        ImagingStudy,
        ImagingSeries,
        ImagingInstance,
        ImagingMark,
        ImagingComment,
        ImagingChecklistItem,
        ImagingChecklistTemplate,
        ImagingSeriesProgress,
        ImagingReview,
    ],
)


class ImagingSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        like = f"%{query}%"
        hits: dict[str, SearchHit] = {}
        stmt = select(ImagingStudy).where(
            or_(
                ImagingStudy.description.ilike(like),
                ImagingStudy.title.ilike(like),
                ImagingStudy.institution.ilike(like),
            )
        )
        if person_id:
            stmt = stmt.where(ImagingStudy.person_id == person_id)
        for study in session.scalars(stmt.limit(30)):
            hits[study.id] = SearchHit(
                module=MODULE,
                type="imaging_study",
                id=study.id,
                person_id=study.person_id,
                title=study_label(study),
                snippet=" / ".join(study.modalities) or None,
                at=_at(study)[0],
                url=study_url(study.id),
                score=0.6,
            )
        series_stmt = select(ImagingSeries).where(
            ImagingSeries.is_image.is_(True),
            or_(ImagingSeries.description.ilike(like), ImagingSeries.modality.ilike(like)),
        )
        if person_id:
            series_stmt = series_stmt.where(ImagingSeries.person_id == person_id)
        for series in session.scalars(series_stmt.limit(30)):
            hits.setdefault(
                f"s:{series.id}",
                SearchHit(
                    module=MODULE,
                    type="imaging_series",
                    id=series.id,
                    person_id=series.person_id,
                    title=series_label(series),
                    snippet=series.modality or None,
                    at=_at(series.study)[0],
                    url=f"{study_url(series.study_id)}?series={series.id}",
                    score=0.5,
                ),
            )
        _review_hits(session, like, person_id, hits)
        return list(hits.values())


def _first_line(text: str, length: int = 100) -> str:
    line = next((part.strip() for part in (text or "").splitlines() if part.strip()), "")
    return line[:length] + ("…" if len(line) > length else "")


def _review_hits(session: Session, like: str, person_id: str | None, hits: dict[str, SearchHit]) -> None:
    """The user's own texts: comments (title or text; saved AI answers labelled "KI-Kommentar" in the snippet),
    checklist questions/answers and own summaries."""
    comments = select(ImagingComment).where(or_(ImagingComment.text.ilike(like), ImagingComment.title.ilike(like)))
    if person_id:
        comments = comments.where(ImagingComment.person_id == person_id)
    for comment in session.scalars(comments.order_by(ImagingComment.updated_at.desc()).limit(30)):
        series = session.get(ImagingSeries, comment.series_id) if comment.series_id else None
        where = comment_label(comment, series)
        first = _first_line(comment.text)
        hits[f"c:{comment.id}"] = SearchHit(
            module=MODULE,
            type="imaging_comment",
            id=comment.id,
            person_id=comment.person_id,
            title=comment.title or first or where,
            snippet=f"{where} · {first}" if comment.title and first else where,
            at=comment.updated_at,
            url=comment_url(comment),
            score=0.55,
        )
    items = select(ImagingChecklistItem).where(
        or_(ImagingChecklistItem.note.ilike(like), ImagingChecklistItem.question.ilike(like))
    )
    if person_id:
        items = items.where(ImagingChecklistItem.person_id == person_id)
    for item in session.scalars(items.limit(30)):
        hits.setdefault(
            f"q:{item.id}",
            SearchHit(
                module=MODULE,
                type="imaging_study",
                id=item.study_id,
                person_id=item.person_id,
                title=item.question[:120],
                snippet=_first_line(item.note) or None,
                at=item.answered_at or item.updated_at,
                url=f"{study_url(item.study_id)}?tab=checklist",
                score=0.45,
            ),
        )
    reviews = select(ImagingReview).where(ImagingReview.summary.ilike(like))
    if person_id:
        reviews = reviews.where(ImagingReview.person_id == person_id)
    for review in session.scalars(reviews.limit(30)):
        study = session.get(ImagingStudy, review.study_id)
        hits.setdefault(
            f"r:{review.id}",
            SearchHit(
                module=MODULE,
                type="imaging_study",
                id=review.study_id,
                person_id=review.person_id,
                title=study_label(study) if study else t("study.fallback", "de"),
                snippet=_first_line(review.summary) or None,
                at=review.summary_updated_at or review.updated_at,
                url=f"{study_url(review.study_id)}?tab=report",
                score=0.5,
            ),
        )


class ImagingSummary:
    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        rows = list(
            session.scalars(
                select(ImagingStudy)
                .where(ImagingStudy.person_id == person_id)
                .order_by(ImagingStudy.study_date.desc().nulls_last(), ImagingStudy.created_at.desc())
                .limit(5)
            )
        )
        items = [
            SummaryItem(
                label=study_label(s),
                value=s.study_date.isoformat() if s.study_date else "",
                detail=t("summary.detail", lang, modality=" / ".join(s.modalities) or "–", series=s.series_count),
                source_ref=EntityRef(type="imaging_study", id=s.id, label=study_label(s)),
            )
            for s in rows
        ]
        return [
            SummarySection(
                key="imaging",
                title_key="imaging:summary.title",
                title=t("summary.title", lang),
                module=MODULE,
                order=400,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]
