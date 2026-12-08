"""Read-model helpers shared by the API and the providers of the profile module. Services never commit."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.core.documents.models import Document
from app.core.links.api import create_link
from app.core.links.models import Link
from app.modules.profile.models import (
    CARE_ROLES,
    INSURANCE_KINDS,
    PASS_KINDS,
    ProfileCareMember,
    ProfileInsurance,
    ProfilePass,
)
from app.modules.profile.schemas import (
    ExpiryStatus,
    MemberNumberHint,
    ProfileCareMemberRead,
    ProfileDocumentRef,
    ProfileInsuranceRead,
    ProfilePassRead,
)

INSURANCE_ENTITY = "profile_insurance"
CARE_ENTITY = "profile_care_member"
PASSPORT_ENTITY = "profile_pass"
CARD_FRONT = "card_front"
CARD_BACK = "card_back"
SCAN = "scan"
DOCUMENTS_API = "/api/v1/documents"
EXPIRY_WARNING_DAYS = 60  # administrative reminder for the card, not a medical threshold
FAMILY_DOCTOR_ROLES = ("hausarzt", "kinderarzt")  # children: the paediatrician is the family doctor

_KVNR = re.compile(r"^[A-Z]\d{9}$")


# --- soft checks ---------------------------------------------------------------------------------
def kvnr_checksum_ok(kvnr: str) -> bool:
    """Check digit of the unchangeable part of a KVNR (letter + 8 digits + check digit).

    The letter becomes its two-digit position (A=01 ... Z=26); the ten digits are weighted 1, 2, 1, 2 ...,
    two-digit products are replaced by their digit sum, the sum modulo 10 is the check digit.
    """
    position = ord(kvnr[0]) - ord("A") + 1
    digits = [position // 10, position % 10, *(int(c) for c in kvnr[1:9])]
    total = 0
    for index, digit in enumerate(digits):
        product = digit * (2 if index % 2 else 1)
        total += product // 10 + product % 10
    return total % 10 == int(kvnr[9])


def member_number_hint(number: str | None, kind: str) -> MemberNumberHint | None:
    """Loose plausibility hint for statutory numbers (``format`` / ``checksum``). Never used to reject."""
    if not number or kind not in ("gkv", "pflege"):
        return None
    compact = re.sub(r"[\s-]", "", number).upper()
    if _KVNR.match(compact):
        return None if kvnr_checksum_ok(compact) else "checksum"
    return "format" if kind == "gkv" else None


def expiry(valid_until: date | None, today: date) -> tuple[ExpiryStatus | None, int | None]:
    """``(status, days)``: ``expired`` before today, ``expiring`` within EXPIRY_WARNING_DAYS, else ``valid``."""
    if valid_until is None:
        return None, None
    days = (valid_until - today).days
    if days < 0:
        return "expired", days
    if days <= EXPIRY_WARNING_DAYS:
        return "expiring", days
    return "valid", days


# --- sorting -------------------------------------------------------------------------------------
def _rank(values: Sequence[str], value: str) -> int:
    return values.index(value) if value in values else len(values)


def sort_insurances(rows: Sequence[ProfileInsurance]) -> list[ProfileInsurance]:
    return sorted(
        rows, key=lambda r: (not r.is_primary, _rank(INSURANCE_KINDS, r.kind), r.company.casefold(), r.created_at)
    )


def sort_care(rows: Sequence[ProfileCareMember]) -> list[ProfileCareMember]:
    return sorted(rows, key=lambda r: (_rank(CARE_ROLES, r.role), r.provider.name.casefold(), r.created_at))


def sort_passes(rows: Sequence[ProfilePass]) -> list[ProfilePass]:
    return sorted(rows, key=lambda r: (_rank(PASS_KINDS, r.kind), (r.label or "").casefold(), r.created_at))


# --- queries -------------------------------------------------------------------------------------
def insurances_of(session: Session, person_id: str) -> list[ProfileInsurance]:
    return sort_insurances(
        list(session.scalars(select(ProfileInsurance).where(ProfileInsurance.person_id == person_id)))
    )


def care_of(session: Session, person_id: str) -> list[ProfileCareMember]:
    query = (
        select(ProfileCareMember)
        .where(ProfileCareMember.person_id == person_id)
        .options(selectinload(ProfileCareMember.provider))
    )
    return sort_care(list(session.scalars(query)))


def passes_of(session: Session, person_id: str) -> list[ProfilePass]:
    return sort_passes(list(session.scalars(select(ProfilePass).where(ProfilePass.person_id == person_id))))


def primary_insurance(session: Session, person_id: str) -> ProfileInsurance | None:
    return session.scalar(
        select(ProfileInsurance)
        .where(ProfileInsurance.person_id == person_id, ProfileInsurance.is_primary.is_(True))
        .order_by(ProfileInsurance.updated_at.desc())
    )


def family_doctor(session: Session, person_id: str) -> ProfileCareMember | None:
    """The Hausarzt, else the Kinderarzt (sorted like the care-team list)."""
    rows = care_of(session, person_id)
    return next((r for role in FAMILY_DOCTOR_ROLES for r in rows if r.role == role), None)


def make_primary(session: Session, insurance: ProfileInsurance) -> None:
    """Unset ``is_primary`` on the person's other insurances (ORM updates, so ``data_version`` follows)."""
    others = session.scalars(
        select(ProfileInsurance).where(
            ProfileInsurance.person_id == insurance.person_id,
            ProfileInsurance.id != insurance.id,
            ProfileInsurance.is_primary.is_(True),
        )
    )
    for other in others:
        other.is_primary = False


# --- document links ------------------------------------------------------------------------------
def document_refs(
    session: Session, from_type: str, ids: Sequence[str], relations: Sequence[str]
) -> dict[tuple[str, str], ProfileDocumentRef]:
    """Linked documents keyed by ``(entity id, relation)``; links to deleted documents are skipped."""
    if not ids:
        return {}
    links = list(
        session.scalars(
            select(Link)
            .where(
                Link.from_type == from_type,
                Link.from_id.in_(ids),
                Link.to_type == "document",
                Link.relation.in_(relations),
            )
            .order_by(Link.created_at)
        )
    )
    documents = {
        d.id: d for d in session.scalars(select(Document).where(Document.id.in_({link.to_id for link in links})))
    }
    out: dict[tuple[str, str], ProfileDocumentRef] = {}
    for link in links:
        document = documents.get(link.to_id)
        if document is None:
            continue
        out[(link.from_id, link.relation)] = ProfileDocumentRef(
            id=document.id,
            label=document.title or document.original_filename,
            mime=document.mime,
            file_url=f"{DOCUMENTS_API}/{document.id}/file",
            thumb_url=f"{DOCUMENTS_API}/{document.id}/pages/1/thumb?width=320",
        )
    return out


def set_document_link(
    session: Session,
    *,
    from_type: str,
    from_id: str,
    person_id: str,
    relation: str,
    document_id: str | None,
    user_id: str | None,
) -> None:
    """Replace the single document of ``relation`` (``None`` removes it)."""
    session.execute(
        delete(Link).where(
            Link.from_type == from_type,
            Link.from_id == from_id,
            Link.to_type == "document",
            Link.relation == relation,
            *([Link.to_id != document_id] if document_id else []),
        )
    )
    if document_id:
        create_link(
            session,
            from_type=from_type,
            from_id=from_id,
            to_type="document",
            to_id=document_id,
            relation=relation,
            person_id=person_id,
            created_by=user_id,
        )


def delete_links(session: Session, from_type: str, from_id: str) -> None:
    session.execute(delete(Link).where(Link.from_type == from_type, Link.from_id == from_id))


# --- read models ---------------------------------------------------------------------------------
def insurance_reads(session: Session, rows: Sequence[ProfileInsurance], today: date) -> list[ProfileInsuranceRead]:
    docs = document_refs(session, INSURANCE_ENTITY, [r.id for r in rows], (CARD_FRONT, CARD_BACK))
    out: list[ProfileInsuranceRead] = []
    for row in rows:
        item = ProfileInsuranceRead.model_validate(row)
        item.expiry_status, item.days_until_expiry = expiry(row.valid_until, today)
        item.member_number_hint = member_number_hint(row.member_number, row.kind)
        item.card_front = docs.get((row.id, CARD_FRONT))
        item.card_back = docs.get((row.id, CARD_BACK))
        out.append(item)
    return out


def care_reads(rows: Sequence[ProfileCareMember]) -> list[ProfileCareMemberRead]:
    return [ProfileCareMemberRead.model_validate(row) for row in rows]


def pass_reads(session: Session, rows: Sequence[ProfilePass]) -> list[ProfilePassRead]:
    docs = document_refs(session, PASSPORT_ENTITY, [r.id for r in rows], (SCAN,))
    out: list[ProfilePassRead] = []
    for row in rows:
        item = ProfilePassRead.model_validate(row)
        item.document = docs.get((row.id, SCAN))
        out.append(item)
    return out
