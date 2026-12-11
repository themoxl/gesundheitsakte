"""Vital signs in the body view: blood pressure and pulse at the heart, oxygen saturation and breathing at the
lungs. A read-only view over verified measurements; values without a place on the body (weight, temperature ...)
stay in the vitals module only.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.body.catalog import SYSTEM_BY_ID, Assignment, area_assignment
from app.core.body.contract import (
    BodyMeasurement,
    BodyMeasurementGroup,
    BodyMeasurementPoint,
    BodyMeasurementProvider,
)
from app.core.observations.models import Observation, ObservationCode
from app.i18n import DISPLAY_TZ
from app.modules.vitals.providers import display_unit
from app.modules.vitals.service import latest_measurement, series
from app.modules.vitals.types import HEART_RATE, VITAL_TYPES

SERIES_DAYS = 30

# group key (a body system) -> vital types shown there, and where the group belongs on the body
GROUPS: dict[str, tuple[tuple[str, ...], Assignment]] = {
    "cardiovascular": (("bp", "pulse", "resting_pulse"), area_assignment("heart")),
    "respiratory": (("spo2", "respiratory_rate"), area_assignment("lungs")),
}


def _load(session: Session, person_id: str, keys: Sequence[str], lang: str) -> list[BodyMeasurementGroup]:
    since = (datetime.now(DISPLAY_TZ) - timedelta(days=SERIES_DAYS)).date()
    groups = []
    for key in (k for k in GROUPS if k in keys):
        items = []
        for slug in GROUPS[key][0]:
            vtype = VITAL_TYPES[slug]
            latest = latest_measurement(session, person_id, vtype)
            if latest is None:
                continue
            daily, _ = series(session, person_id, vtype, bucket="day", date_from=since)
            by_component = {component.key: component.points for component in daily}
            for component in vtype.components:
                obs = latest.observations.get(component.key)
                # the pulse taken along with a blood-pressure reading is listed under its own type
                if obs is None or (vtype.is_panel and component.code == HEART_RATE):
                    continue
                code = session.get(ObservationCode, component.code)
                names = code.names if code else {}
                items.append(
                    BodyMeasurement(
                        code=component.code,
                        name=names.get(lang) or names.get("de") or component.code,
                        value=obs.value_canonical if obs.value_canonical is not None else obs.value_num,
                        unit=display_unit(obs.unit_canonical or obs.unit),
                        decimals=code.decimals if code else None,
                        at=latest.at,
                        precision="datetime",
                        url=f"/vitals/{slug}",
                        series=[BodyMeasurementPoint(at=p.t, value=p.v) for p in by_component.get(component.key, [])],
                    )
                )
        if items:
            system = SYSTEM_BY_ID[key]
            groups.append(
                BodyMeasurementGroup(
                    id=f"vitals:{key}",
                    module="vitals",
                    key=key,
                    label=system.label_en if lang == "en" else system.label_de,
                    url="/vitals",
                    items=items,
                )
            )
    return groups


def _shown_codes(key: str) -> list[str]:
    """Observation codes a group lists, in order (the pulse of a blood-pressure reading counts once)."""
    codes: list[str] = []
    for slug in GROUPS[key][0]:
        vtype = VITAL_TYPES[slug]
        codes.extend(c.code for c in vtype.components if not (vtype.is_panel and c.code == HEART_RATE))
    return codes


def _counts(session: Session, person_id: str) -> dict[str, int]:
    wanted = {code for key in GROUPS for code in _shown_codes(key)}
    measured = set(
        session.scalars(
            select(Observation.code)
            .where(
                Observation.person_id == person_id,
                Observation.verified_at.is_not(None),
                Observation.code.in_(wanted),
            )
            .distinct()
        )
    )
    return {key: sum(code in measured for code in _shown_codes(key)) for key in GROUPS}


vitals_body_measurements = BodyMeasurementProvider(
    module="vitals",
    targets={key: (target,) for key, (_, target) in GROUPS.items()},
    load=_load,
    counts=_counts,
)
