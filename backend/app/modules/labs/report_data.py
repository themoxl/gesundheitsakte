"""Deterministic, person-scoped input selection for a longitudinal lab report.

Only confirmed lab observations are considered. For a large dataset, round
robin sampling first represents each parameter's latest measurement, then its
earliest measurement, one reference deviation (when present) and intermediate
points spread through the recorded series. No new clinical calculations.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.observations.models import Observation
from app.core.thea.facts import MAX_LAB_REPORT_FACTS
from app.modules.labs.schemas import LabReportScope
from app.modules.labs.service import lab_observations, local_day, out_flag
from app.text import normalize_key

REPORT_OBSERVATION_LIMIT = MAX_LAB_REPORT_FACTS - 1


def parameter_key(obs: Observation) -> str:
    """Same grouping as the matrix, including unmapped lab measurements."""
    return obs.code or f"raw:{normalize_key(obs.raw_name or '?')}"


def _prioritized_indices(values: list[Observation]) -> Iterator[int]:
    # Latest, earliest, most recent known deviation (not an assessment of
    # urgency), then recursively split the chronological sequence to cover
    # different points in time before densely sampling any one segment.
    seen: set[int] = set()
    latest = len(values) - 1
    deviating = next((i for i in range(latest, -1, -1) if out_flag(values[i]) is not None), None)
    for candidate in (latest, 0, deviating):
        if candidate is not None and candidate not in seen:
            seen.add(candidate)
            yield candidate

    intervals: deque[tuple[int, int]] = deque([(0, latest)])
    while intervals:
        left, right = intervals.popleft()
        if right - left < 2:
            continue
        middle = (left + right) // 2
        if middle not in seen:
            seen.add(middle)
            yield middle
        intervals.extend(((left, middle), (middle, right)))


def sample_observations(values: list[Observation], limit: int = REPORT_OBSERVATION_LIMIT) -> list[Observation]:
    """Keep every value if it fits. Otherwise sample all groups fairly.

    Input is returned by ``lab_observations`` in stable chronological order.
    With more parameters than the budget, those with newer data come first;
    the coverage summary tells the user exactly how many are missing.
    """
    if len(values) <= limit:
        return values
    by_parameter: dict[str, list[Observation]] = defaultdict(list)
    for value in values:
        by_parameter[parameter_key(value)].append(value)
    groups = sorted(
        by_parameter.values(), key=lambda points: (points[-1].effective_at, parameter_key(points[-1])), reverse=True
    )
    queue = deque((points, _prioritized_indices(points)) for points in groups)
    included: set[str] = set()
    while queue and len(included) < limit:
        points, order = queue.popleft()
        index = next(order, None)
        if index is None:
            continue
        included.add(points[index].id)
        queue.append((points, order))
    return [value for value in values if value.id in included]


@dataclass(frozen=True)
class LabReportDataset:
    observations: list[Observation]
    scope: LabReportScope


def report_dataset(
    session: Session,
    person_id: str,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    codes: Iterable[str] | None = None,
) -> LabReportDataset:
    # Verified lab observations only; never other patients, other medical
    # record categories, or pending (unconfirmed) extraction results.
    values = lab_observations(session, person_id, verified=True, codes=codes, date_from=date_from, date_to=date_to)
    selected = sample_observations(values)
    dates = {local_day(value.effective_at) for value in values}
    return LabReportDataset(
        observations=selected,
        scope=LabReportScope.model_validate(
            {
                "total": len(values),
                "included": len(selected),
                "omitted": len(values) - len(selected),
                "parameters": len({parameter_key(value) for value in values}),
                "includedParameters": len({parameter_key(value) for value in selected}),
                "dates": len(dates),
                "includedDates": len({local_day(value.effective_at) for value in selected}),
                "from": min(dates) if dates else None,
                "to": max(dates) if dates else None,
            }
        ),
    )
