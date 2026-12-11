"""Contracts of the ECG module: timeline, Thea (rule statements + facts), doctor-visit summary, search, export.

Thea and search see trace metadata, analysis summaries and the user's comments - never raw signals (those reach
a model only through the AI selection with its egress preview).
"""

from collections.abc import Mapping
from datetime import UTC, datetime, time

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.core.body.contract import BodyProvider
from app.core.body.derive import derive_ecg
from app.core.export.contract import ModelExportProvider
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import ResolvedTheaContext, TheaEntityRef, TheaFact, TheaSource, TheaStatement, statement_id
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType
from app.i18n import format_date, format_number, translator
from app.modules.ecg.models import EcgComment, EcgExam, EcgTrace
from app.schemas import EntityRef

MODULE = "ecg"
ENTITY = "ecg_exam"
t = translator(__package__)
ecg_entity = EntityType(name=ENTITY, model=EcgExam, label=lambda exam: exam.title, url="/ecg/{id}")
ecg_export = ModelExportProvider(module=MODULE, models=[EcgExam, EcgTrace, EcgComment])
METRICS = (
    ("heart_rate_bpm", "bpm"),
    ("pr_ms", "ms"),
    ("qrs_ms", "ms"),
    ("qt_ms", "ms"),
    ("qtc_ms", "ms"),
    ("axis_deg", "°"),
    ("duration_minutes", "min"),
)


def _ecg_assignments(session: Session, ids: Mapping[str, str]) -> dict[str, tuple[Assignment, ...]]:
    query = select(EcgExam.id, EcgExam.person_id).where(EcgExam.id.in_(ids))
    assignment = derive_ecg()
    return {exam_id: assignment for exam_id, person_id in session.execute(query) if ids[exam_id] == person_id}


ecg_body = BodyProvider(ref_type=ecg_entity.name, derive=_ecg_assignments)


def _at(exam: EcgExam) -> datetime:
    return datetime.combine(exam.performed_on, time(12), tzinfo=UTC)


def _ref(exam: EcgExam) -> EntityRef:
    return EntityRef(type=ENTITY, id=exam.id, label=exam.title)


def _source(exam: EcgExam, qid: str, kind: str = "entry", locator: str | None = None) -> TheaSource:
    return TheaSource(
        id=qid,
        kind=kind,  # type: ignore[arg-type]
        ref=TheaEntityRef(type=ENTITY, id=exam.id, label=exam.title),
        locator=locator,
    )


def _traces_key(count: int, reconstructed: int) -> str:
    key = "thea.traces_one" if count == 1 else "thea.traces"
    return f"{key}_reconstructed" if reconstructed else key


def _comments_key(levels: list[str]) -> str:
    questions = levels.count("question")
    if len(levels) == 1:
        return "thea.comments_one_question" if questions else "thea.comments_one"
    return "thea.comments_questions" if questions else "thea.comments"


def _trace_counts(session: Session, exam_ids: list[str]) -> dict[str, int]:
    if not exam_ids:
        return {}
    rows = session.execute(
        select(EcgTrace.exam_id, func.count()).where(EcgTrace.exam_id.in_(exam_ids)).group_by(EcgTrace.exam_id)
    )
    return {exam_id: count for exam_id, count in rows}


def _query(person_id: str):
    return (
        select(EcgExam)
        .where(EcgExam.person_id == person_id)
        .order_by(EcgExam.performed_on.desc(), EcgExam.created_at.desc())
    )


class EcgTimeline:
    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"):
        rows = [
            row
            for row in session.scalars(_query(person_id))
            if (start is None or _at(row) >= start) and (end is None or _at(row) < end)
        ]
        counts = _trace_counts(session, [row.id for row in rows])

        def summary(row: EcgExam) -> str:
            kind = t(f"kind.{row.kind}", lang)
            count = counts.get(row.id, 0)
            if not count:
                return kind
            return t("timeline.traces_one" if count == 1 else "timeline.traces", lang, kind=kind, count=count)

        return [
            TimelineEvent(
                id=f"ecg:ecg_exam:{row.id}",
                person_id=person_id,
                module=MODULE,
                kind=ENTITY,
                at=_at(row),
                precision="date",
                title=row.title,
                summary=summary(row),
                icon="activity",
                ref=_ref(row),
                url=f"/ecg/{row.id}",
            )
            for row in rows
        ]


class EcgThea:
    module = MODULE

    def _rows(self, ctx: ResolvedTheaContext, session: Session) -> list[EcgExam]:
        if ctx.person is None:
            return []
        query = _query(ctx.person.id)
        if ctx.selection is not None and ctx.selection.type == ENTITY:
            query = query.where(EcgExam.id == ctx.selection.id)
        return list(session.scalars(query.limit(20)))

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        rows = self._rows(ctx, session)
        if not rows:
            return []
        row = rows[0]
        source = _source(row, "Q1")
        statements = [
            TheaStatement(
                id=statement_id("fakt", MODULE, [row.id], ctx.data_version),
                kind="fakt",
                text=t(
                    "thea.recorded",
                    ctx.lang,
                    kind=t(f"kind.{row.kind}", ctx.lang),
                    date=format_date(row.performed_on, ctx.lang),
                ),
                sources=[source],
                target=source.ref,
            )
        ]
        if ctx.selection is None or ctx.selection.type != ENTITY:
            return statements
        traces = list(session.scalars(select(EcgTrace).where(EcgTrace.exam_id == row.id).order_by(EcgTrace.created_at)))
        if traces:
            reconstructed = sum(1 for trace in traces if trace.source == "digitized")
            statements.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, "traces", str(len(traces))], ctx.data_version),
                    kind="fakt",
                    text=t(
                        _traces_key(len(traces), reconstructed),
                        ctx.lang,
                        count=len(traces),
                        reconstructed=reconstructed,
                    ),
                    sources=[source],
                    target=source.ref,
                )
            )
            analysed = next((tr for tr in traces if (tr.analysis_summary or {}).get("beats")), None)
            if analysed is not None and analysed.analysis_summary:
                derived = _source(row, "Q1", "derived", t("field.analysis", ctx.lang))
                statements.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [analysed.id, "analysis"], ctx.data_version),
                        kind="fakt",
                        text=t(
                            "thea.analysis",
                            ctx.lang,
                            trace=analysed.label,
                            beats=analysed.analysis_summary["beats"],
                            lead=analysed.analysis_summary["lead"],
                        ),
                        sources=[derived],
                        target=source.ref,
                    )
                )
        comments = list(session.scalars(select(EcgComment.level).where(EcgComment.exam_id == row.id)))
        if comments:
            statements.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [row.id, "comments", str(len(comments))], ctx.data_version),
                    kind="fakt",
                    text=t(
                        _comments_key(comments), ctx.lang, count=len(comments), questions=comments.count("question")
                    ),
                    sources=[source],
                    target=source.ref,
                )
            )
        return statements

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        facts: list[TheaFact] = []

        def add(
            row: EcgExam,
            label: str,
            value: str,
            unit: str | None = None,
            kind: str = "entry",
            locator: str | None = None,
        ) -> None:
            qid = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=qid, label=label, value=value, unit=unit, at=_at(row), source=_source(row, qid, kind, locator)
                )
            )

        for row in self._rows(ctx, session):
            add(row, t("field.type", ctx.lang), t(f"kind.{row.kind}", ctx.lang))
            for key, unit in METRICS:
                value = getattr(row, key)
                if value is not None:
                    add(row, t(f"field.{key}", ctx.lang), format_number(value, ctx.lang), unit)
            if row.qtc_method:
                add(row, t("field.qtc_method", ctx.lang), row.qtc_method)
            if row.rhythm_text:
                add(row, t("field.rhythm_text", ctx.lang), row.rhythm_text)
            if row.findings:
                add(row, t("field.findings", ctx.lang), row.findings[:4000])
            if ctx.selection is not None and ctx.selection.type == ENTITY:
                self._studio_facts(row, ctx, session, add)
        return facts

    def _studio_facts(self, row: EcgExam, ctx: ResolvedTheaContext, session: Session, add) -> None:
        """Trace metadata, analysis summaries (derived) and the user's own comments - no raw signals."""
        lang = ctx.lang
        analysis_label = t("field.analysis", lang)
        for trace in session.scalars(select(EcgTrace).where(EcgTrace.exam_id == row.id).order_by(EcgTrace.created_at)):
            source_label = t(f"source.{trace.source}", lang)
            add(row, t("field.trace", lang), f"{trace.label} · {source_label} · {', '.join(trace.leads or [])}")
            classification = (trace.source_meta or {}).get("classification")
            if trace.source == "smartwatch" and classification:
                add(row, t("field.device_classification", lang), str(classification)[:300])
            summary = trace.analysis_summary or {}
            if summary.get("beats"):
                add(row, f"{analysis_label}: {trace.label}", str(summary["beats"]), None, "derived", analysis_label)
                if summary.get("hr_mean") is not None:
                    add(
                        row,
                        f"{analysis_label}: {t('field.heart_rate_bpm', lang)}",
                        format_number(summary["hr_mean"], lang),
                        "bpm",
                        "derived",
                        analysis_label,
                    )
        comments = session.scalars(
            select(EcgComment)
            .where(EcgComment.exam_id == row.id, EcgComment.kind == "user")
            .order_by(EcgComment.created_at.desc())
            .limit(10)
        )
        for comment in comments:
            if comment.text:
                add(row, t("field.comment", lang), comment.text[:500])


class EcgSummary:
    module = MODULE

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"):
        if purpose != "doctor_visit":
            return []
        rows = list(session.scalars(_query(person_id).limit(10)))
        if not rows:
            return []
        return [
            SummarySection(
                key="ecg",
                title=t("summary.title", lang),
                title_key="ecg:nav.title",
                order=45,
                items=[
                    SummaryItem(
                        label=row.title,
                        value=format_date(row.performed_on, lang),
                        detail=t(f"kind.{row.kind}", lang),
                        source_ref=_ref(row),
                    )
                    for row in rows
                ],
            )
        ]


class EcgSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        stmt = select(EcgExam).where(
            or_(
                EcgExam.title.icontains(query, autoescape=True),
                EcgExam.findings.icontains(query, autoescape=True),
                EcgExam.rhythm_text.icontains(query, autoescape=True),
            )
        )
        if person_id is not None:
            stmt = stmt.where(EcgExam.person_id == person_id)
        hits = [
            SearchHit(
                module=MODULE,
                type=ENTITY,
                id=row.id,
                person_id=row.person_id,
                title=row.title,
                snippet=t(f"kind.{row.kind}", "de"),
                at=_at(row),
                url=f"/ecg/{row.id}",
                score=0.6,
            )
            for row in session.scalars(stmt.limit(20))
        ]
        comments = select(EcgComment, EcgExam).join(EcgExam, EcgExam.id == EcgComment.exam_id)
        comments = comments.where(EcgComment.text.icontains(query, autoescape=True))
        if person_id is not None:
            comments = comments.where(EcgComment.person_id == person_id)
        seen = {hit.id for hit in hits}
        for comment, exam in session.execute(comments.limit(20)):
            if exam.id in seen:
                continue
            seen.add(exam.id)
            text = " ".join(comment.text.split())
            hits.append(
                SearchHit(
                    module=MODULE,
                    type=ENTITY,
                    id=exam.id,
                    person_id=exam.person_id,
                    title=exam.title,
                    snippet=f"{t('search.comment', 'de')}: {text[:120]}",
                    at=_at(exam),
                    url=f"/ecg/{exam.id}?tab=comments",
                    score=0.5,
                )
            )
        return hits
