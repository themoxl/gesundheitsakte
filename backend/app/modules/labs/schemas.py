"""API models of the labs module (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from app.core.capture.contract import CaptureCheck
from app.modules.labs.normalize import OutFlag, ReferenceComparator, ReferenceStatus
from app.schemas import ApiModel

UnitSystemParam = Literal["conventional", "si"]
RowKind = Literal["code", "derived", "unmapped"]


# --- catalog -------------------------------------------------------------------------------------
class LabCodeInfo(ApiModel):
    id: str
    names: dict[str, str]
    panel: str | None
    loinc: str | None
    canonical_unit: str | None
    conventional_unit: str | None
    si_unit: str | None
    plausible_min: float | None
    plausible_max: float | None
    decimals: int | None
    value_type: str
    sort_order: int


class DerivedMarkerInfo(ApiModel):
    id: str
    names: dict[str, str]
    inputs: list[str]
    fallback_inputs: dict[str, list[str]]
    input_units: dict[str, str]
    formula: str
    unit: str
    decimals: int
    description: dict[str, str] | None
    reference: str
    source_url: str | None


class PanelInfo(ApiModel):
    id: str
    order: int
    count: int = 0


class LabCatalogRead(ApiModel):
    panels: list[PanelInfo]
    codes: list[LabCodeInfo]
    markers: list[DerivedMarkerInfo]


class LabReportScope(ApiModel):
    """Coverage of the exact verified observation selection used in a Lab AI report."""

    total: int
    included: int
    omitted: int
    parameters: int
    included_parameters: int
    dates: int
    included_dates: int
    from_: date | None = Field(alias="from")
    to: date | None


# --- values --------------------------------------------------------------------------------------
class LabValueRead(ApiModel):
    id: str
    person_id: str
    code: str | None
    name: str
    panel: str | None
    value_num: float | None
    comparator: str | None
    value_text: str | None
    unit: str | None
    value_canonical: float | None
    unit_canonical: str | None
    decimals: int | None  # display decimals in ``unit``
    effective_at: datetime
    collected_on: date
    ref_low: float | None
    ref_high: float | None
    ref_text: str | None
    ref_comparator: ReferenceComparator | None = None
    reference_status: ReferenceStatus = "unknown"
    lab_flag: str | None
    out: OutFlag | None
    lab_name: str | None
    source: str
    report_id: str | None
    document_id: str | None
    page_no: int | None
    capture_id: str | None
    verified_at: datetime | None
    raw_name: str | None
    raw_value: str | None
    raw_unit: str | None
    raw_reference: str | None
    note: str | None
    checks: list[dict[str, Any]] | None
    created_at: datetime
    updated_at: datetime


class LabValueUpdate(ApiModel):
    """Corrections of the normalised view (``raw_*`` is never touched)."""

    code: str | None = None
    value: str | None = Field(default=None, max_length=100)  # as typed: "5,8", "<0,5", "negativ"
    unit: str | None = Field(default=None, max_length=64)
    reference: str | None = Field(default=None, max_length=120)  # as typed: "3,5 - 5,0", "< 200"
    collected_on: date | None = None
    note: str | None = None
    verified: bool | None = None
    learn_alias: bool = True  # a changed code becomes an alias of the raw name


class VerifyRequest(ApiModel):
    ids: list[str] = Field(min_length=1, max_length=5000)


class VerifyResult(ApiModel):
    verified: int


# --- matrix / series / compare -------------------------------------------------------------------
class MatrixCell(ApiModel):
    date: date
    observation_id: str | None = None
    value_num: float | None = None
    comparator: str | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    ref_comparator: ReferenceComparator | None = None
    reference_status: ReferenceStatus = "no_reference"
    lab_flag: str | None = None
    out: OutFlag | None = None
    converted: bool = False
    count: int = 1
    report_id: str | None = None
    document_id: str | None = None
    page_no: int | None = None
    lab_name: str | None = None
    input_ids: list[str] = Field(default_factory=list)  # derived markers: observations used


class MatrixRow(ApiModel):
    key: str  # code id | "derived:<marker>" | "raw:<normalised raw name>"
    kind: RowKind
    code: str | None
    name: str
    names: dict[str, str]
    panel: str
    unit: str | None
    decimals: int | None
    sort_order: int
    cells: list[MatrixCell]


class MatrixDate(ApiModel):
    date: date
    report_ids: list[str]
    lab_names: list[str]


class LabMatrix(ApiModel):
    person_id: str
    unit_system: UnitSystemParam
    dates: list[MatrixDate]
    rows: list[MatrixRow]
    panels: list[PanelInfo]
    unverified_count: int
    total_values: int


class SeriesPoint(ApiModel):
    observation_id: str
    date: date
    value_num: float | None
    comparator: str | None
    value_text: str | None
    unit: str | None
    ref_low: float | None
    ref_high: float | None
    ref_text: str | None
    ref_comparator: ReferenceComparator | None = None
    reference_status: ReferenceStatus = "unknown"
    lab_flag: str | None
    out: OutFlag | None
    converted: bool
    lab_name: str | None
    report_id: str | None
    document_id: str | None
    page_no: int | None
    raw_value: str | None
    raw_unit: str | None
    raw_reference: str | None


class LabSeries(ApiModel):
    code: LabCodeInfo
    unit: str | None
    decimals: int | None  # display decimals in ``unit``
    unit_system: UnitSystemParam
    available_systems: list[UnitSystemParam]
    points: list[SeriesPoint]
    unverified_count: int


class DerivedInput(ApiModel):
    input: str
    code: str
    observation_id: str
    value_num: float
    unit: str | None


class DerivedPoint(ApiModel):
    date: date
    value_num: float
    inputs: list[DerivedInput]


class DerivedSeries(ApiModel):
    marker: DerivedMarkerInfo
    points: list[DerivedPoint]


class CompareRow(ApiModel):
    key: str
    kind: RowKind
    code: str | None
    name: str
    panel: str
    unit: str | None
    decimals: int | None
    a: MatrixCell | None
    b: MatrixCell | None
    delta: float | None  # b - a, only for two plain numbers in the same unit


class LabCompare(ApiModel):
    dates: list[date]
    date_a: date | None
    date_b: date | None
    unit_system: UnitSystemParam
    rows: list[CompareRow]


class LatestValue(ApiModel):
    observation_id: str
    code: str
    name: str
    panel: str | None
    date: date
    value_num: float | None
    comparator: str | None
    value_text: str | None
    unit: str | None
    decimals: int | None
    ref_low: float | None
    ref_high: float | None
    ref_text: str | None
    ref_comparator: ReferenceComparator | None = None
    reference_status: ReferenceStatus = "unknown"
    out: OutFlag | None


class LatestLabs(ApiModel):
    date: date | None
    values: list[LatestValue]
    unverified_count: int
    report_count: int


class LabStats(ApiModel):
    reports: int
    values: int
    unverified: int
    codes: int
    first_date: date | None
    last_date: date | None


# --- reports / manual entry ----------------------------------------------------------------------
class LabReportRead(ApiModel):
    id: str
    person_id: str
    document_id: str | None
    provider_id: str | None
    capture_id: str | None
    lab_name: str | None
    title: str | None
    collected_at: datetime | None
    reported_at: date | None
    source: str
    note: str | None
    dates: list[date] = Field(default_factory=list)
    value_count: int = 0
    unverified_count: int = 0
    created_at: datetime
    updated_at: datetime


class LabReportDetail(LabReportRead):
    values: list[LabValueRead] = Field(default_factory=list)


class LabReportUpdate(ApiModel):
    lab_name: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    reported_at: date | None = None
    provider_id: str | None = None
    document_id: str | None = None
    note: str | None = None


class LabEntryItem(ApiModel):
    code: str
    value: str = Field(min_length=1, max_length=100)  # "5,8", "<0,5", "negativ"
    unit: str | None = Field(default=None, max_length=64)
    reference: str | None = Field(default=None, max_length=120)
    flag: str | None = Field(default=None, max_length=8)


class LabEntryCreate(ApiModel):
    """Manual entry: one report date, several values; verified immediately (human typed it)."""

    person_id: str
    collected_on: date
    lab_name: str | None = Field(default=None, max_length=200)
    provider_id: str | None = None
    document_id: str | None = None
    note: str | None = None
    items: list[LabEntryItem] = Field(min_length=1, max_length=300)


# --- CSV import ----------------------------------------------------------------------------------
class CsvMapping(ApiModel):
    """Column mapping (header names). Wide tables: ``value_columns`` header -> date. Long tables: ``value``
    (+ ``date`` column or ``default_date``)."""

    name: str
    unit: str | None = None
    reference: str | None = None
    flag: str | None = None
    value: str | None = None
    date: str | None = None
    value_columns: dict[str, dt.date] = Field(default_factory=dict)
    default_date: dt.date | None = None


class CsvPreview(ApiModel):
    format: Literal["bloodwork", "wide", "long", "unknown"]
    delimiter: str
    encoding: str
    headers: list[str]
    mapping: CsvMapping | None
    ignored_columns: list[str]
    row_count: int
    dates: list[date]
    payload: dict[str, Any]
    checks: list[CaptureCheck]
    warnings: list[str]


class CsvImportResult(ApiModel):
    capture_id: str
    item_count: int
    status: str
