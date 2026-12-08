"""Emergency profile (Notfalldaten) per person.

Blood group and emergency contacts live in the core ``person`` row (persons core shows them in every
summary); this table holds what the person row does not have: where the blood group is recorded, organ
donation as written on the card, implants, directives and notes.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

ORGAN_DONATION = ("yes", "yes_except", "yes_only", "no", "person_decides", "not_documented")


class EmergencyProfile(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "emergency_profile"
    __table_args__ = (UniqueConstraint("person_id"),)

    blood_group_source: Mapped[str | None] = mapped_column(String(200))  # "Blutspendeausweis 2019"
    organ_donation: Mapped[str | None] = mapped_column(String(32))  # see ORGAN_DONATION
    organ_donation_detail: Mapped[str | None] = mapped_column(String(300))  # exceptions / only / deciding person
    organ_donation_location: Mapped[str | None] = mapped_column(String(200))  # "Ausweis im Portemonnaie"
    implants: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    directives: Mapped[str | None] = mapped_column(Text)  # Patientenverfügung / Vorsorgevollmacht: where
    notes: Mapped[str | None] = mapped_column(Text)
