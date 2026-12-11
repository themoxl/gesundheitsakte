"""Lab panels in the body view: which panel belongs to which organ or body system.

A read-only view over verified lab values. A panel without a clear place on the body (electrolytes, vitamins,
tumour markers ...) is not listed and stays in the labs module only.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.body.catalog import Assignment, area_assignment
from app.core.body.contract import (
    BodyMeasurement,
    BodyMeasurementGroup,
    BodyMeasurementPoint,
    BodyMeasurementProvider,
)
from app.core.observations.models import Observation
from app.modules.labs.service import LAB, cell_for, lab_codes, lab_observations, panel_order, row_unit
from app.modules.labs.units import unit_decimals

SERIES_POINTS = 8

PANEL_TARGETS: dict[str, tuple[Assignment, ...]] = {
    "leber": (area_assignment("liver"), area_assignment("gallbladder")),
    "niere": (area_assignment("kidney"),),
    "pankreas": (area_assignment("pancreas"),),
    "herz": (area_assignment("heart"),),
    "schilddruese": (area_assignment("thyroid"),),
    "lipide": (Assignment(None, system="cardiovascular"),),
    "blutbild": (Assignment(None, system="blood"),),
    "differential": (Assignment(None, system="blood"),),
    "gerinnung": (Assignment(None, system="blood"),),
    "eisen": (Assignment(None, system="blood"),),
    "glukose": (Assignment(None, system="endocrine"),),
    "hormone": (Assignment(None, system="endocrine"),),
    "urin": (Assignment(None, system="urinary"),),
    "entzuendung": (Assignment(None, system="immune"),),
    "immunologie": (Assignment(None, system="immune"),),
}


def _load(session: Session, person_id: str, panels: Sequence[str], lang: str) -> list[BodyMeasurementGroup]:
    wanted = {code: info for code, info in lab_codes(session).items() if info.panel in panels}
    if not wanted:
        return []
    by_code = defaultdict(list)
    for obs in lab_observations(session, person_id, codes=wanted):  # verified values only, oldest first
        by_code[obs.code].append(obs)

    groups = []
    for panel in sorted(set(panels), key=panel_order):
        items = []
        for info in sorted((i for i in wanted.values() if i.panel == panel), key=lambda i: (i.sort_order, i.id)):
            observations = by_code.get(info.id)
            if not observations:
                continue
            # same unit handling as the lab matrix: converted into the row unit where possible, raw stays untouched
            unit = row_unit(info, "conventional", observations[-1].unit)
            cells = [cell_for(obs, info, unit) for obs in observations]
            last = cells[-1]
            points = [
                BodyMeasurementPoint(at=obs.effective_at, value=cell.value_num)
                for obs, cell in zip(observations, cells, strict=True)
                if cell.value_num is not None and cell.unit == last.unit
            ]
            items.append(
                BodyMeasurement(
                    code=info.id,
                    name=info.name(lang),
                    value=last.value_num,
                    comparator=last.comparator,
                    value_text=last.value_text,
                    unit=last.unit,
                    decimals=unit_decimals(info, last.unit),
                    at=observations[-1].effective_at,
                    precision="date",
                    ref_low=last.ref_low,
                    ref_high=last.ref_high,
                    ref_text=last.ref_text,
                    ref_comparator=last.ref_comparator,
                    out=last.out,
                    url=f"/labs/{info.id}",
                    series=points[-SERIES_POINTS:],
                )
            )
        if items:
            groups.append(BodyMeasurementGroup(id=f"labs:{panel}", module="labs", key=panel, url="/labs", items=items))
    return groups


def _counts(session: Session, person_id: str) -> dict[str, int]:
    """Per panel: how many of its values have at least one verified result."""
    codes = {code: info.panel for code, info in lab_codes(session).items() if info.panel in PANEL_TARGETS}
    measured = session.scalars(
        select(Observation.code)
        .where(
            Observation.person_id == person_id,
            Observation.category == LAB,
            Observation.verified_at.is_not(None),
            Observation.code.in_(codes),
        )
        .distinct()
    )
    return dict(Counter(codes[code] for code in measured if code in codes))


lab_body_measurements = BodyMeasurementProvider(module="labs", targets=PANEL_TARGETS, load=_load, counts=_counts)
