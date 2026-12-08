"""The fictional demo family "Familie Beispiel" and their providers in "Musterstadt".

Module seeders (``seed_demo(session, persons, today)``) receive ``persons`` = ``{key: person_id}`` with the
keys below. The same data is printed on the generated documents (``demo/generate/demogen/common.py``);
a test checks that ``demo/manifest.json`` agrees with this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

DEMO_LABEL = "DEMO – fiktive Daten"


@dataclass(frozen=True)
class DemoPerson:
    key: str
    display_name: str
    slug: str
    birth_date: date
    sex_for_reference: str
    color: str
    blood_group: str | None = None
    emergency_contacts: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class DemoProvider:
    key: str
    name: str
    kind: str  # praxis | klinik | labor | radiologie | apotheke | sonstige
    specialty: str
    address: str
    phone: str = "0000 123456"
    notes: str = "Fiktive Einrichtung (Demo)"


def _contact(name: str, relation: str) -> dict[str, Any]:
    return {"name": name, "relation": relation, "phone": "0000 654321 (fiktiv)"}


FAMILY: tuple[DemoPerson, ...] = (
    DemoPerson(
        "mara",
        "Mara Beispiel",
        "mara-beispiel",
        date(1984, 5, 14),
        "female",
        "person-1",
        "A+",
        [_contact("Jonas Beispiel", "Ehemann")],
    ),
    DemoPerson(
        "jonas",
        "Jonas Beispiel",
        "jonas-beispiel",
        date(1981, 9, 2),
        "male",
        "person-2",
        "0+",
        [_contact("Mara Beispiel", "Ehefrau")],
    ),
    DemoPerson(
        "lina",
        "Lina Beispiel",
        "lina-beispiel",
        date(2016, 3, 21),
        "female",
        "person-3",
        None,
        [_contact("Mara Beispiel", "Mutter"), _contact("Jonas Beispiel", "Vater")],
    ),
    DemoPerson(
        "paul",
        "Paul Beispiel",
        "paul-beispiel",
        date(2023, 11, 8),
        "male",
        "person-4",
        None,
        [_contact("Mara Beispiel", "Mutter"), _contact("Jonas Beispiel", "Vater")],
    ),
)

PROVIDERS: tuple[DemoProvider, ...] = (
    DemoProvider(
        "hausarzt", "Hausarztpraxis am Lindenplatz", "praxis", "Allgemeinmedizin", "Lindenplatz 3, 12345 Musterstadt"
    ),
    DemoProvider("labor", "MVZ Labor Musterstadt", "labor", "Laboratoriumsmedizin", "Laborweg 7, 12345 Musterstadt"),
    DemoProvider(
        "radiologie", "Radiologie am Stadtpark", "radiologie", "Radiologie", "Parkallee 12, 12345 Musterstadt"
    ),
    DemoProvider(
        "kinderarzt",
        "Kinderarztpraxis Regenbogen",
        "praxis",
        "Kinder- und Jugendmedizin",
        "Regenbogenstraße 5, 12345 Musterstadt",
    ),
    DemoProvider("zahnarzt", "Zahnarztpraxis am Markt", "praxis", "Zahnmedizin", "Marktplatz 2, 12345 Musterstadt"),
    DemoProvider("apotheke", "Apotheke am Rathaus", "apotheke", "Apotheke", "Rathausstraße 1, 12345 Musterstadt"),
)

DEMO_SLUGS = frozenset(p.slug for p in FAMILY)
