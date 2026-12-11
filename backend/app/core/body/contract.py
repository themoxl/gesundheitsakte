from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import Field
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment
from app.schemas import ApiModel


@dataclass(frozen=True)
class BodyProvider:
    """Derive assignments for existing refs in one batch, checking the expected owner of each ID.

    ``expected=False`` is for records that only sometimes concern a body area (an illness episode with fever):
    they appear under an area when one can be derived, but never in the list of entries left to assign.
    """

    ref_type: str
    derive: Callable[[Session, Mapping[str, str]], dict[str, tuple[Assignment, ...]]]
    expected: bool = True


class BodyMeasurementPoint(ApiModel):
    at: datetime
    value: float


class BodyMeasurement(ApiModel):
    """Latest verified value of one measurement with a short history, as its own module shows it."""

    code: str
    name: str
    value: float | None = None
    comparator: str | None = None
    value_text: str | None = None
    unit: str | None = None
    decimals: int | None = None
    at: datetime
    precision: Literal["date", "datetime"] = "datetime"
    # reference range as recorded with the value (labs); never a threshold of this app
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    ref_comparator: str | None = None
    out: str | None = None  # "H" | "L" | "!" when outside that recorded reference
    url: str | None = None
    series: list[BodyMeasurementPoint] = Field(default_factory=list)  # oldest first


class BodyMeasurementGroup(ApiModel):
    id: str  # "<module>:<key>"
    module: str
    key: str  # lab panel or body system; the module's own label applies when ``label`` is empty
    label: str | None = None
    url: str | None = None
    items: list[BodyMeasurement]


@dataclass(frozen=True)
class BodyMeasurementProvider:
    """Measurements a module can show at a body area or system (lab panels, vital signs).

    ``targets`` says where each group key belongs; ``load(session, person_id, keys, lang)`` returns the groups
    for the requested keys, leaving out groups without verified values. ``counts(session, person_id)`` is the
    cheap companion for the overview: how many values each group key would show.
    """

    module: str
    targets: Mapping[str, tuple[Assignment, ...]]
    load: Callable[[Session, str, Sequence[str], str], list[BodyMeasurementGroup]]
    counts: Callable[[Session, str], Mapping[str, int]]
