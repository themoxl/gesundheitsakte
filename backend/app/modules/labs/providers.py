"""Contract implementations of the labs module (all read-only, fast, no network, no AI)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from urllib.parse import quote

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import model_rows
from app.core.observations.models import CodeAlias, Observation, ObservationCode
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
from app.db import utcnow
from app.entities import EntityType, ResolvedEntity
from app.i18n import format_date, format_number, translator
from app.modules.labs.derived import DerivedMarker
from app.modules.labs.models import LabReport
from app.modules.labs.normalize import format_range
from app.modules.labs.report_data import parameter_key, report_dataset
from app.modules.labs.service import (
    LAB,
    _Grid,
    compute_marker,
    effective_at_for,
    lab_codes,
    lab_observations,
    local_day,
    markers_for,
    observation_status,
    out_flag,
)
from app.modules.labs.units import CodeInfo, convert_for, unit_decimals
from app.schemas import EntityRef
from app.text import normalize_key

MODULE = "labs"
t = translator("app.modules.labs")

UNIT_LABELS = {
    "10*3/uL": "Tsd/µl",
    "10*6/uL": "Mio/µl",
    "10*9/L": "G/l",
    "10*12/L": "T/l",
    "u[IU]/mL": "µU/ml",
    "m[IU]/L": "mU/l",
    "m[IU]/mL": "mU/ml",
    "[IU]/mL": "U/ml",
    "[IU]/L": "U/l",
    "k[IU]/L": "kU/l",
    "ug/dL": "µg/dl",
    "ug/L": "µg/l",
    "umol/L": "µmol/l",
    "mL/min/{1.73_m2}": "ml/min/1,73 m²",
    "[pH]": "",
    "1": "",
}

# key values for the doctor's visit summary (latest verified value each)
SUMMARY_CODES = (
    "hb",
    "wbc",
    "plt",
    "creatinine",
    "egfr",
    "alt",
    "ast",
    "ggt",
    "cholesterol_total",
    "ldl",
    "hdl",
    "triglycerides",
    "glucose_fasting",
    "glucose",
    "hba1c",
    "hba1c_ifcc",
    "tsh",
    "ferritin",
    "crp",
    "vitamin_d25",
    "vitamin_b12",
)


def unit_label(unit: str | None) -> str:
    if not unit:
        return ""
    return UNIT_LABELS.get(unit, unit)


def format_num(number: float, lang: str, decimals: int | None) -> str:
    """Number with at least ``decimals`` places (``13,0``), more if the value has them (``0,05``)."""
    if decimals is None:
        return format_number(number, lang)
    digits = len(f"{round(number, 4):.4f}".rstrip("0").split(".")[1]) if "." in f"{number}" else 0
    return format_number(number, lang, max(decimals, min(digits, 4)))


def format_value(
    obs: Observation,
    lang: str,
    unit: str | None = None,
    value: float | None = None,
    info: CodeInfo | None = None,
) -> str:
    unit = unit if unit is not None else obs.unit
    number = value if value is not None else obs.value_num
    if number is None:
        return obs.value_text or obs.raw_value or ""
    text = f"{obs.comparator or ''}{format_num(number, lang, unit_decimals(info, obs.unit))}"
    label = unit_label(unit)
    return f"{text} {label}" if label else text


_COMPARATOR_WORDS = re.compile(r"(?i)\b(bis|kleiner|größer|unter|über|ab|max|min)\b")


def reference_text(obs: Observation, lang: str) -> str | None:
    """The reference as printed by the lab (``4,0–5,6 %``, ``< 200 mg/dl``); numbers are never re-formatted."""
    label = unit_label(obs.unit)
    if obs.ref_text and (obs.ref_low is not None or obs.ref_high is not None):
        text = obs.ref_text
        if obs.ref_low is not None and obs.ref_high is not None:
            text = re.sub(r"\s*(?:–|—|-|bis)\s*(?=[+-]?\d)", "–", text, count=1) if text[:1] != "-" else text
        has_unit = bool(re.search(r"[a-zA-Zµ%/]", _COMPARATOR_WORDS.sub("", text)))
        return text if has_unit or not label else f"{text} {label}"
    if obs.ref_low is not None or obs.ref_high is not None:
        text = format_range(obs.ref_low, obs.ref_high, lambda v: format_number(v, lang))
        return f"{text} {label}".strip() if text else None
    return obs.ref_text


def source_label(obs: Observation, lang: str) -> str:
    return t("thea.source_label", lang, date=format_date(local_day(obs.effective_at), lang))


def observation_source(obs: Observation, index: int, lang: str) -> TheaSource:
    return TheaSource(
        id=f"Q{index}",
        kind="observation",
        ref=TheaEntityRef(type="observation", id=obs.id, label=source_label(obs, lang)),
        locator=f"S. {obs.page_no}" if obs.page_no else None,
    )


def _fit(text: str) -> str:
    return text if len(text) <= 200 else text[:199] + "…"


def _report_label(report: LabReport) -> str:
    if report.collected_at is not None:
        return t("entity.report", "de", date=format_date(report.collected_at, "de"))
    return t("entity.report_nodate", "de")


lab_report_entity = EntityType(name="lab_report", model=LabReport, label=_report_label, url="/labs?report={id}")


def _resolve_marker(session: Session, marker_id: str) -> ResolvedEntity | None:
    marker = next((m for m in markers_for(session) if m.id == marker_id), None)
    if marker is None:
        return None
    return ResolvedEntity(
        type="lab_marker", id=marker.id, person_id=None, label=marker.name("de"), url=f"/labs/derived/{marker.id}"
    )


lab_marker_entity = EntityType(name="lab_marker", person_attr=None, resolve=_resolve_marker)


# --- timeline ------------------------------------------------------------------------------------
class LabTimeline:
    """One entry per lab report and collection date (only verified values count)."""

    module = MODULE

    def events(
        self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"
    ) -> list[TimelineEvent]:
        groups: dict[tuple[str | None, date], list[Observation]] = defaultdict(list)
        for obs in lab_observations(session, person_id):
            groups[(obs.group_id, local_day(obs.effective_at))].append(obs)
        reports = {r.id: r for r in session.scalars(select(LabReport).where(LabReport.person_id == person_id))}
        events: list[TimelineEvent] = []
        for (report_id, day), values in groups.items():
            at = effective_at_for(day)
            if (start and at < start) or (end and at >= end):
                continue
            report = reports.get(report_id) if report_id else None
            labs = sorted({v.lab_name for v in values if v.lab_name})
            title = t("timeline.title_lab", lang, lab=labs[0]) if labs else t("timeline.title", lang)
            count_key = "timeline.summary.one" if len(values) == 1 else "timeline.summary.other"
            if report is not None:
                event_id = f"{MODULE}:lab_report:{report.id}:{day.isoformat()}"
                ref = EntityRef(type="lab_report", id=report.id, label=title)
                url = f"/labs?report={report.id}&date={day.isoformat()}"
            else:
                event_id = f"{MODULE}:day:{day.isoformat()}"
                ref = None
                url = f"/labs?date={day.isoformat()}"
            events.append(
                TimelineEvent(
                    id=event_id,
                    person_id=person_id,
                    module=MODULE,
                    kind="lab_report",
                    at=at,
                    precision="date",
                    title=title,
                    summary=t(count_key, lang, count=len(values)),
                    icon="flask",
                    color="chart-1",
                    ref=ref,
                    url=url,
                    tags=["labor"],
                )
            )
        return events


# --- Thea ----------------------------------------------------------------------------------------
def _value_statement(obs: Observation, info: CodeInfo | None, ctx: ResolvedTheaContext, kind_id: str) -> TheaStatement:
    lang = ctx.lang
    name = info.name(lang) if info else (obs.raw_name or "")
    position = observation_status(obs)
    reference = reference_text(obs, lang)
    params = {
        "name": name,
        "value": format_value(obs, lang, info=info),
        "date": format_date(local_day(obs.effective_at), lang),
        "range": reference or "",
    }
    key = {
        "no_reference": "thea.value_noref",
        "unknown": "thea.value_unknown",
        "above": "thea.value_above",
        "below": "thea.value_below",
        "different": "thea.value_qual_out",
        "within": "thea.value_in",
    }[position]
    source = observation_source(obs, 1, lang)
    return TheaStatement(
        id=statement_id("fakt", MODULE, [kind_id, obs.id], ctx.data_version),
        kind="fakt",
        tone="beachten" if position in ("above", "below", "different") else "neutral",
        text=_fit(t(key, lang, **params)),
        sources=[source],
        target=source.ref,
    )


def _trend_statement(values: list[Observation], info: CodeInfo, ctx: ResolvedTheaContext) -> TheaStatement | None:
    numeric = [o for o in values if o.value_num is not None and not o.comparator]
    if len(numeric) < 3:
        return None
    last3 = numeric[-3:]
    unit = last3[-1].unit
    converted = [convert_for(info, o.value_num, o.unit, unit) for o in last3]  # type: ignore[arg-type]
    if any(v is None for v in converted):
        return None
    nums = [float(v) for v in converted if v is not None]
    if nums[0] < nums[1] < nums[2]:
        key = "thea.trend_up"
    elif nums[0] > nums[1] > nums[2]:
        key = "thea.trend_down"
    elif nums[0] == nums[1] == nums[2]:
        key = "thea.trend_flat"
    else:
        key = "thea.trend_mixed"
    lang = ctx.lang
    label = unit_label(unit)
    decimals = unit_decimals(info, unit)
    joined = " → ".join(format_num(v, lang, decimals) for v in nums) + (f" {label}" if label else "")
    sources = [observation_source(o, i, lang) for i, o in enumerate(last3, start=1)]
    return TheaStatement(
        id=statement_id("verlauf", MODULE, [o.id for o in last3], ctx.data_version),
        kind="verlauf",
        text=_fit(f"{info.name(lang)}: " + t(key, lang, n=3, values=joined)),
        sources=sources,
    )


def _months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + later.month - earlier.month - (1 if later.day < earlier.day else 0)


def _code_statements(session: Session, ctx: ResolvedTheaContext, info: CodeInfo) -> list[TheaStatement]:
    assert ctx.person is not None
    values = lab_observations(session, ctx.person.id, codes=[info.id])
    if not values:
        return []
    lang = ctx.lang
    latest = values[-1]
    out = [_value_statement(latest, info, ctx, "last")]
    trend = _trend_statement(values, info, ctx)
    if trend is not None:
        out.append(trend)
    today = local_day(ctx.now or utcnow())
    months = _months_between(local_day(latest.effective_at), today)
    if months >= 12:
        out.append(
            TheaStatement(
                id=statement_id("fakt", MODULE, ["age", latest.id, str(months)], ctx.data_version),
                kind="fakt",
                text=t("thea.last_age", lang, months=months),
                sources=[observation_source(latest, 1, lang)],
            )
        )
    distinct: list[Observation] = []
    seen: set[tuple[float | None, float | None]] = set()
    for obs in reversed(values):
        key = (obs.ref_low, obs.ref_high)
        if key == (None, None) or key in seen:
            continue
        seen.add(key)
        distinct.append(obs)
        if len(distinct) == 2:
            break
    if len(distinct) == 2:
        out.append(
            TheaStatement(
                id=statement_id("hinweis", MODULE, ["refs", *(o.id for o in distinct)], ctx.data_version),
                kind="hinweis",
                text=t("thea.ref_differs", lang),
                sources=[observation_source(o, i, lang) for i, o in enumerate(distinct, start=1)],
            )
        )
    return out


def _marker_statement(
    session: Session, ctx: ResolvedTheaContext, marker: DerivedMarker, codes: dict[str, CodeInfo]
) -> TheaStatement | None:
    assert ctx.person is not None
    grid = _Grid.build(lab_observations(session, ctx.person.id, codes=marker.all_codes()))
    for day in sorted(grid.days, reverse=True):
        computed = compute_marker(marker, grid.day_values(day), codes)
        if computed is None:
            continue
        value, inputs = computed
        lang = ctx.lang
        unit = "" if marker.unit == "1" else f" {unit_label(marker.unit)}"
        source = TheaSource(
            id="Q1",
            kind="derived",
            ref=TheaEntityRef(type="lab_marker", id=marker.id, label=marker.name(lang)),
            locator=t("thea.formula_locator", lang, formula=marker.formula),
            excerpt=marker.reference,
        )
        return TheaStatement(
            id=statement_id(
                "fakt", MODULE, ["derived", marker.id, *(i.observation_id for i in inputs)], ctx.data_version
            ),
            kind="fakt",
            text=_fit(
                t(
                    "thea.derived",
                    lang,
                    name=marker.name(lang),
                    date=format_date(day, lang),
                    value=format_number(value, lang, marker.decimals) + unit,
                    formula=marker.formula,
                )
            ),
            sources=[source],
            target=source.ref,
        )
    return None


def _day_statement(session: Session, ctx: ResolvedTheaContext) -> TheaStatement | None:
    assert ctx.person is not None
    values = [o for o in lab_observations(session, ctx.person.id) if o.code]
    if not values:
        return None
    day = local_day(values[-1].effective_at)
    with_ref = [
        o
        for o in values
        if local_day(o.effective_at) == day and (o.ref_low is not None or o.ref_high is not None or o.ref_text)
    ]
    if not with_ref:
        return None
    lang = ctx.lang
    out = []
    for obs in with_ref:
        position = observation_status(obs)
        if position == "unknown":
            return None  # An exact count for the day would imply that all of these are comparable.
        if position != "within":
            out.append(obs)
    if not out:
        return TheaStatement(
            id=statement_id("fakt", MODULE, ["day_in", day.isoformat()], ctx.data_version),
            kind="fakt",
            text=t("thea.day_in", lang, date=format_date(day, lang), total=len(with_ref)),
            sources=[observation_source(with_ref[0], 1, lang)],
        )
    cited = out[:6]
    sources = [observation_source(o, i, lang) for i, o in enumerate(cited, start=1)]
    key = "thea.day_out.one" if len(out) == 1 else "thea.day_out.other"
    refs = "".join(f"[{s.id}]" for s in sources)
    return TheaStatement(
        id=statement_id("fakt", MODULE, ["day_out", *(o.id for o in out)], ctx.data_version),
        kind="fakt",
        tone="beachten",
        text=_fit(t(key, lang, date=format_date(day, lang), count=len(out), total=len(with_ref), refs=refs)),
        sources=sources,
    )


def _unverified_statement(session: Session, ctx: ResolvedTheaContext) -> TheaStatement | None:
    assert ctx.person is not None
    pending = lab_observations(session, ctx.person.id, verified=False)
    if not pending:
        return None
    lang = ctx.lang
    key = "thea.unverified.one" if len(pending) == 1 else "thea.unverified.other"
    return TheaStatement(
        id=statement_id("pruefhinweis", MODULE, ["unverified", str(len(pending))], ctx.data_version),
        kind="pruefhinweis",
        text=t(key, lang, count=len(pending)),
        sources=[observation_source(pending[0], 1, lang)],
    )


def _report_facts(ctx: ResolvedTheaContext, session: Session, codes: dict[str, CodeInfo]) -> list[TheaFact]:
    """Full verified scope, or a transparent representative selection when the report budget is exceeded."""
    assert ctx.person is not None
    requested_codes = [ref.id for ref in ctx.ctx.entities if ref.type == "observation_code"]
    selected_codes = [code for code in ctx.entity_ids("observation_code") if code in codes]
    period = ctx.ctx.range
    dataset = report_dataset(
        session,
        ctx.person.id,
        codes=selected_codes if requested_codes else None,
        date_from=period.from_ if period else None,
        date_to=period.to if period else None,
    )
    scope = dataset.scope
    lang = ctx.lang
    de = lang == "de"
    title = "Datenauswahl des Laborberichts" if de else "Laboratory report data selection"
    span = f"{scope.from_.isoformat()} – {scope.to.isoformat()}" if scope.from_ and scope.to else "–"
    coverage = (
        f"Bestätigte Messwerte in der gewählten Auswahl: {scope.total}; einbezogen: {scope.included}; "
        f"ausgelassen (Datenbeschränkung): {scope.omitted}; Parameter: {scope.parameters} gesamt, "
        f"{scope.included_parameters} einbezogen; Abnahmetage: {scope.dates} gesamt, "
        f"{scope.included_dates} einbezogen; Zeitraum der verfügbaren Werte: {span}."
        if de
        else f"Verified measurements in the selected scope: {scope.total}; included: {scope.included}; "
        f"omitted (data budget): {scope.omitted}; parameters: {scope.parameters} total, "
        f"{scope.included_parameters} included; collection dates: {scope.dates} total, "
        f"{scope.included_dates} included; time span of available values: {span}."
    )
    facts = [
        TheaFact(
            id="Q1",
            label=title,
            value=coverage,
            source=TheaSource(
                id="Q1",
                kind="entry",
                ref=TheaEntityRef(type="person", id=ctx.person.id, label=title, url="/labs/compare"),
            ),
        )
    ]
    status_text = {
        "within": "im Referenzbereich des Labors" if de else "within this lab's reference range",
        "above": "über dem Referenzbereich des Labors" if de else "above this lab's reference range",
        "below": "unter dem Referenzbereich des Labors" if de else "below this lab's reference range",
        "different": "abweichend vom Referenzwert des Labors" if de else "different from this lab's reference value",
        "unknown": "Referenzvergleich nicht eindeutig" if de else "reference comparison indeterminate",
        "no_reference": "ohne Referenzbereich" if de else "no reference range",
    }
    # Present the recorded points of each parameter together in time order.
    # No interpolation, cross-unit conversions or diagnostic inference.
    for index, obs in enumerate(sorted(dataset.observations, key=parameter_key), start=2):
        info = codes.get(obs.code or "")
        name = info.name(lang) if info else (obs.raw_name or ("Nicht zugeordnet" if de else "Unmapped"))
        panel = info.panel if info and info.panel else ("sonstige" if info else "unmapped")
        reference = reference_text(obs, lang)
        label = f"{name} ({'Gruppe' if de else 'group'} {panel}"
        if reference:
            label += f"; {'Referenz' if de else 'reference'} {reference}"
        label += f"; {status_text[observation_status(obs)]}"
        if obs.lab_flag:
            label += f"; {'Laborkennzeichen' if de else 'lab flag'} {obs.lab_flag}"
        label += ")"
        source = observation_source(obs, index, lang)
        source.ref.label = f"{name} · {source_label(obs, lang)}"
        if obs.lab_name:
            source.ref.label += f" · {obs.lab_name}"
        if info and obs.code:
            source.ref.url = f"/labs/{quote(obs.code, safe='')}?observation={quote(obs.id, safe='')}"
        elif obs.document_id:
            source.ref.url = f"/documents/{quote(obs.document_id, safe='')}?page={obs.page_no or 1}"
        elif obs.group_id:
            source.ref.url = f"/labs?report={quote(obs.group_id, safe='')}"
        else:
            source.ref.url = f"/labs?date={local_day(obs.effective_at).isoformat()}"
        facts.append(
            TheaFact(
                id=source.id,
                label=label,
                value=format_value(obs, lang, unit="", info=info),
                unit=unit_label(obs.unit) or None,
                at=obs.effective_at,
                source=source,
            )
        )
    return facts


class LabThea:
    """Rule statements: last value with the source's reference range, trend direction, age of the last
    measurement, differing reference ranges, derived markers with formula, unverified count. No
    interpretation and no own thresholds (thea.md §7)."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        codes = lab_codes(session)
        out: list[TheaStatement] = []
        selection = ctx.selection
        if selection is not None and selection.type == "observation":
            obs = session.get(Observation, selection.id)
            if obs is not None and obs.category == LAB and obs.verified_at is not None:
                out.append(_value_statement(obs, codes.get(obs.code or ""), ctx, "selection"))
        code_ids = [c for c in ctx.entity_ids("observation_code") if c in codes]
        if ctx.ctx.screen in ("trend", "detail") and code_ids:
            out += _code_statements(session, ctx, codes[code_ids[0]])
        elif ctx.ctx.screen in ("matrix", "compare", "list"):
            day = _day_statement(session, ctx)
            if day is not None:
                out.append(day)
        marker_ids = set(ctx.entity_ids("lab_marker"))
        if marker_ids and ctx.ctx.screen in ("trend", "detail"):
            for marker in markers_for(session):
                if marker.id in marker_ids:
                    statement = _marker_statement(session, ctx, marker, codes)
                    if statement is not None:
                        out.append(statement)
        unverified = _unverified_statement(session, ctx)
        if unverified is not None:
            out.append(unverified)
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        codes = lab_codes(session)
        if ctx.ctx.screen == "report":
            return _report_facts(ctx, session, codes)
        lang = ctx.lang
        code_ids = [c for c in ctx.entity_ids("observation_code") if c in codes]
        if code_ids:
            values = lab_observations(session, ctx.person.id, codes=code_ids[:5])[-40:]
        else:
            values = [o for o in lab_observations(session, ctx.person.id) if o.code]
            if values:
                last_day = local_day(values[-1].effective_at)
                values = [o for o in values if local_day(o.effective_at) == last_day]
        facts: list[TheaFact] = []
        for index, obs in enumerate(values[:60], start=1):
            info = codes.get(obs.code or "")
            source = observation_source(obs, index, lang)
            reference = reference_text(obs, lang)
            label = info.name(lang) if info else (obs.raw_name or "")
            facts.append(
                TheaFact(
                    id=source.id,
                    label=f"{label} (Referenz {reference})"
                    if reference and lang == "de"
                    else (f"{label} (reference {reference})" if reference else label),
                    value=format_value(obs, lang, unit="", info=info),
                    unit=unit_label(obs.unit) or None,
                    at=obs.effective_at,
                    source=source,
                )
            )
        return facts


# --- export --------------------------------------------------------------------------------------
class LabExport:
    """``labs_report`` rows plus a flat, readable ``labs_value`` table (one row per lab observation)."""

    module = MODULE

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict]]:
        codes = lab_codes(session)
        query = select(Observation).where(Observation.category == LAB)
        if person_id is not None:
            query = query.where(Observation.person_id == person_id)
        values = []
        for obs in session.scalars(query.order_by(Observation.person_id, Observation.effective_at)):
            info = codes.get(obs.code or "")
            values.append(
                {
                    "id": obs.id,
                    "person_id": obs.person_id,
                    "report_id": obs.group_id,
                    "date": local_day(obs.effective_at).isoformat(),
                    "code": obs.code,
                    "loinc": obs.loinc,
                    "name_de": info.names.get("de") if info else obs.raw_name,
                    "value_num": obs.value_num,
                    "comparator": obs.comparator,
                    "value_text": obs.value_text,
                    "unit": obs.unit,
                    "ref_low": obs.ref_low,
                    "ref_high": obs.ref_high,
                    "ref_text": obs.ref_text,
                    "lab_flag": obs.lab_flag,
                    "lab_name": obs.lab_name,
                    "source": obs.source,
                    "verified_at": obs.verified_at.isoformat() if obs.verified_at else None,
                    "raw_name": obs.raw_name,
                    "raw_value": obs.raw_value,
                    "raw_unit": obs.raw_unit,
                    "raw_reference": obs.raw_reference,
                    "document_id": obs.document_id,
                    "page_no": obs.page_no,
                }
            )
        return {"labs_report": model_rows(session, LabReport, person_id), "labs_value": values}


lab_export = LabExport()


# --- search --------------------------------------------------------------------------------------
class LabSearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        key = normalize_key(query)
        if len(key) < 2:
            return []
        like = f"%{key}%"
        code_ids = list(
            dict.fromkeys(
                session.scalars(
                    select(CodeAlias.code_id)
                    .join(ObservationCode, ObservationCode.id == CodeAlias.code_id)
                    .where(
                        ObservationCode.category == LAB, or_(CodeAlias.alias.like(like), CodeAlias.code_id.like(like))
                    )
                    .limit(200)
                )
            )
        )[:15]
        hits: list[SearchHit] = []
        if code_ids:
            codes = lab_codes(session)
            exact = set(
                session.scalars(
                    select(CodeAlias.code_id).where(CodeAlias.alias == key, CodeAlias.code_id.in_(code_ids))
                )
            )
            stmt = select(Observation).where(
                Observation.category == LAB, Observation.code.in_(code_ids), Observation.verified_at.is_not(None)
            )
            if person_id:
                stmt = stmt.where(Observation.person_id == person_id)
            grouped: dict[tuple[str, str], list[Observation]] = defaultdict(list)
            for obs in session.scalars(stmt):
                grouped[(obs.person_id, obs.code or "")].append(obs)
            for (pid, code), rows in grouped.items():
                info = codes.get(code)
                if info is None:
                    continue
                last = max(rows, key=lambda o: o.effective_at)
                hits.append(
                    SearchHit(
                        module=MODULE,
                        type="observation_code",
                        id=code,
                        person_id=pid,
                        title=t("search.code_title", "de", name=info.name("de")),
                        snippet=t(
                            "search.code_snippet", "de", count=len(rows), date=format_date(last.effective_at, "de")
                        ),
                        at=last.effective_at,
                        url=f"/labs/{code}",
                        score=0.9 if code in exact else 0.6,
                    )
                )
        report_stmt = select(LabReport).where(LabReport.lab_name.ilike(f"%{query}%"))
        if person_id:
            report_stmt = report_stmt.where(LabReport.person_id == person_id)
        for report in session.scalars(report_stmt.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="lab_report",
                    id=report.id,
                    person_id=report.person_id,
                    title=t("search.report_title", "de", lab=report.lab_name or ""),
                    at=report.collected_at,
                    url=f"/labs?report={report.id}",
                    score=0.4,
                )
            )
        return hits


# --- summary -------------------------------------------------------------------------------------
class LabSummary:
    """Doctor's visit: latest verified value of a few key codes with the source's reference range."""

    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        if purpose != "doctor_visit":
            return []
        codes = lab_codes(session)
        wanted = [c for c in SUMMARY_CODES if c in codes]
        latest: dict[str, Observation] = {}
        for obs in lab_observations(session, person_id, codes=wanted):
            latest[obs.code or ""] = obs
        items = []
        for code in wanted:
            obs = latest.get(code)
            if obs is None:
                continue
            info = codes[code]
            flag = out_flag(obs)
            reference = reference_text(obs, lang)
            detail = format_date(local_day(obs.effective_at), lang)
            if reference:
                detail += " · " + t("summary.reference", lang, range=reference)
            if obs.lab_flag:
                detail += f" · {obs.lab_flag}"
            items.append(
                SummaryItem(
                    label=info.name("de"),
                    value=format_value(obs, lang, info=info),
                    detail=detail,
                    tone="beachten" if flag else "neutral",
                    source_ref=EntityRef(type="observation", id=obs.id, label=source_label(obs, lang)),
                )
            )
        return [
            SummarySection(
                key="labs",
                title_key="labs:summary.title",
                title=t("summary.title", lang),
                module=MODULE,
                order=40,
                items=items,
                empty_text=t("summary.empty", lang),
            )
        ]
