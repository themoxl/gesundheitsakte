"""Fictional demo Hausapotheke of "Familie Beispiel" (``app seed-demo``, agent H). Never real health data.

Household packages (no person) plus packages linked to the demo medications (when the medications demo ran
before - plugin order: medications < pharmacy). Dates are relative to ``today`` so expiry states and the
Reichweite look live. Does not commit; missing person keys are skipped.
"""

from __future__ import annotations

import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.medcommon.expiry import add_months, last_day_of_month
from app.modules.medcommon.models import MedicationSupply
from app.modules.pharmacy.models import PharmacyItem
from app.modules.pharmacy.service import sync_stock


def _month_end(day: datetime.date) -> datetime.date:
    return last_day_of_month(day.year, day.month)


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    def add(**fields: object) -> PharmacyItem:
        item = PharmacyItem(status="in_stock", source="manual", **fields)
        session.add(item)
        return item

    # household (person_id NULL)
    add(
        name="Ibuprofen Beispiel",
        strength="400 mg",
        form="Filmtabletten",
        quantity=20,
        remaining=12,
        unit="Stück",
        expiry=_month_end(add_months(today, 2)),
        expiry_precision="month",
        location="Bad, Spiegelschrank",
        opened_at=today - datetime.timedelta(days=90),
        batch="DEMO-B12",
    )
    add(
        name="Paracetamol Saft Beispiel",
        strength="40 mg/ml",
        form="Saft",
        quantity=100,
        remaining=40,
        unit="ml",
        expiry=today - datetime.timedelta(days=20),
        expiry_precision="day",
        location="Küche, oberes Fach",
        opened_at=today - datetime.timedelta(days=200),
        use_within_days=180,
    )
    add(
        name="Nasenspray Beispiel",
        strength="0,05 %",
        form="Nasenspray",
        quantity=10,
        unit="ml",
        expiry=_month_end(add_months(today, 14)),
        expiry_precision="month",
        location="Bad, Spiegelschrank",
        opened_at=today - datetime.timedelta(days=20),
        use_within_days=28,
    )
    add(
        name="Wundsalbe Beispiel",
        form="Salbe",
        quantity=50,
        unit="g",
        expiry=_month_end(add_months(today, 20)),
        expiry_precision="month",
        location="Bad, Spiegelschrank",
    )

    supplies = {
        (s.person_id, s.name): s.medication_id
        for s in session.scalars(select(MedicationSupply).where(MedicationSupply.person_id.in_(list(persons.values()))))
    }

    def linked(person_key: str, name: str) -> str | None:
        person_id = persons.get(person_key)
        return supplies.get((person_id, name)) if person_id else None

    if jonas := persons.get("jonas"):
        ram = linked("jonas", "Ramipril Beispiel")
        add(
            person_id=jonas,
            name="Ramipril Beispiel",
            strength="5 mg",
            form="Tabletten",
            quantity=20,
            remaining=12,
            remaining_counted_on=today - datetime.timedelta(days=2),
            unit="Stück",
            medication_id=ram,
            expiry=_month_end(add_months(today, 18)),
            expiry_precision="month",
            location="Küche, Medikamentenbox",
            opened_at=today - datetime.timedelta(days=10),
            batch="DEMO-R5",
        )
        add(
            person_id=jonas,
            name="Atorvastatin Beispiel",
            strength="20 mg",
            form="Filmtabletten",
            quantity=100,
            remaining=70,
            remaining_counted_on=today - datetime.timedelta(days=5),
            unit="Tabletten",
            medication_id=linked("jonas", "Atorvastatin Beispiel"),
            expiry=_month_end(add_months(today, 24)),
            expiry_precision="month",
            location="Küche, Medikamentenbox",
            opened_at=today - datetime.timedelta(days=30),
        )
    if mara := persons.get("mara"):
        add(
            person_id=mara,
            name="L-Thyroxin Beispiel",
            strength="50 µg",
            form="Tabletten",
            quantity=100,
            remaining=40,
            remaining_counted_on=today - datetime.timedelta(days=1),
            unit="Stück",
            medication_id=linked("mara", "L-Thyroxin Beispiel"),
            expiry=_month_end(add_months(today, 1)),
            expiry_precision="month",
            location="Schlafzimmer",
            opened_at=today - datetime.timedelta(days=60),
        )
    if paul := persons.get("paul"):
        add(
            person_id=paul,
            name="Vitamin D Beispiel",
            strength="500 I.E.",
            form="Tabletten",
            quantity=90,
            remaining=55,
            remaining_counted_on=today,
            unit="Stück",
            medication_id=linked("paul", "Vitamin D Beispiel"),
            expiry=_month_end(add_months(today, 10)),
            expiry_precision="month",
            location="Küche, oberes Fach",
            opened_at=today - datetime.timedelta(days=35),
        )
    session.flush()
    sync_stock(session, supplies.values(), today)
    session.flush()
