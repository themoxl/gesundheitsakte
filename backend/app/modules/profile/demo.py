"""Demo data for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data.

Member numbers are fictional (letter + nine digits with a matching check digit, no real person behind them).
Care-team entries reuse the demo providers created by the demo module (looked up by name; created if missing).
"""

from __future__ import annotations

import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.providers.models import Provider
from app.modules.profile.models import ProfileCareMember, ProfileInsurance, ProfilePass

FAMILY_DOCTOR = "Hausarztpraxis am Lindenplatz"
PAEDIATRICIAN = "Kinderarztpraxis Regenbogen"
DENTIST = "Zahnarztpraxis am Markt"
PHARMACY = "Apotheke am Rathaus"
_PROVIDER_KINDS = {FAMILY_DOCTOR: "praxis", PAEDIATRICIAN: "praxis", DENTIST: "praxis", PHARMACY: "apotheke"}
COMPANY = "Beispiel-Krankenkasse (fiktiv)"


def _provider(session: Session, name: str) -> str:
    provider = session.scalar(select(Provider).where(Provider.name == name))
    if provider is None:
        provider = Provider(name=name, kind=_PROVIDER_KINDS.get(name, "praxis"), notes="Fiktive Einrichtung (Demo)")
        session.add(provider)
        session.flush()
    return provider.id


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional insurances, care teams and passes for the demo family. Does not commit."""
    card_end = datetime.date(today.year + 3, 12, 31)
    numbers = {"mara": "Z990000015", "jonas": "Z990000027", "lina": "Z990000039", "paul": "Z990000041"}
    statuses = {"mara": "Mitglied", "jonas": "Mitglied", "lina": "familienversichert", "paul": "familienversichert"}
    for key, person_id in persons.items():
        if key not in numbers:
            continue
        existing = session.scalar(select(ProfileInsurance.id).where(ProfileInsurance.person_id == person_id))
        if existing is not None:
            continue  # tolerant to a second call
        session.add(
            ProfileInsurance(
                person_id=person_id,
                kind="gkv",
                company=COMPANY,
                member_number=numbers[key],
                insured_status=statuses[key],
                valid_until=card_end,
                phone="0000 112233 (fiktiv)",
                is_primary=True,
            )
        )
        doctor = PAEDIATRICIAN if key in ("lina", "paul") else FAMILY_DOCTOR
        role = "kinderarzt" if key in ("lina", "paul") else "hausarzt"
        session.add(ProfileCareMember(person_id=person_id, provider_id=_provider(session, doctor), role=role))
        if key != "paul":
            session.add(
                ProfileCareMember(person_id=person_id, provider_id=_provider(session, DENTIST), role="zahnarzt")
            )
        session.add(
            ProfilePass(person_id=person_id, kind="impfpass", location="Ordner „Wichtige Papiere“ im Arbeitszimmer")
        )
    if (mara := persons.get("mara")) and session.scalar(
        select(ProfileInsurance.id).where(ProfileInsurance.person_id == mara, ProfileInsurance.kind == "zusatz")
    ) is None:
        session.add(
            ProfileInsurance(
                person_id=mara,
                kind="zusatz",
                company="Muster Zusatzversicherung AG (fiktiv)",
                tariff="Zahn Plus (fiktiv)",
                valid_until=today + datetime.timedelta(days=45),
                note="Fiktiver Demo-Eintrag",
            )
        )
        session.add(ProfilePass(person_id=mara, kind="organspendeausweis", location="Portemonnaie"))
        session.add(ProfilePass(person_id=mara, kind="patientenverfuegung", location="Ordner „Wichtige Papiere“"))
    session.flush()
