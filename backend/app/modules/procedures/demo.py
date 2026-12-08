"""Demo data for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data."""

from __future__ import annotations

import datetime
from datetime import timedelta

from sqlalchemy.orm import Session

from app.modules.procedures.models import Procedure


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional examinations for the demo family. Does not commit."""
    rows: list[Procedure] = []

    def add(person_key: str, **fields: object) -> None:
        person_id = persons.get(person_key)
        if person_id is not None:
            rows.append(Procedure(person_id=person_id, origin="manual", **fields))

    add(
        "mara",
        kind="mri",
        title="MRT Schädel nativ",
        body_region="Kopf",
        performed_on=today - timedelta(days=240),
        provider_text="Radiologie am Fluss (fiktiv)",
        indication="Kopfschmerzen, Ausschluss einer Raumforderung",
        findings_summary=(
            "Altersentsprechender Befund des Neurokraniums ohne Nachweis einer Raumforderung.\n"
            "Keine Diffusionsstörung. Freie Nasennebenhöhlen."
        ),
    )
    add(
        "mara",
        kind="function_test",
        title="Lungenfunktionsprüfung (Spirometrie)",
        performed_on=today - timedelta(days=200),
        provider_text="Lungenpraxis Beispielstadt (fiktiv)",
    )
    add(
        "jonas",
        kind="xray",
        title="Röntgen Thorax in zwei Ebenen",
        body_region="Brustkorb",
        performed_on=today - timedelta(days=500),
        provider_text="Radiologie am Fluss (fiktiv)",
        findings_summary="Kein Nachweis von Infiltraten. Herz normal groß.",
    )
    add(
        "jonas",
        kind="function_test",
        title="Langzeit-Blutdruckmessung (24 h)",
        performed_on=today - timedelta(days=95),
        provider_text="Hausarztpraxis Beispielstadt (fiktiv)",
    )
    add(
        "lina",
        kind="ultrasound",
        title="Ultraschall Abdomen",
        body_region="Bauch",
        performed_on=today - timedelta(days=330),
        provider_text="Kinderarztpraxis Sonnenschein (fiktiv)",
        findings_summary="Unauffällige Darstellung der Oberbauchorgane und Nieren beidseits.",
    )
    session.add_all(rows)
    session.flush()
