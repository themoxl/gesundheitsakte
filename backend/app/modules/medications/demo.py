"""Fictional demo medications of "Familie Beispiel" (``app seed-demo``, agent H). Never real health data.

All names are generic substance names with fictional schedules; dates are relative to ``today``. Does not
commit; missing person keys are skipped. The PZNs are synthetic (valid check digit, not real products).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.medcommon.codes import pzn_check_digit
from app.modules.medcommon.pzn import upsert_pzn
from app.modules.medications.models import Medication
from app.modules.medications.schemas import ScheduleInput
from app.modules.medications.service import set_schedule, sync_supply


def synthetic_pzn(seed: int) -> str:
    """8-digit PZN with a valid check digit from the synthetic range ``099…`` (for demos and tests)."""
    base = f"099{seed:04d}"
    while pzn_check_digit(base) is None:
        seed += 1
        base = f"099{seed:04d}"
    return base + str(pzn_check_digit(base))


@dataclass(frozen=True)
class DemoMed:
    key: str
    name: str
    strength: str
    form: str
    ingredient: str
    reason: str | None
    schedule: tuple[str, str, str, str] | None
    unit: str = "Stück"
    as_needed: bool = False
    since_days: int = 200
    pzn_seed: int | None = None
    changed_days: int | None = None  # schedule changed N days ago (history)
    previous: tuple[str, str, str, str] | None = None


DEMO: dict[str, list[DemoMed]] = {
    "mara": [
        DemoMed(
            "mara-l",
            "L-Thyroxin Beispiel",
            "50 µg",
            "Tabletten",
            "Levothyroxin-Natrium",
            "Schilddrüse",
            ("1", "0", "0", "0"),
            since_days=900,
            pzn_seed=11,
        ),
        DemoMed(
            "mara-ibu",
            "Ibuprofen Beispiel",
            "400 mg",
            "Filmtabletten",
            "Ibuprofen",
            "Kopfschmerzen",
            None,
            as_needed=True,
            since_days=400,
            pzn_seed=12,
        ),
    ],
    "jonas": [
        DemoMed(
            "jonas-ram",
            "Ramipril Beispiel",
            "5 mg",
            "Tabletten",
            "Ramipril",
            "Blutdruck",
            ("1", "0", "0", "0"),
            since_days=700,
            pzn_seed=21,
            changed_days=60,
            previous=("1/2", "0", "0", "0"),
        ),
        DemoMed(
            "jonas-ato",
            "Atorvastatin Beispiel",
            "20 mg",
            "Filmtabletten",
            "Atorvastatin",
            "Blutfette",
            ("0", "0", "1", "0"),
            since_days=500,
            pzn_seed=22,
        ),
    ],
    "lina": [
        DemoMed(
            "lina-sal",
            "Salbutamol Beispiel",
            "100 µg/Hub",
            "Dosieraerosol",
            "Salbutamol",
            "laut Kinderarzt",
            None,
            unit="Hub",
            as_needed=True,
            since_days=300,
            pzn_seed=31,
        ),
    ],
    "paul": [
        DemoMed(
            "paul-vitd",
            "Vitamin D Beispiel",
            "500 I.E.",
            "Tabletten",
            "Colecalciferol",
            "Vorbeugung",
            ("1", "0", "0", "0"),
            since_days=380,
            pzn_seed=41,
        ),
    ],
}


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create the fictional medications (with schedule history and supply rows). Does not commit."""
    for key, meds in DEMO.items():
        person_id = persons.get(key)
        if not person_id:
            continue
        for order, demo in enumerate(meds):
            start = today - datetime.timedelta(days=demo.since_days)
            pzn = synthetic_pzn(demo.pzn_seed) if demo.pzn_seed is not None else None
            medication = Medication(
                person_id=person_id,
                name=demo.name,
                ingredients=[{"name": demo.ingredient, "strength": demo.strength}],
                strength=demo.strength,
                form=demo.form,
                pzn=pzn,
                reason=demo.reason,
                prescriber_name="Hausarztpraxis am Musterplatz" if key in ("mara", "jonas") else "Kinderarztpraxis",
                start_date=start,
                status="active",
                as_needed=demo.as_needed,
                source="manual",
                sort_order=order,
            )
            session.add(medication)
            session.flush()
            if demo.previous is not None and demo.changed_days is not None:
                morning, midday, evening, night = demo.previous
                set_schedule(
                    session,
                    medication,
                    ScheduleInput(morning=morning, midday=midday, evening=evening, night=night, unit=demo.unit),
                    default_from=start,
                )
                start = today - datetime.timedelta(days=demo.changed_days)
            if demo.schedule is not None:
                morning, midday, evening, night = demo.schedule
                set_schedule(
                    session,
                    medication,
                    ScheduleInput(
                        morning=morning, midday=midday, evening=evening, night=night, unit=demo.unit, valid_from=start
                    ),
                )
            sync_supply(session, medication)
            if pzn:
                upsert_pzn(
                    session,
                    pzn,
                    source="manual",
                    overwrite=False,
                    name=demo.name,
                    strength=demo.strength,
                    form=demo.form,
                    pack_size=100 if demo.unit == "Stück" else 200,
                    pack_unit=demo.unit,
                )
    session.flush()
