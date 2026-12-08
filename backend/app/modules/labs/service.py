"""Labs services: catalog snapshot, preparing raw lab lines, writing observations, matrix/series/compare.

Values are stored in the core ``observation`` table (category ``laboratory``) via ``upsert_observation``;
``raw_*`` columns keep what the source printed, the normalised columns are a derived view. Only verified
values (``verified_at`` set) appear in matrix, charts, timeline, summary and derived markers.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.observations.models import Observation, ObservationCode
from app.core.observations.service import AliasMatch, resolve_codes, upsert_observation
from app.db import session_settings
from app.i18n import DISPLAY_TZ
from app.modules.labs.derived import DerivedMarker, safe_markers
from app.modules.labs.models import LabReport
from app.modules.labs.normalize import (
    OUT_FLAGS,
    OutFlag,
    ParsedValue,
    ReferenceStatus,
    RefRange,
    parse_flag,
    parse_reference,
    parse_value,
    reference_comparator,
    reference_status,
)
from app.modules.labs.schemas import (
    CompareRow,
    DerivedInput,
    DerivedMarkerInfo,
    DerivedPoint,
    DerivedSeries,
    LabCodeInfo,
    LabCompare,
    LabMatrix,
    LabSeries,
    LabValueRead,
    LatestLabs,
    LatestValue,
    MatrixCell,
    MatrixDate,
    MatrixRow,
    PanelInfo,
    SeriesPoint,
)
from app.modules.labs.units import (
    UNIT_SIBLINGS,
    UNIT_SYSTEMS,
    CodeCandidate,
    CodeInfo,
    UnitSystem,
    convert_for,
    convertible,
    lab_unit,
    pick_by_unit,
    plausible_check,
    round_to,
    to_canonical,
    unit_decimals,
)
from app.text import normalize_key

LAB = "laboratory"
# Matrix groups in display order (catalog ``panel``). "sonstige" only catches codes without a panel; rows without
# a catalog code go to UNMAPPED_PANEL, always last. Labels: frontend labs i18n ``panels.<id>``.
PANELS = (
    "blutbild",
    "differential",
    "elektrolyte",
    "niere",
    "leber",
    "pankreas",
    "herz",
    "lipide",
    "glukose",
    "schilddruese",
    "eisen",
    "vitamine",
    "entzuendung",
    "gerinnung",
    "urin",
    "hormone",
    "tumormarker",
    "elektrophorese",
    "immunologie",
    "sonstige",
)
DERIVED_PANEL = "derived"
UNMAPPED_PANEL = "unmapped"


# --- dates ---------------------------------------------------------------------------------------
def effective_at_for(day: date) -> datetime:
    """Lab values have date precision: stored as local noon (stable across time zones and DST)."""
    return datetime.combine(day, time(12, 0), tzinfo=DISPLAY_TZ)


def local_day(moment: datetime) -> date:
    return moment.astimezone(DISPLAY_TZ).date() if moment.tzinfo else moment.date()


# --- catalog -------------------------------------------------------------------------------------
def _info(row: ObservationCode) -> CodeInfo:
    return CodeInfo(
        id=row.id,
        names=dict(row.names or {}),
        panel=row.panel,
        canonical_unit=row.canonical_unit,
        molar_mass=row.molar_mass,
        plausible_min=row.plausible_min,
        plausible_max=row.plausible_max,
        decimals=row.decimals,
        value_type=row.value_type,
        sort_order=row.sort_order,
        loinc=row.loinc,
    )


def lab_codes(session: Session) -> dict[str, CodeInfo]:
    rows = session.scalars(
        select(ObservationCode).where(ObservationCode.category == LAB).order_by(ObservationCode.sort_order)
    )
    return {row.id: _info(row) for row in rows}


def code_info_read(info: CodeInfo) -> LabCodeInfo:
    systems = UNIT_SYSTEMS.get(info.id)
    return LabCodeInfo(
        id=info.id,
        names=info.names,
        panel=info.panel,
        loinc=info.loinc,
        canonical_unit=info.canonical_unit,
        conventional_unit=systems[0] if systems else None,
        si_unit=systems[1] if systems else None,
        plausible_min=info.plausible_min,
        plausible_max=info.plausible_max,
        decimals=info.decimals,
        value_type=info.value_type,
        sort_order=info.sort_order,
    )


def markers_for(session: Session) -> list[DerivedMarker]:
    return safe_markers(session_settings(session).catalog_dir)


def marker_info(marker: DerivedMarker) -> DerivedMarkerInfo:
    return DerivedMarkerInfo(
        id=marker.id,
        names={str(k): v for k, v in marker.names.items()},
        inputs=marker.inputs,
        fallback_inputs=marker.fallback_inputs,
        input_units=marker.input_units,
        formula=marker.formula,
        unit=marker.unit,
        decimals=marker.decimals,
        description={str(k): v for k, v in marker.description.items()} if marker.description else None,
        reference=marker.reference,
        source_url=marker.source_url,
    )


def panel_order(panel: str | None) -> int:
    if panel in PANELS:
        return PANELS.index(panel)
    if panel == DERIVED_PANEL:
        return len(PANELS) + 1
    if panel == UNMAPPED_PANEL:
        return len(PANELS) + 2
    return len(PANELS)


# --- preparing raw lines -------------------------------------------------------------------------
_PAREN_RE = re.compile(r"^(?P<outer>.*?)\s*\((?P<inner>[^()]+)\)\s*(?P<tail>.*)$")
_MATERIAL_RE = re.compile(
    r"\s*(?:,|\(|\s)\s*(?:im|in|i\.)\s*(?:serum|plasma|vollblut|blut|edta-blut|urin|harn|s\.|p\.|b\.|u\.)\)?\s*$",
    re.IGNORECASE,
)


def resolve_lab_codes(session: Session, raw_name: str | None) -> list[AliasMatch]:
    """Alias lookup with a few safe variants: ``Hämoglobin (Hb)`` -> outer/inner part, ``Kreatinin i.S.``.

    Returns every code of the most specific variant that matches (the full name before its parts, so
    ``Folsäure (Erythrozyten)`` never falls back to ``Folsäure``); learned aliases first, then catalog order."""
    if not raw_name or not raw_name.strip():
        return []
    name = raw_name.strip()
    candidates = [name]
    stripped = _MATERIAL_RE.sub("", name).strip()
    if stripped and stripped != name:
        candidates.append(stripped)
    match = _PAREN_RE.match(stripped or name)
    if match:
        candidates += [f"{match.group('outer')} {match.group('tail')}".strip(), match.group("inner").strip()]
    candidates.append(name.rstrip(" :*"))
    for candidate in dict.fromkeys(c for c in candidates if c):
        matches = resolve_codes(session, candidate, category=LAB)
        if matches:
            return matches
    return []


def resolve_lab_code(session: Session, raw_name: str | None) -> str | None:
    """Name-only lookup (first match); :func:`resolve_lab_value` also looks at the printed unit."""
    matches = resolve_lab_codes(session, raw_name)
    return matches[0].code_id if matches else None


def resolve_lab_value(
    session: Session, codes: dict[str, CodeInfo], raw_name: str | None, raw_unit: str | None
) -> tuple[CodeInfo | None, str | None]:
    """Code for a printed name AND unit -> ``(code, unit as UCUM)``.

    A name can belong to several codes (catalog aliases shared by e.g. ``alpha1_pct``/``alpha1_abs``,
    ``hba1c``/``hba1c_ifcc``, plus the % <-> count ``UNIT_SIBLINGS``). The printed unit decides
    (:func:`units.pick_by_unit`); without a printed unit, or if it fits none of them, the first match wins."""
    infos: list[tuple[CodeInfo, bool]] = []
    for code_id, source in resolve_lab_codes(session, raw_name):
        if code_id in codes:
            infos.append((codes[code_id], source == "user"))
    known = {info.id for info, _ in infos}
    for info, _ in list(infos):
        sibling = codes.get(UNIT_SIBLINGS.get(info.id, ""))
        if sibling is not None and sibling.id not in known:
            infos.append((sibling, False))
            known.add(sibling.id)
    if not infos:
        return None, lab_unit(session, raw_unit, None)
    first = infos[0][0]
    if len(infos) == 1 or not (raw_unit or "").strip():
        return first, lab_unit(session, raw_unit, first)
    candidates = [CodeCandidate(info, lab_unit(session, raw_unit, info), learned) for info, learned in infos]
    chosen = pick_by_unit(candidates) or candidates[0]
    return chosen.info, chosen.unit


@dataclass
class PreparedValue:
    code: str | None
    code_source: str | None  # "catalog" | "user" | None
    info: CodeInfo | None
    unit: str | None
    parsed: ParsedValue
    ref: RefRange | None
    flag: str | None  # printed flag (normalised)

    @property
    def unit_ok(self) -> bool | None:
        """``None`` = nothing to check (no code / qualitative)."""
        if self.info is None or self.parsed.value_num is None or not self.info.canonical_unit:
            return None
        return convertible(self.info, self.unit)

    def canonical(self) -> float | None:
        return to_canonical(self.info, self.parsed.value_num, self.unit)[0]


def prepare_value(
    session: Session,
    codes: dict[str, CodeInfo],
    *,
    raw_name: str | None,
    value: str | None,
    unit: str | None,
    reference: str | None,
    flag: str | None = None,
    code: str | None = None,
    code_source: str | None = None,
) -> PreparedValue:
    """Normalise one printed lab line: code by name and unit (:func:`resolve_lab_value`).
    ``code_source == "user"`` keeps the given code (review correction)."""
    if code_source == "user":
        info = codes.get(code) if code else None
        unit_ucum = lab_unit(session, unit, info)
    else:
        info, unit_ucum = resolve_lab_value(session, codes, raw_name, unit)
        code = info.id if info is not None else None
        code_source = "catalog" if code else None
    parsed = parse_value(value, plausible_check(info, unit_ucum))
    return PreparedValue(
        code=code,
        code_source=code_source,
        info=info,
        unit=unit_ucum,
        parsed=parsed,
        ref=parse_reference(reference),
        flag=parse_flag(flag) or parsed.flag,
    )


# --- writing -------------------------------------------------------------------------------------
def same_value_exists(
    session: Session, person_id: str, code: str, effective_at: datetime, parsed: ParsedValue
) -> Observation | None:
    """Cross-source duplicate (same person, code, day and value) - e.g. CSV import of an applied PDF."""
    query = select(Observation).where(
        Observation.person_id == person_id,
        Observation.category == LAB,
        Observation.code == code,
        Observation.effective_at == effective_at,
    )
    if parsed.value_num is not None:
        query = query.where(Observation.value_num == parsed.value_num)
    else:
        query = query.where(Observation.value_text == parsed.value_text)
    return session.scalar(query.limit(1))


def write_value(
    session: Session,
    *,
    person_id: str,
    prepared: PreparedValue,
    day: date,
    source: str,
    source_ref: str | None,
    verified_at: datetime | None,
    report: LabReport | None = None,
    raw_name: str | None = None,
    raw_value: str | None = None,
    raw_unit: str | None = None,
    raw_reference: str | None = None,
    raw_flag: str | None = None,
    document_id: str | None = None,
    page_no: int | None = None,
    capture_id: str | None = None,
    extraction_method: str | None = None,
    checks: list[dict[str, Any]] | None = None,
    created_by: str | None = None,
    note: str | None = None,
) -> tuple[Observation, bool]:
    """Insert one lab value (idempotent per ``source_ref`` and across sources for identical values)."""
    effective_at = effective_at_for(day)
    if prepared.code:
        existing = same_value_exists(session, person_id, prepared.code, effective_at, prepared.parsed)
        if existing is not None:
            return existing, False
    value_canonical, unit_canonical = to_canonical(prepared.info, prepared.parsed.value_num, prepared.unit)
    ref = prepared.ref
    context = {"raw_flag": raw_flag} if raw_flag and raw_flag != prepared.flag else None
    data: dict[str, Any] = {
        "person_id": person_id,
        "category": LAB,
        "code": prepared.code,
        "value_num": prepared.parsed.value_num,
        "comparator": prepared.parsed.comparator,
        "value_text": prepared.parsed.value_text,
        "unit": prepared.unit,
        "value_canonical": value_canonical,
        "unit_canonical": unit_canonical,
        "effective_at": effective_at,
        "effective_precision": "date",
        "group_id": report.id if report is not None else None,
        "context_json": context,
        "note": note,
        "source": source,
        "source_ref": source_ref,
        "document_id": document_id,
        "page_no": page_no,
        "capture_id": capture_id,
        "extraction_method": extraction_method,
        "checks_json": checks,
        "verified_at": verified_at,
        "raw_name": raw_name,
        "raw_value": raw_value,
        "raw_unit": raw_unit,
        "raw_reference": raw_reference,
        "ref_low": ref.low if ref else None,
        "ref_high": ref.high if ref else None,
        "ref_text": ref.text if ref else None,
        "lab_flag": prepared.flag,
        "lab_name": report.lab_name if report is not None else None,
        "created_by": created_by,
    }
    return upsert_observation(session, data)


def update_report_dates(session: Session, report: LabReport) -> None:
    first = session.scalar(
        select(func.min(Observation.effective_at)).where(Observation.group_id == report.id, Observation.category == LAB)
    )
    report.collected_at = first


# --- reading -------------------------------------------------------------------------------------
def lab_observations(
    session: Session,
    person_id: str,
    *,
    verified: bool | None = True,
    codes: Iterable[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Observation]:
    query = select(Observation).where(Observation.person_id == person_id, Observation.category == LAB)
    if verified is True:
        query = query.where(Observation.verified_at.is_not(None))
    elif verified is False:
        query = query.where(Observation.verified_at.is_(None))
    if codes is not None:
        query = query.where(Observation.code.in_(list(codes)))
    if date_from is not None:
        query = query.where(Observation.effective_at >= datetime.combine(date_from, time.min, tzinfo=DISPLAY_TZ))
    if date_to is not None:
        query = query.where(Observation.effective_at <= datetime.combine(date_to, time.max, tzinfo=DISPLAY_TZ))
    return list(session.scalars(query.order_by(Observation.effective_at, Observation.created_at, Observation.id)))


def unverified_count(session: Session, person_id: str) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Observation)
            .where(Observation.person_id == person_id, Observation.category == LAB, Observation.verified_at.is_(None))
        )
        or 0
    )


def observation_status(obs: Observation) -> ReferenceStatus:
    return reference_status(
        obs.value_num, obs.comparator, obs.ref_low, obs.ref_high, value_text=obs.value_text, ref_text=obs.ref_text
    )


def out_flag(obs: Observation) -> OutFlag | None:
    return OUT_FLAGS.get(observation_status(obs))


def value_read(obs: Observation, codes: dict[str, CodeInfo], lang: str = "de") -> LabValueRead:
    info = codes.get(obs.code) if obs.code else None
    position = observation_status(obs)
    return LabValueRead(
        id=obs.id,
        person_id=obs.person_id,
        code=obs.code,
        name=info.name(lang) if info else (obs.raw_name or ""),
        panel=info.panel if info else None,
        value_num=obs.value_num,
        comparator=obs.comparator,
        value_text=obs.value_text,
        unit=obs.unit,
        value_canonical=obs.value_canonical,
        unit_canonical=obs.unit_canonical,
        decimals=unit_decimals(info, obs.unit),
        effective_at=obs.effective_at,
        collected_on=local_day(obs.effective_at),
        ref_low=obs.ref_low,
        ref_high=obs.ref_high,
        ref_text=obs.ref_text,
        ref_comparator=reference_comparator(obs.ref_low, obs.ref_high, obs.ref_text),
        reference_status=position,
        lab_flag=obs.lab_flag,
        out=OUT_FLAGS.get(position),
        lab_name=obs.lab_name,
        source=obs.source,
        report_id=obs.group_id,
        document_id=obs.document_id,
        page_no=obs.page_no,
        capture_id=obs.capture_id,
        verified_at=obs.verified_at,
        raw_name=obs.raw_name,
        raw_value=obs.raw_value,
        raw_unit=obs.raw_unit,
        raw_reference=obs.raw_reference,
        note=obs.note,
        checks=obs.checks_json,
        created_at=obs.created_at,
        updated_at=obs.updated_at,
    )


def row_unit(info: CodeInfo | None, system: UnitSystem, fallback: str | None) -> str | None:
    if info is None:
        return fallback
    return info.system_unit(system) or fallback


def cell_for(obs: Observation, info: CodeInfo | None, target_unit: str | None, *, count: int = 1) -> MatrixCell:
    """Matrix cell; numbers converted into the row unit where possible (raw stays in the details)."""
    value, unit, low, high, converted = obs.value_num, obs.unit, obs.ref_low, obs.ref_high, False
    if value is not None and target_unit and obs.unit and obs.unit != target_unit:
        new_value = convert_for(info, value, obs.unit, target_unit)
        if new_value is not None:
            decimals = unit_decimals(info, target_unit)
            value, unit, converted = round_to(new_value, decimals), target_unit, True
            low = round_to(convert_for(info, low, obs.unit, target_unit), decimals) if low is not None else None
            high = round_to(convert_for(info, high, obs.unit, target_unit), decimals) if high is not None else None
    position = observation_status(obs)
    return MatrixCell(
        date=local_day(obs.effective_at),
        observation_id=obs.id,
        value_num=value,
        comparator=obs.comparator,
        value_text=obs.value_text,
        unit=unit,
        ref_low=low,
        ref_high=high,
        ref_text=obs.ref_text,
        ref_comparator=reference_comparator(obs.ref_low, obs.ref_high, obs.ref_text),
        reference_status=position,
        lab_flag=obs.lab_flag,
        out=OUT_FLAGS.get(position),
        converted=converted,
        count=count,
        report_id=obs.group_id,
        document_id=obs.document_id,
        page_no=obs.page_no,
        lab_name=obs.lab_name,
    )


def _row_key(obs: Observation) -> str:
    return obs.code if obs.code else f"raw:{normalize_key(obs.raw_name or '?')}"


@dataclass
class _Grid:
    """Verified observations grouped by row key and day (latest entry of a day wins)."""

    cells: dict[str, dict[date, list[Observation]]]
    days: dict[date, list[Observation]]

    @classmethod
    def build(cls, observations: list[Observation]) -> _Grid:
        cells: dict[str, dict[date, list[Observation]]] = defaultdict(lambda: defaultdict(list))
        days: dict[date, list[Observation]] = defaultdict(list)
        for obs in observations:
            day = local_day(obs.effective_at)
            cells[_row_key(obs)][day].append(obs)
            days[day].append(obs)
        return cls(cells=cells, days=days)

    def latest(self, key: str, day: date) -> Observation | None:
        found = self.cells.get(key, {}).get(day)
        return max(found, key=lambda o: o.created_at) if found else None

    def day_values(self, day: date) -> dict[str, Observation]:
        out: dict[str, Observation] = {}
        for obs in sorted(self.days.get(day, []), key=lambda o: o.created_at):
            if obs.code:
                out[obs.code] = obs
        return out


def compute_marker(
    marker: DerivedMarker, day_values: dict[str, Observation], codes: dict[str, CodeInfo]
) -> tuple[float, list[DerivedInput]] | None:
    values: dict[str, float] = {}
    used: list[DerivedInput] = []
    for input_id in marker.inputs:
        for candidate in marker.candidates(input_id):
            obs = day_values.get(candidate)
            if obs is None or obs.value_num is None or obs.comparator:
                continue
            info = codes.get(candidate)
            target = marker.unit_for(input_id, candidate) or (info.canonical_unit if info else None)
            converted = convert_for(info, obs.value_num, obs.unit, target) if target else obs.value_num
            if converted is None:
                continue
            values[input_id] = converted
            used.append(
                DerivedInput(input=input_id, code=candidate, observation_id=obs.id, value_num=converted, unit=target)
            )
            break
    result = marker.evaluate(values)
    return (result, used) if result is not None else None


def build_matrix(
    session: Session,
    person_id: str,
    *,
    unit_system: UnitSystem = "conventional",
    panel: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    include_derived: bool = True,
    lang: str = "de",
) -> LabMatrix:
    codes = lab_codes(session)
    observations = lab_observations(session, person_id, date_from=date_from, date_to=date_to)
    grid = _Grid.build(observations)
    rows: list[MatrixRow] = []
    for key, by_day in grid.cells.items():
        sample = max((o for obs_list in by_day.values() for o in obs_list), key=lambda o: o.effective_at)
        info = codes.get(sample.code) if sample.code else None
        unit = row_unit(info, unit_system, sample.unit)
        cells = []
        for day in sorted(by_day):
            obs = grid.latest(key, day)
            if obs is not None:
                cells.append(cell_for(obs, info, unit, count=len(by_day[day])))
        rows.append(
            MatrixRow(
                key=key,
                kind="code" if info is not None or sample.code else "unmapped",
                code=sample.code,
                name=info.name(lang) if info else (sample.raw_name or sample.code or "?"),
                names=info.names if info else {"de": sample.raw_name or "", "en": sample.raw_name or ""},
                panel=(info.panel or "sonstige") if info else UNMAPPED_PANEL,
                unit=unit,
                decimals=unit_decimals(info, unit),
                sort_order=info.sort_order if info else 100000,
                cells=cells,
            )
        )
    if include_derived:
        for index, marker in enumerate(markers_for(session)):
            cells = []
            for day in sorted(grid.days):
                computed = compute_marker(marker, grid.day_values(day), codes)
                if computed is None:
                    continue
                value, inputs = computed
                cells.append(
                    MatrixCell(
                        date=day, value_num=value, unit=marker.unit, input_ids=[i.observation_id for i in inputs]
                    )
                )
            if cells:
                rows.append(
                    MatrixRow(
                        key=f"derived:{marker.id}",
                        kind="derived",
                        code=None,
                        name=marker.name(lang),
                        names={str(k): v for k, v in marker.names.items()},
                        panel=DERIVED_PANEL,
                        unit=marker.unit,
                        decimals=marker.decimals,
                        sort_order=90000 + index,
                        cells=cells,
                    )
                )
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[row.panel] += 1
    panels = [PanelInfo(id=p, order=panel_order(p), count=c) for p, c in counts.items()]
    panels.sort(key=lambda p: (p.order, p.id))
    if panel:
        rows = [row for row in rows if row.panel == panel]
    rows.sort(key=lambda r: (panel_order(r.panel), r.sort_order, r.name))
    shown_days = sorted({cell.date for row in rows for cell in row.cells})
    dates = []
    for day in shown_days:
        day_obs = grid.days.get(day, [])
        dates.append(
            MatrixDate(
                date=day,
                report_ids=sorted({o.group_id for o in day_obs if o.group_id}),
                lab_names=sorted({o.lab_name for o in day_obs if o.lab_name}),
            )
        )
    return LabMatrix(
        person_id=person_id,
        unit_system=unit_system,
        dates=dates,
        rows=rows,
        panels=panels,
        unverified_count=unverified_count(session, person_id),
        total_values=len(observations),
    )


def build_series(
    session: Session, person_id: str, info: CodeInfo, *, unit_system: UnitSystem = "conventional"
) -> LabSeries:
    observations = lab_observations(session, person_id, codes=[info.id])
    fallback = observations[-1].unit if observations else None
    unit = row_unit(info, unit_system, fallback)
    points = []
    for obs in observations:
        cell = cell_for(obs, info, unit)
        points.append(
            SeriesPoint(
                observation_id=obs.id,
                date=cell.date,
                value_num=cell.value_num,
                comparator=cell.comparator,
                value_text=cell.value_text,
                unit=cell.unit,
                ref_low=cell.ref_low,
                ref_high=cell.ref_high,
                ref_text=cell.ref_text,
                ref_comparator=cell.ref_comparator,
                reference_status=cell.reference_status,
                lab_flag=cell.lab_flag,
                out=cell.out,
                converted=cell.converted,
                lab_name=obs.lab_name,
                report_id=obs.group_id,
                document_id=obs.document_id,
                page_no=obs.page_no,
                raw_value=obs.raw_value,
                raw_unit=obs.raw_unit,
                raw_reference=obs.raw_reference,
            )
        )
    unverified = (
        session.scalar(
            select(func.count())
            .select_from(Observation)
            .where(
                Observation.person_id == person_id,
                Observation.code == info.id,
                Observation.verified_at.is_(None),
            )
        )
        or 0
    )
    return LabSeries(
        code=code_info_read(info),
        unit=unit,
        decimals=unit_decimals(info, unit),
        unit_system=unit_system,
        available_systems=["conventional", "si"] if info.id in UNIT_SYSTEMS else [],
        points=points,
        unverified_count=unverified,
    )


def build_derived_series(session: Session, person_id: str, marker: DerivedMarker) -> DerivedSeries:
    codes = lab_codes(session)
    grid = _Grid.build(lab_observations(session, person_id, codes=marker.all_codes()))
    points = []
    for day in sorted(grid.days):
        computed = compute_marker(marker, grid.day_values(day), codes)
        if computed is not None:
            points.append(DerivedPoint(date=day, value_num=computed[0], inputs=computed[1]))
    return DerivedSeries(marker=marker_info(marker), points=points)


def build_compare(
    session: Session,
    person_id: str,
    date_a: date | None,
    date_b: date | None,
    *,
    unit_system: UnitSystem = "conventional",
    lang: str = "de",
) -> LabCompare:
    matrix = build_matrix(session, person_id, unit_system=unit_system, lang=lang)
    days = [d.date for d in matrix.dates]
    if date_b is None and days:
        date_b = days[-1]
    if date_a is None and len(days) >= 2:
        date_a = days[-2]
    rows: list[CompareRow] = []
    for row in matrix.rows:
        by_day = {cell.date: cell for cell in row.cells}
        a, b = by_day.get(date_a) if date_a else None, by_day.get(date_b) if date_b else None
        if a is None and b is None:
            continue
        delta = None
        if (
            a is not None
            and b is not None
            and a.value_num is not None
            and b.value_num is not None
            and not a.comparator
            and not b.comparator
            and a.unit == b.unit
        ):
            delta = round(b.value_num - a.value_num, 6)
        rows.append(
            CompareRow(
                key=row.key,
                kind=row.kind,
                code=row.code,
                name=row.name,
                panel=row.panel,
                unit=row.unit,
                decimals=row.decimals,
                a=a,
                b=b,
                delta=delta,
            )
        )
    return LabCompare(dates=days, date_a=date_a, date_b=date_b, unit_system=unit_system, rows=rows)


def build_latest(session: Session, person_id: str, *, limit: int = 12, lang: str = "de") -> LatestLabs:
    codes = lab_codes(session)
    observations = [o for o in lab_observations(session, person_id) if o.code]
    report_count = (
        session.scalar(select(func.count()).select_from(LabReport).where(LabReport.person_id == person_id)) or 0
    )
    if not observations:
        return LatestLabs(date=None, values=[], unverified_count=unverified_count(session, person_id), report_count=0)
    last_day = local_day(observations[-1].effective_at)
    latest: dict[str, Observation] = {}
    for obs in observations:
        if local_day(obs.effective_at) == last_day and obs.code:
            latest[obs.code] = obs
    values = []
    for code, obs in sorted(latest.items(), key=lambda kv: codes[kv[0]].sort_order if kv[0] in codes else 99999):
        info = codes.get(code)
        position = observation_status(obs)
        values.append(
            LatestValue(
                observation_id=obs.id,
                code=code,
                name=info.name(lang) if info else code,
                panel=info.panel if info else None,
                date=last_day,
                value_num=obs.value_num,
                comparator=obs.comparator,
                value_text=obs.value_text,
                unit=obs.unit,
                decimals=unit_decimals(info, obs.unit),
                ref_low=obs.ref_low,
                ref_high=obs.ref_high,
                ref_text=obs.ref_text,
                ref_comparator=reference_comparator(obs.ref_low, obs.ref_high, obs.ref_text),
                reference_status=position,
                out=OUT_FLAGS.get(position),
            )
        )
    return LatestLabs(
        date=last_day,
        values=values[:limit],
        unverified_count=unverified_count(session, person_id),
        report_count=report_count,
    )
