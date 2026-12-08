"""Contract implementations of the vitals module: entity type, timeline, Thea, export, search, summary.

Thea and the summary only state facts with sources ("letzte Messung vor 3 Tagen", "Mittel der letzten
7 Tage aus 12 Messungen") - no thresholds, no classifications, no judgement (thea.md §7 "Vitalwerte").
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, not_, select
from sqlalchemy.orm import Session

from app.core.export.contract import model_rows
from app.core.observations.models import Observation, ObservationCode
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import (
    DateRange,
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.core.timeline.contract import TimelineEvent
from app.db import utcnow
from app.entities import EntityType, ResolvedEntity
from app.i18n import format_date, format_number, normalize_lang, translator
from app.modules.vitals import service
from app.modules.vitals.models import VitalsHaMapping, VitalsImport
from app.modules.vitals.types import (
    BP_PANEL_CODE,
    DIASTOLIC,
    HEART_RATE,
    SYSTOLIC,
    TYPE_ALIASES,
    VITAL_CODES,
    VITAL_TYPES,
    VitalType,
    type_for_code,
)
from app.schemas import EntityRef

MODULE = "vitals"
t = translator(__package__)
UNIT_DISPLAY = {"mm[Hg]": "mmHg", "Cel": "°C", "[degF]": "°F", "kg/m2": "kg/m²", "/min": "/min", "[lb_av]": "lb"}
MEAN_DAYS = 7
SUMMARY_MEAN_DAYS = 30
MAX_THEA_TYPES = 4


def display_unit(unit: str | None) -> str:
    return UNIT_DISPLAY.get(unit or "", unit or "")


def type_name(session: Session, vtype: VitalType, lang: str = "de") -> str:
    code = session.get(ObservationCode, vtype.code)
    names = (code.names if code else None) or {}
    return str(names.get(normalize_lang(lang)) or names.get("de") or t(f"types.{vtype.slug}", lang))


def _decimals(session: Session, code_id: str) -> int | None:
    code = session.get(ObservationCode, code_id)
    return code.decimals if code else None


def format_measurement(session: Session, measurement: service.Measurement, lang: str = "de") -> str:
    """``128/82 mmHg, Puls 64`` / ``72,4 kg`` (canonical units, catalog decimals)."""
    values = measurement.values
    vtype = measurement.vtype
    if vtype.is_panel:
        sys_v, dia_v = values.get("systolic"), values.get("diastolic")
        parts = [
            "/".join(
                format_number(v, lang, _decimals(session, c))
                for v, c in ((sys_v, SYSTOLIC), (dia_v, DIASTOLIC))
                if v is not None
            )
        ]
        text = f"{parts[0]} {display_unit(vtype.unit)}"
        if values.get("pulse") is not None:
            text += t("format.pulse", lang, value=format_number(values["pulse"] or 0, lang, 0))
        return text
    value = values.get("value")
    if value is None:
        return ""
    return f"{format_number(value, lang, _decimals(session, vtype.code))} {display_unit(vtype.unit)}".strip()


def format_ago(delta: timedelta, lang: str = "de") -> str:
    seconds = max(0, int(delta.total_seconds()))
    days, hours, minutes = seconds // 86400, (seconds % 86400) // 3600, (seconds % 3600) // 60
    if days >= 1:
        return t("ago.days_one" if days == 1 else "ago.days", lang, n=days)
    if hours >= 1:
        return t("ago.hours_one" if hours == 1 else "ago.hours", lang, n=hours)
    if minutes >= 1:
        return t("ago.minutes_one" if minutes == 1 else "ago.minutes", lang, n=minutes)
    return t("ago.now", lang)


# --- entity type -----------------------------------------------------------------------------------
def _resolve_measurement(session: Session, entity_id: str) -> ResolvedEntity | None:
    measurement = service.get_measurement(session, entity_id)
    if measurement is None:
        return None
    label = f"{type_name(session, measurement.vtype)} {format_date(measurement.at)}"
    return ResolvedEntity(
        type="vital_measurement",
        id=entity_id,
        person_id=measurement.person_id,
        label=label,
        url=f"/vitals/{measurement.vtype.slug}?m={measurement.id}",
    )


measurement_entity = EntityType(name="vital_measurement", resolve=_resolve_measurement)
import_entity = EntityType(
    name="vitals_import", model=VitalsImport, label=lambda r: r.filename or r.kind, url="/vitals/import"
)


# --- timeline --------------------------------------------------------------------------------------
def _countable() -> Any:
    """Rows that count as one measurement (BP once via systolic, pulse inside a BP panel not again)."""
    return and_(
        Observation.code.in_(VITAL_CODES - {BP_PANEL_CODE, DIASTOLIC}),
        not_(and_(Observation.code == HEART_RATE, Observation.group_id.is_not(None))),
    )


class VitalsTimeline:
    """One entry per person and ISO week with measurements (routine vitals would flood the timeline)."""

    module = MODULE

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"
    ) -> list[TimelineEvent]:
        week = func.strftime("%Y-%W", Observation.effective_at)
        query = select(
            week, Observation.code, func.count(), func.min(Observation.effective_at), func.max(Observation.effective_at)
        ).where(Observation.person_id == person_id, _countable(), Observation.verified_at.is_not(None))
        if start is not None:
            query = query.where(Observation.effective_at >= start)
        if end is not None:
            query = query.where(Observation.effective_at < end)
        weeks: dict[str, dict[str, Any]] = {}
        for key, code, count, first, last in session.execute(query.group_by(week, Observation.code)):
            entry = weeks.setdefault(key, {"counts": defaultdict(int), "first": first, "last": last})
            vtype = type_for_code(code)
            if vtype is not None:
                entry["counts"][vtype.slug] += count
            entry["first"] = min(entry["first"], first)
            entry["last"] = max(entry["last"], last)
        events = []
        for key, entry in sorted(weeks.items()):
            counts: dict[str, int] = entry["counts"]
            total = sum(counts.values())
            parts = [
                f"{type_name(session, VITAL_TYPES[slug])} {n}"
                for slug, n in sorted(counts.items(), key=lambda kv: VITAL_TYPES[kv[0]].order)
            ]
            first, last = service.as_utc(entry["first"]), service.as_utc(entry["last"])
            events.append(
                TimelineEvent(
                    id=f"{MODULE}:vitals_week:{key}",
                    person_id=person_id,
                    module=MODULE,
                    kind="vitals_week",
                    at=first,
                    end=last if last > first else None,
                    precision="date",
                    title=t("timeline.title_one" if total == 1 else "timeline.title", lang, n=total),
                    summary=" · ".join(parts),
                    icon="heart",
                    url="/vitals",
                )
            )
        return events


# --- Thea ------------------------------------------------------------------------------------------
def _thea_types(session: Session, ctx: ResolvedTheaContext) -> list[VitalType]:
    wanted: list[VitalType] = []
    refs = list(ctx.entities) + ([ctx.selection] if ctx.selection else [])
    for ref in refs:
        vtype = None
        if ref.type == "observation_code":
            vtype = type_for_code(ref.id)
        elif ref.type == "vital_measurement":
            measurement = service.get_measurement(session, ref.id)
            vtype = measurement.vtype if measurement else None
        if vtype is not None and vtype not in wanted:
            wanted.append(vtype)
    if wanted:
        return wanted[:MAX_THEA_TYPES]
    person_id = ctx.person_id or ""
    present = [
        v
        for v in sorted(VITAL_TYPES.values(), key=lambda x: x.order)
        if service.count_measurements(session, person_id, v)
    ]
    return present[:MAX_THEA_TYPES]


def _source(qid: str, measurement: service.Measurement, label: str) -> TheaSource:
    return TheaSource(
        id=qid,
        kind="observation",
        ref=TheaEntityRef(type="vital_measurement", id=measurement.id, label=label),
    )


def _period(ctx: ResolvedTheaContext) -> DateRange | None:
    range_ = ctx.ctx.range
    return range_ if range_ and (range_.from_ is not None or range_.to is not None) else None


def _period_locator(range_: DateRange, count: int, lang: str) -> str:
    start = format_date(range_.from_, lang) if range_.from_ else t("fact.from_start", lang)
    end = format_date(range_.to, lang) if range_.to else t("fact.open_end", lang)
    return t("thea.period_locator", lang, start=start, end=end, n=count)


class VitalsThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang, now = ctx.lang, ctx.now or utcnow()
        period = _period(ctx)
        out: list[TheaStatement] = []
        counter = 0
        for vtype in _thea_types(session, ctx):
            latest = service.latest_measurement(
                session,
                ctx.person.id,
                vtype,
                date_from=period.from_ if period else None,
                date_to=period.to if period else None,
            )
            if latest is None:
                continue
            name = type_name(session, vtype, lang)
            counter += 1
            qid = f"Q{counter}"
            source = _source(qid, latest, f"{name} {format_date(latest.at, lang)}")
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, [latest.id, "latest"], ctx.data_version),
                    kind="fakt",
                    text=t(
                        "thea.latest_period" if period else "thea.latest",
                        lang,
                        name=name,
                        value=format_measurement(session, latest, lang),
                        date=format_date(latest.at, lang),
                        ago=format_ago(now - service.as_utc(latest.at), lang),
                        q=qid,
                    )[:200],
                    sources=[source],
                    target=source.ref,
                    module=MODULE,
                )
            )
            if not period and vtype.slug not in ("bp", "pulse", "resting_pulse", "weight", "spo2"):
                continue
            stats = (
                service.period_stats(session, ctx.person.id, vtype, period.from_, period.to)
                if period
                else service.window_stats(session, ctx.person.id, vtype, now - timedelta(days=MEAN_DAYS))
            )
            if stats.count < 2:
                continue
            counter += 1
            qid = f"Q{counter}"
            mean_text = self._mean_text(session, vtype, stats.means, lang)
            derived = TheaSource(
                id=qid,
                kind="derived",
                ref=TheaEntityRef(type="observation_code", id=vtype.primary.code, label=name),
                locator=_period_locator(period, stats.count, lang)
                if period
                else t("thea.mean_locator", lang, days=MEAN_DAYS, n=stats.count),
            )
            out.append(
                TheaStatement(
                    id=statement_id("verlauf", MODULE, [vtype.slug, *stats.observation_ids[-50:]], ctx.data_version),
                    kind="verlauf",
                    text=t(
                        "thea.mean_period" if period else "thea.mean",
                        lang,
                        days=MEAN_DAYS,
                        value=mean_text,
                        n=stats.count,
                        q=qid,
                    )[:200],
                    sources=[derived],
                    module=MODULE,
                )
            )
        return out

    @staticmethod
    def _mean_text(session: Session, vtype: VitalType, means: dict[str, float], lang: str) -> str:
        if vtype.is_panel:
            sys_v, dia_v = means.get("systolic"), means.get("diastolic")
            if sys_v is None or dia_v is None:
                return ""
            return f"{format_number(sys_v, lang, 0)}/{format_number(dia_v, lang, 0)} {display_unit(vtype.unit)}"
        value = means.get("value")
        decimals = _decimals(session, vtype.code)
        return f"{format_number(value or 0, lang, decimals)} {display_unit(vtype.unit)}".strip()

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        lang, now = ctx.lang, ctx.now or utcnow()
        period = _period(ctx)
        facts: list[TheaFact] = []
        # A clicked historical measurement has its own value and context, distinct
        # from the latest measurement of the type.
        selected = ctx.selection
        if selected is not None and selected.type == "vital_measurement":
            measurement = service.get_measurement(session, selected.id)
            if measurement is not None and measurement.person_id == ctx.person.id:
                name = type_name(session, measurement.vtype, lang)
                if measurement.verified:
                    qid = f"Q{len(facts) + 1}"
                    facts.append(
                        TheaFact(
                            id=qid,
                            label=t("fact.selected", lang, name=name),
                            value=format_measurement(session, measurement, lang),
                            at=measurement.at,
                            source=_source(qid, measurement, name),
                        )
                    )
                notes = list(dict.fromkeys(o.note for o in measurement.observations.values() if o.note))
                for note in notes[:3]:
                    if not note:
                        continue
                    qid = f"Q{len(facts) + 1}"
                    facts.append(
                        TheaFact(
                            id=qid,
                            label=t("fact.selected_note", lang, name=name),
                            value=note[:1000],
                            at=measurement.at,
                            source=_source(qid, measurement, name),
                        )
                    )
        for vtype in _thea_types(session, ctx):
            latest = service.latest_measurement(
                session,
                ctx.person.id,
                vtype,
                date_from=period.from_ if period else None,
                date_to=period.to if period else None,
            )
            if latest is None:
                continue
            name = type_name(session, vtype, lang)
            qid = f"Q{len(facts) + 1}"
            facts.append(
                TheaFact(
                    id=qid,
                    label=t("fact.latest_period" if period else "fact.latest", lang, name=name),
                    value=format_measurement(session, latest, lang),
                    at=latest.at,
                    source=_source(qid, latest, f"{name} {format_date(latest.at, lang)}"),
                )
            )
            stats = (
                service.period_stats(session, ctx.person.id, vtype, period.from_, period.to)
                if period
                else service.window_stats(session, ctx.person.id, vtype, now - timedelta(days=MEAN_DAYS))
            )
            if stats.count >= 2:
                qid = f"Q{len(facts) + 1}"
                facts.append(
                    TheaFact(
                        id=qid,
                        label=t("fact.mean_period" if period else "fact.mean", lang, name=name, days=MEAN_DAYS),
                        value=self._mean_text(session, vtype, stats.means, lang),
                        at=stats.last_at,
                        source=TheaSource(
                            id=qid,
                            kind="derived",
                            ref=TheaEntityRef(type="observation_code", id=vtype.primary.code, label=name),
                            locator=_period_locator(period, stats.count, lang)
                            if period
                            else t("thea.mean_locator", lang, days=MEAN_DAYS, n=stats.count),
                        ),
                    )
                )
        return facts


# --- export ----------------------------------------------------------------------------------------
class VitalsExport:
    """Flattened measurements (one row per BP panel) + import records + HA mapping (admin export only)."""

    module = MODULE

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict[str, Any]]]:
        query = select(Observation).where(Observation.code.in_(VITAL_CODES))
        if person_id is not None:
            query = query.where(Observation.person_id == person_id)
        rows: list[dict[str, Any]] = []
        groups: dict[str, dict[str, Any]] = {}
        for obs in session.scalars(query.order_by(Observation.effective_at)):
            vtype = type_for_code(obs.code)
            if vtype is None:
                continue
            if obs.group_id and obs.code in (SYSTOLIC, DIASTOLIC, HEART_RATE):
                row = groups.get(obs.group_id)
                if row is None:
                    row = groups[obs.group_id] = self._row(obs, VITAL_TYPES["bp"], obs.group_id)
                row[{SYSTOLIC: "systolic", DIASTOLIC: "diastolic", HEART_RATE: "pulse"}[obs.code]] = obs.value_canonical
                if obs.note:
                    row["note"] = obs.note
                continue
            row = self._row(obs, vtype, obs.id)
            if vtype.is_panel:
                row["systolic" if obs.code == SYSTOLIC else "diastolic"] = obs.value_canonical
            else:
                row["value"] = obs.value_canonical
            rows.append(row)
        rows.extend(groups.values())
        rows.sort(key=lambda r: (r["person_id"], r["at"]))
        out = {"vitals_measurement": rows, "vitals_import": model_rows(session, VitalsImport, person_id)}
        if person_id is None:
            out["vitals_ha_mapping"] = model_rows(session, VitalsHaMapping, None)
        return out

    @staticmethod
    def _row(obs: Observation, vtype: VitalType, measurement_id: str) -> dict[str, Any]:
        return {
            "id": measurement_id,
            "person_id": obs.person_id,
            "type": vtype.slug,
            "at": service.as_utc(obs.effective_at).isoformat(),
            "systolic": None,
            "diastolic": None,
            "pulse": None,
            "value": None,
            "unit": vtype.unit,
            "source": obs.source,
            "device": obs.device,
            "note": obs.note,
        }


vitals_export = VitalsExport()


# --- search ----------------------------------------------------------------------------------------
class VitalsSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        needle = query.casefold().strip()
        hits: list[SearchHit] = []
        codes = {c.id: c for c in session.scalars(select(ObservationCode).where(ObservationCode.id.in_(VITAL_CODES)))}
        for vtype in sorted(VITAL_TYPES.values(), key=lambda v: v.order):
            code = codes.get(vtype.code)
            names = [str(n) for n in ((code.names if code else {}) or {}).values()]
            words = names + [vtype.slug] + [alias for alias, slug in TYPE_ALIASES.items() if slug == vtype.slug]
            if any(needle in w.casefold() for w in words):
                hits.append(
                    SearchHit(
                        module=MODULE,
                        type="observation_code",
                        id=vtype.code,
                        person_id=person_id,
                        title=names[0] if names else vtype.slug,
                        url=f"/vitals/{vtype.slug}",
                        score=0.4,
                    )
                )
        notes = select(Observation).where(
            Observation.code.in_(VITAL_CODES), Observation.note.is_not(None), Observation.note.ilike(f"%{query}%")
        )
        if person_id is not None:
            notes = notes.where(Observation.person_id == person_id)
        for obs in session.scalars(notes.order_by(Observation.effective_at.desc()).limit(20)):
            vtype = type_for_code(obs.code)
            if vtype is None:
                continue
            measurement_id = obs.group_id if vtype.is_panel and obs.group_id else obs.id
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="vital_measurement",
                    id=measurement_id,
                    person_id=obs.person_id,
                    title=f"{type_name(session, vtype)} {format_date(obs.effective_at)}",
                    snippet=(obs.note or "")[:120],
                    at=obs.effective_at,
                    url=f"/vitals/{vtype.slug}?m={measurement_id}",
                    score=0.5,
                )
            )
        return hits


# --- summary (doctor visit) ------------------------------------------------------------------------
class VitalsSummary:
    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        now = utcnow()
        items: list[SummaryItem] = []
        for vtype in sorted(VITAL_TYPES.values(), key=lambda v: v.order):
            latest = service.latest_measurement(session, person_id, vtype)
            if latest is None or service.as_utc(latest.at) < now - timedelta(days=365):
                continue
            stats = service.window_stats(session, person_id, vtype, now - timedelta(days=SUMMARY_MEAN_DAYS))
            detail = t(
                "summary.latest_detail", lang, date=format_date(latest.at), n=stats.count, days=SUMMARY_MEAN_DAYS
            )
            if stats.count >= 2 and vtype.slug in ("bp", "pulse", "weight"):
                mean = VitalsThea._mean_text(session, vtype, stats.means, lang)
                detail += t("summary.mean_detail", lang, days=SUMMARY_MEAN_DAYS, value=mean)
            items.append(
                SummaryItem(
                    label=type_name(session, vtype),
                    label_key=f"vitals:types.{vtype.slug}",
                    value=format_measurement(session, latest),
                    detail=detail,
                    source_ref=EntityRef(type="vital_measurement", id=latest.id, label=type_name(session, vtype)),
                )
            )
        return [
            SummarySection(
                key="vitals",
                title_key="vitals:summary.title",
                title=t("summary.title", lang),
                module=MODULE,
                order=50,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]
