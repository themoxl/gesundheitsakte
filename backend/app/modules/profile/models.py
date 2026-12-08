"""Tables of the profile module (Persönliche Übersicht).

Base data (name, birth date, sex for reference values, blood group, emergency contacts) stays in the core
``person`` row and is edited through the persons API - nothing is duplicated here. This module adds what the
person row does not have:

* ``profile_insurance``   health insurances and cards (Krankenkasse, Zusatzversicherung, Beihilfe ...)
* ``profile_care_member`` the person's care team: links to shared core providers with a role (Hausarzt ...)
* ``profile_pass``        passports and documents and where they are kept ("wo liegt was")

Card photos and scans are core links to documents (``profile_insurance --card_front|card_back--> document``,
``profile_pass --scan--> document``); nothing is stored twice.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.providers.models import Provider
from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

INSURANCE_KINDS = ("gkv", "pkv", "zusatz", "pflege", "beihilfe", "reise", "other")
CARE_ROLES = (
    "hausarzt",
    "zahnarzt",
    "facharzt",
    "augenarzt",
    "frauenarzt",
    "kinderarzt",
    "psychotherapeut",
    "physiotherapie",
    "apotheke",
    "klinik",
    "other",
)
PASS_KINDS = (
    "impfpass",
    "allergiepass",
    "organspendeausweis",
    "implantatpass",
    "roentgenpass",
    "blutspendeausweis",
    "mutterpass",
    "patientenverfuegung",
    "vorsorgevollmacht",
    "medikationsplan",
    "brillenpass",
    "other",
)


class ProfileInsurance(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """An insurance and its card, as printed. Numbers are stored verbatim and never sent to any AI path."""

    __tablename__ = "profile_insurance"

    kind: Mapped[str] = mapped_column(String(16), default="gkv")  # see INSURANCE_KINDS
    company: Mapped[str] = mapped_column(String(200))  # Krankenkasse / Versicherer
    member_number: Mapped[str | None] = mapped_column(String(64))  # Versichertennummer (KVNR)
    card_number: Mapped[str | None] = mapped_column(String(64))  # Kennnummer der Karte
    ik_number: Mapped[str | None] = mapped_column(String(32))  # Institutionskennzeichen
    tariff: Mapped[str | None] = mapped_column(String(200))
    insured_status: Mapped[str | None] = mapped_column(String(120))  # Mitglied, familienversichert ...
    valid_from: Mapped[date | None]
    valid_until: Mapped[date | None]
    phone: Mapped[str | None] = mapped_column(String(64))
    website: Mapped[str | None] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(default=False)  # at most one per person (enforced by the service)


class ProfileCareMember(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A provider of the person's care team. Providers are shared core rows; deleting one removes the entry."""

    __tablename__ = "profile_care_member"
    __table_args__ = (UniqueConstraint("person_id", "provider_id", "role"),)

    provider_id: Mapped[str] = mapped_column(String(32), ForeignKey("provider.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(24), default="other")  # see CARE_ROLES
    note: Mapped[str | None] = mapped_column(Text)
    since: Mapped[str | None] = mapped_column(String(10))  # partial date YYYY[-MM[-DD]]

    provider: Mapped[Provider] = relationship()


class ProfilePass(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A passport / card / directive and where it is kept. A scan is a core link (relation ``scan``)."""

    __tablename__ = "profile_pass"

    kind: Mapped[str] = mapped_column(String(32), default="other")  # see PASS_KINDS
    label: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(300))  # "Ordner Wichtige Papiere", "Portemonnaie"
    note: Mapped[str | None] = mapped_column(Text)
