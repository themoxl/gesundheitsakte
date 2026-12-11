"""Thea sees period-specific descriptive facts, not ECG waveforms or inferred diagnoses."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.observations.models import Observation
from app.core.thea.contract import ResolvedTheaContext, TheaEntityRef, TheaFact, TheaSource, TheaStatement, statement_id
from app.core.timeline.api import collect_events
from app.core.timeline.contract import TimelineEvent
from app.db import utcnow
from app.i18n import DISPLAY_TZ, format_date, format_number, translator
from app.plugins import registry_of

t = translator(__package__)
MODULE = "trends"
VITALS = {
    "bp_systolic": ("bp", "mmHg"),
    "bp_diastolic": ("bp", "mmHg"),
    "heart_rate": ("pulse", "/min"),
    "heart_rate_resting": ("resting_pulse", "/min"),
    "body_temperature": ("temperature", "°C"),
}


def period(ctx: ResolvedTheaContext) -> tuple[date, date]:
    requested = ctx.ctx.range
    end = requested.to if requested and requested.to else (ctx.now or utcnow()).astimezone(DISPLAY_TZ).date()
    start = requested.from_ if requested and requested.from_ else end - timedelta(days=89)
    return max(start, end - timedelta(days=365)), end


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, time.min, tzinfo=DISPLAY_TZ), datetime.combine(
        end + timedelta(days=1), time.min, tzinfo=DISPLAY_TZ
    )


def _stats(ctx: ResolvedTheaContext, session: Session, start: date, end: date):
    if ctx.person_id is None or start > end:
        return []
    lo, hi = _bounds(start, end)
    return session.execute(
        select(
            Observation.code,
            func.count(),
            func.avg(Observation.value_canonical),
            func.min(Observation.value_canonical),
            func.max(Observation.value_canonical),
        )
        .where(
            Observation.person_id == ctx.person_id,
            Observation.code.in_(VITALS),
            Observation.verified_at.is_not(None),
            Observation.value_canonical.is_not(None),
            Observation.effective_at >= lo,
            Observation.effective_at < hi,
        )
        .group_by(Observation.code)
        .order_by(Observation.code)
    ).all()


def _events(ctx: ResolvedTheaContext, session: Session, start: date, end: date) -> list[TimelineEvent]:
    if ctx.person_id is None or start > end:
        return []
    lo, hi = _bounds(start, end)
    return collect_events(session, registry_of(session), [ctx.person_id], lo, hi, {"ecg"}, ctx.lang)


def _vital_source(code: str, count: int, start: date, end: date, lang: str, qid: str) -> TheaSource:
    slug, _unit = VITALS[code]
    return TheaSource(
        id=qid,
        kind="derived",
        ref=TheaEntityRef(type="observation_code", id=code, label=t(f"code.{code}", lang), url=f"/vitals/{slug}"),
        locator=t("period", lang, start=format_date(start, lang), end=format_date(end, lang), count=count),
    )


def _event_source(event: TimelineEvent, qid: str) -> TheaSource | None:
    if not event.ref:
        return None
    return TheaSource(
        id=qid, kind="entry", ref=TheaEntityRef(type=event.ref.type, id=event.ref.id, label=event.title, url=event.url)
    )


class TrendsThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        start, end = period(ctx)
        result: list[TheaStatement] = []
        # Show up to two representative period facts plus the latest ECG date.
        for code, count, mean, _min, _max in _stats(ctx, session, start, end):
            if code not in VITALS or mean is None:
                continue
            source = _vital_source(code, count, start, end, ctx.lang, "Q1")
            result.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [code, str(start), str(end)], ctx.data_version),
                    kind="fakt",
                    module=MODULE,
                    text=t(
                        "mean",
                        ctx.lang,
                        name=t(f"code.{code}", ctx.lang),
                        value=format_number(mean, ctx.lang, 1),
                        unit=VITALS[code][1],
                        count=count,
                    ),
                    sources=[source],
                    target=source.ref,
                )
            )
            if len(result) == 2:
                break
        for event in _events(ctx, session, start, end):
            source = _event_source(event, "Q1")
            if source:
                result.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, [event.id], ctx.data_version),
                        kind="fakt",
                        module=MODULE,
                        text=t("ecg_latest", ctx.lang, date=format_date(event.at, ctx.lang)),
                        sources=[source],
                        target=source.ref,
                    )
                )
                break
        return result

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        start, end = period(ctx)
        result: list[TheaFact] = []
        for code, count, mean, low, high in _stats(ctx, session, start, end):
            if code not in VITALS or mean is None:
                continue
            for key, value, unit in (
                ("average", mean, VITALS[code][1]),
                ("minimum", low, VITALS[code][1]),
                ("maximum", high, VITALS[code][1]),
                ("count", count, None),
            ):
                if value is None:
                    continue
                qid = f"Q{len(result) + 1}"
                result.append(
                    TheaFact(
                        id=qid,
                        label=t(f"fact.{key}", ctx.lang, name=t(f"code.{code}", ctx.lang)),
                        value=format_number(value, ctx.lang),
                        unit=unit,
                        source=_vital_source(code, count, start, end, ctx.lang, qid),
                    )
                )
        events = _events(ctx, session, start, end)
        for event in events[:15]:
            qid = f"Q{len(result) + 1}"
            source = _event_source(event, qid)
            if source:
                result.append(
                    TheaFact(
                        id=qid,
                        label=t("ecg_fact", ctx.lang, title=event.title),
                        value=format_date(event.at, ctx.lang),
                        at=event.at,
                        source=source,
                    )
                )
        # A selected exam may contribute its documented heart rate via its own
        # provider contract. Never send report text, comments or derived signal analysis.
        selected = ctx.selection
        event = next((item for item in events if selected and item.ref and item.ref.id == selected.id), None)
        if selected and selected.type == "ecg_exam" and event and selected.person_id == ctx.person_id:
            day = event.at.astimezone(DISPLAY_TZ).date()
            for code, count, mean, _min, _max in _stats(ctx, session, day, day):
                if code not in VITALS or mean is None:
                    continue
                qid = f"Q{len(result) + 1}"
                result.append(
                    TheaFact(
                        id=qid,
                        label=t(
                            "selected_day_mean",
                            ctx.lang,
                            name=t(f"code.{code}", ctx.lang),
                            date=format_date(day, ctx.lang),
                        ),
                        value=format_number(mean, ctx.lang),
                        unit=VITALS[code][1],
                        at=event.at,
                        source=_vital_source(code, count, day, day, ctx.lang, qid),
                    )
                )
            ecg_ctx = replace(ctx, ctx=ctx.ctx.model_copy(update={"module": "ecg"}))
            for provider in registry_of(session).thea_providers_for("ecg"):
                for fact in provider.facts(ecg_ctx, session):
                    if fact.source.kind != "entry" or fact.unit != "bpm" or fact.source.ref.id != selected.id:
                        continue
                    qid = f"Q{len(result) + 1}"
                    result.append(
                        fact.model_copy(
                            update={
                                "id": qid,
                                "label": t("ecg_heart_rate", ctx.lang),
                                "source": fact.source.model_copy(update={"id": qid}),
                            }
                        )
                    )
        return result
