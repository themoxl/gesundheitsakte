"""API models of the profile module (camelCase JSON). Names carry the ``Profile`` prefix (unique in OpenAPI)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator

from app.modules.profile.dates import PartialDate
from app.schemas import ApiModel

InsuranceKind = Literal["gkv", "pkv", "zusatz", "pflege", "beihilfe", "reise", "other"]
CareRole = Literal[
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
]
PassKind = Literal[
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
]
ExpiryStatus = Literal["expired", "expiring", "valid"]
MemberNumberHint = Literal["format", "checksum"]


def _line(value: object) -> object:
    """Single-line text: collapse whitespace, empty -> None (runs before length checks)."""
    if isinstance(value, str):
        return " ".join(value.split()) or None
    return value


def _text(value: object) -> object:
    """Multi-line text: trim only, empty -> None."""
    if isinstance(value, str):
        return value.strip() or None
    return value


_INSURANCE_LINES = (
    "company",
    "member_number",
    "card_number",
    "ik_number",
    "tariff",
    "insured_status",
    "phone",
    "website",
)


class ProfileInsuranceCreate(ApiModel):
    person_id: str
    kind: InsuranceKind = "gkv"
    company: str = Field(min_length=1, max_length=200, description="Krankenkasse / Versicherer")
    member_number: str | None = Field(default=None, max_length=64, description="Versichertennummer, stored verbatim")
    card_number: str | None = Field(default=None, max_length=64, description="Kennnummer der Karte")
    ik_number: str | None = Field(default=None, max_length=32, description="Institutionskennzeichen")
    tariff: str | None = Field(default=None, max_length=200)
    insured_status: str | None = Field(default=None, max_length=120, description="e.g. Mitglied, familienversichert")
    valid_from: date | None = None
    valid_until: date | None = None
    phone: str | None = Field(default=None, max_length=64)
    website: str | None = Field(default=None, max_length=300)
    note: str | None = None
    is_primary: bool = False
    card_front_document_id: str | None = Field(default=None, description="Document of the person: card front")
    card_back_document_id: str | None = Field(default=None, description="Document of the person: card back")

    _l = field_validator(*_INSURANCE_LINES, mode="before")(_line)
    _t = field_validator("note", mode="before")(_text)


class ProfileInsuranceUpdate(ApiModel):
    """All fields optional; only sent fields change. ``null`` clears (``cardFrontDocumentId: null`` unlinks)."""

    kind: InsuranceKind | None = None
    company: str | None = Field(default=None, min_length=1, max_length=200)
    member_number: str | None = Field(default=None, max_length=64)
    card_number: str | None = Field(default=None, max_length=64)
    ik_number: str | None = Field(default=None, max_length=32)
    tariff: str | None = Field(default=None, max_length=200)
    insured_status: str | None = Field(default=None, max_length=120)
    valid_from: date | None = None
    valid_until: date | None = None
    phone: str | None = Field(default=None, max_length=64)
    website: str | None = Field(default=None, max_length=300)
    note: str | None = None
    is_primary: bool | None = None
    card_front_document_id: str | None = None
    card_back_document_id: str | None = None

    _l = field_validator(*_INSURANCE_LINES, mode="before")(_line)
    _t = field_validator("note", mode="before")(_text)


class ProfileDocumentRef(ApiModel):
    """A linked document (card photo, scan) with ready-to-use URLs of the documents core."""

    id: str
    label: str
    mime: str
    file_url: str
    thumb_url: str


class ProfileInsuranceRead(ApiModel):
    id: str
    person_id: str
    kind: InsuranceKind
    company: str
    member_number: str | None
    card_number: str | None
    ik_number: str | None
    tariff: str | None
    insured_status: str | None
    valid_from: date | None
    valid_until: date | None
    phone: str | None
    website: str | None
    note: str | None
    is_primary: bool
    expiry_status: ExpiryStatus | None = Field(default=None, description="expired / expiring (60 days) / valid")
    days_until_expiry: int | None = None
    member_number_hint: MemberNumberHint | None = Field(
        default=None, description="Soft hint only (KVNR format/check digit); the number is never rejected"
    )
    card_front: ProfileDocumentRef | None = None
    card_back: ProfileDocumentRef | None = None
    created_at: datetime
    updated_at: datetime


class ProfileCareMemberCreate(ApiModel):
    person_id: str
    provider_id: str = Field(min_length=1)
    role: CareRole = "other"
    note: str | None = None
    since: PartialDate = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD")

    _t = field_validator("note", mode="before")(_text)


class ProfileCareMemberUpdate(ApiModel):
    provider_id: str | None = Field(default=None, min_length=1)
    role: CareRole | None = None
    note: str | None = None
    since: PartialDate = None

    _t = field_validator("note", mode="before")(_text)


class ProfileProviderInfo(ApiModel):
    """The shared core provider of a care-team entry (edited on the providers page / providers API)."""

    id: str
    name: str
    kind: str
    specialty: str | None
    address: str | None
    phone: str | None
    email: str | None
    website: str | None


class ProfileCareMemberRead(ApiModel):
    id: str
    person_id: str
    provider_id: str
    role: CareRole
    note: str | None
    since: str | None
    provider: ProfileProviderInfo
    created_at: datetime
    updated_at: datetime


class ProfilePassCreate(ApiModel):
    person_id: str
    kind: PassKind = "other"
    label: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300, description="Where it is kept")
    note: str | None = None
    document_id: str | None = Field(default=None, description="Optional scan (document of the person)")

    _l = field_validator("label", "location", mode="before")(_line)
    _t = field_validator("note", mode="before")(_text)


class ProfilePassUpdate(ApiModel):
    kind: PassKind | None = None
    label: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    note: str | None = None
    document_id: str | None = None

    _l = field_validator("label", "location", mode="before")(_line)
    _t = field_validator("note", mode="before")(_text)


class ProfilePassRead(ApiModel):
    id: str
    person_id: str
    kind: PassKind
    label: str | None
    location: str | None
    note: str | None
    document: ProfileDocumentRef | None = None
    created_at: datetime
    updated_at: datetime
