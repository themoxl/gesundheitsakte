"""Fictional demo data for "Familie Beispiel" (discovered by ``app seed-demo``, agent H).

* ``jonas``: about four months of blood pressure (morning and evening, some days skipped), older part as a
  table import, recent part entered by hand
* ``mara``: weekly body weight for half a year and one height measurement
* ``lina``: height and weight a few times a year

All values are invented, deterministic (fixed random seed) and relative to ``today``. Never commits.
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.core.observations.models import ObservationCode
from app.i18n import DISPLAY_TZ
from app.modules.vitals.models import VitalsImport
from app.modules.vitals.service import record_measurement
from app.modules.vitals.types import VITAL_TYPES


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=DISPLAY_TZ)


def _has_codes(session: Session, *codes: str) -> bool:
    return all(session.get(ObservationCode, code) is not None for code in codes)


def _blood_pressure(session: Session, person_id: str, today: date) -> None:
    rng = random.Random(1981)
    bp = VITAL_TYPES["bp"]
    record = VitalsImport(
        person_id=person_id,
        kind="table",
        filename="Blutdruck-Tagebuch (Beispiel).xlsx",
        file_format="xlsx",
        layout="diary",
        status="done",
    )
    session.add(record)
    session.flush()
    created = 0
    for days_ago in range(120, 0, -1):
        day = today - timedelta(days=days_ago)
        if rng.random() < 0.12:
            continue  # skipped day
        drift = 4 * math.sin(days_ago / 17)
        for slot, hour in (("morning", 7), ("evening", 21)):
            if slot == "evening" and rng.random() < 0.2:
                continue
            base = 134 if slot == "morning" else 128
            values: dict[str, float | None] = {
                "systolic": round(base + drift + rng.gauss(0, 5)),
                "diastolic": round(84 + drift / 2 + rng.gauss(0, 3.5)),
                "pulse": round(66 + rng.gauss(0, 5)),
            }
            imported = days_ago > 30
            outcome = record_measurement(
                session,
                person_id=person_id,
                vtype=bp,
                at=_at(day, hour, rng.randint(0, 40)),
                values=values,
                source="csv" if imported else "manual",
                device="Oberarm-Messgerät (Beispiel)",
                note="nach dem Joggen" if rng.random() < 0.03 else None,
                context={"import_id": record.id, "slot": slot} if imported else None,
            )
            created += 1 if imported and outcome.status == "created" else 0
    record.created_count = created


def _weight(session: Session, person_id: str, today: date) -> None:
    rng = random.Random(1984)
    weight = VITAL_TYPES["weight"]
    for weeks_ago in range(26, -1, -1):
        day = today - timedelta(weeks=weeks_ago, days=rng.randint(0, 1))
        value = round(68.5 - weeks_ago * -0.04 + 0.6 * math.sin(weeks_ago / 3) + rng.gauss(0, 0.25), 1)
        record_measurement(
            session,
            person_id=person_id,
            vtype=weight,
            at=_at(day, 7, 10),
            values={"value": value},
            source="manual",
            device="Personenwaage (Beispiel)",
        )
    record_measurement(
        session,
        person_id=person_id,
        vtype=VITAL_TYPES["height"],
        at=_at(today - timedelta(days=200), 9, 0),
        values={"value": 168.0},
        source="manual",
    )


def _child_growth(session: Session, person_id: str, today: date) -> None:
    for index, months_ago in enumerate((18, 12, 6, 1)):
        day = today - timedelta(days=months_ago * 30)
        record_measurement(
            session,
            person_id=person_id,
            vtype=VITAL_TYPES["height"],
            at=_at(day, 16, 0),
            values={"value": 128.0 + index * 2.6},
            source="manual",
            note="beim Kinderarzt (Beispiel)" if index == 2 else None,
        )
        record_measurement(
            session,
            person_id=person_id,
            vtype=VITAL_TYPES["weight"],
            at=_at(day, 16, 0),
            values={"value": round(26.0 + index * 1.4, 1)},
            source="manual",
        )


def seed_demo(session: Session, persons: dict[str, str], today: date) -> None:
    """Create fictional vitals demo data. Does not commit; skips missing persons or catalog codes."""
    if "jonas" in persons and _has_codes(session, "bp_systolic", "bp_diastolic", "heart_rate"):
        _blood_pressure(session, persons["jonas"], today)
    if "mara" in persons and _has_codes(session, "body_weight", "body_height"):
        _weight(session, persons["mara"], today)
    if "lina" in persons and _has_codes(session, "body_weight", "body_height"):
        _child_growth(session, persons["lina"], today)
    session.flush()
