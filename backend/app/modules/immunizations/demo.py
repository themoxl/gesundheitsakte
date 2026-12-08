"""Demo Impfbuch for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data.

Adults' dates are relative to ``today`` (so the Td reminder looks live); children's dates follow their
(fictional) birth dates like a real vaccination schedule.
"""

from __future__ import annotations

import datetime

from dateutil.relativedelta import relativedelta
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.modules.immunizations.catalog import current_catalog
from app.modules.immunizations.models import Immunization

DEFAULT_BIRTH = {
    "mara": datetime.date(1984, 5, 14),
    "jonas": datetime.date(1981, 9, 2),
    "lina": datetime.date(2016, 3, 21),
    "paul": datetime.date(2023, 11, 8),
}
PEDIATRICS = "Kinderarztpraxis Sonnenschein (fiktiv)"
GP = "Hausarztpraxis Beispielstadt (fiktiv)"

# Fallback targets when no catalog is loaded (ids as in catalog/immunizations/stiko.yaml)
FALLBACK_TARGETS = {
    "Boostrix": ["tetanus", "diphtheria", "pertussis"],
    "Td-pur": ["tetanus", "diphtheria"],
    "Repevax": ["tetanus", "diphtheria", "pertussis", "polio"],
    "FSME-IMMUN": ["tbe"],
    "Influsplit Tetra": ["influenza"],
    "Twinrix": ["hepatitis_a", "hepatitis_b"],
    "Comirnaty": ["covid19"],
    "Infanrix hexa": ["tetanus", "diphtheria", "pertussis", "polio", "hib", "hepatitis_b"],
    "Hexyon": ["tetanus", "diphtheria", "pertussis", "polio", "hib", "hepatitis_b"],
    "Priorix-Tetra": ["measles", "mumps", "rubella", "varicella"],
    "Prevenar 13": ["pneumococcal"],
    "Rotarix": ["rotavirus"],
    "Bexsero": ["meningococcal_b"],
    "NeisVac-C": ["meningococcal_c"],
}


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional vaccinations for the demo family. Does not commit."""
    catalog = current_catalog()
    counter = 0

    def add(person_key: str, day: datetime.date, vaccine: str, dose: int | None = None, provider: str = GP) -> None:
        nonlocal counter
        person_id = persons.get(person_key)
        if person_id is None or day > today:
            return
        counter += 1
        product = catalog.match_product(vaccine) if catalog.loaded else None
        session.add(
            Immunization(
                person_id=person_id,
                administered_on=day,
                vaccine_name=vaccine,
                product_id=product.id if product else None,
                targets=list(product.targets) if product else FALLBACK_TARGETS.get(vaccine, []),
                batch=f"DEMO{counter:03d}X",
                dose_number=dose,
                provider_text=provider,
                origin="manual",
            )
        )

    def birth(key: str) -> datetime.date:
        person = session.get(Person, persons[key]) if key in persons else None
        return (person.birth_date if person and person.birth_date else None) or DEFAULT_BIRTH[key]

    if "mara" in persons:
        add("mara", today - relativedelta(years=11, months=2), "Boostrix")
        add("mara", today - relativedelta(years=3, months=5), "FSME-IMMUN", 1)
        add("mara", today - relativedelta(years=3, months=4), "FSME-IMMUN", 2)
        add("mara", today - relativedelta(years=2, months=8), "FSME-IMMUN", 3)
    if "jonas" in persons:
        add("jonas", today - relativedelta(years=8, months=1), "Td-pur")
        add("jonas", today - relativedelta(years=6), "Twinrix", 1)
        add("jonas", today - relativedelta(years=6, months=-1), "Twinrix", 2)
        add("jonas", today - relativedelta(months=13), "Influsplit Tetra")
    if "lina" in persons:
        b = birth("lina")
        for dose, months in enumerate((2, 4, 11), start=1):
            add("lina", b + relativedelta(months=months), "Infanrix hexa", dose, PEDIATRICS)
            add("lina", b + relativedelta(months=months, days=1), "Prevenar 13", dose, PEDIATRICS)
        add("lina", b + relativedelta(months=11, days=14), "Priorix-Tetra", 1, PEDIATRICS)
        add("lina", b + relativedelta(months=15), "Priorix-Tetra", 2, PEDIATRICS)
        add("lina", b + relativedelta(months=12), "NeisVac-C", 1, PEDIATRICS)
        add("lina", b + relativedelta(years=5, months=8), "Repevax", None, PEDIATRICS)
    if "paul" in persons:
        b = birth("paul")
        for dose, months in enumerate((2, 4, 11), start=1):
            add("paul", b + relativedelta(months=months), "Hexyon", dose, PEDIATRICS)
            add("paul", b + relativedelta(months=months, days=1), "Prevenar 13", dose, PEDIATRICS)
        add("paul", b + relativedelta(months=2), "Rotarix", 1, PEDIATRICS)
        add("paul", b + relativedelta(months=3), "Rotarix", 2, PEDIATRICS)
        add("paul", b + relativedelta(months=11, days=14), "Priorix-Tetra", 1, PEDIATRICS)
        add("paul", b + relativedelta(months=15), "Priorix-Tetra", 2, PEDIATRICS)
        add("paul", b + relativedelta(months=12), "Bexsero", 1, PEDIATRICS)
    session.flush()
