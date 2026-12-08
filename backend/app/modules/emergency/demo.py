"""Demo data for the fictional "Familie Beispiel" (called by ``app seed-demo``). Never real data.

Only the module's own fields are set; blood group and emergency contacts belong to the person row (demo
persons are created by the demo module).
"""

from __future__ import annotations

import datetime

from sqlalchemy.orm import Session

from app.modules.emergency.models import EmergencyProfile
from app.modules.emergency.service import get_profile


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional emergency profiles for the demo family. Does not commit."""
    profiles: dict[str, dict[str, object]] = {
        "mara": {
            "blood_group_source": "Blutspendeausweis (fiktiv)",
            "organ_donation": "yes",
            "organ_donation_location": "Ausweis im Portemonnaie",
            "directives": "Patientenverfügung im Ordner „Wichtige Papiere“, Kopie bei Jonas",
            "implants": [],
        },
        "jonas": {
            "organ_donation": "yes_except",
            "organ_donation_detail": "ausgenommen Augenhornhaut",
            "organ_donation_location": "Organspende-Register",
            "implants": [
                {
                    "name": "Kreuzband-Fixierung (Titan)",
                    "body_site": "rechtes Knie",
                    "implanted_on": str(today.year - 6),
                    "passport": True,
                    "mri_info": "laut Pass MRT-tauglich",
                    "note": None,
                }
            ],
        },
        "lina": {"organ_donation": "not_documented", "notes": "Neurodermitis-Creme in der Schultasche", "implants": []},
        "paul": {"implants": []},
    }
    for key, fields in profiles.items():
        person_id = persons.get(key)
        if person_id is None or get_profile(session, person_id) is not None:
            continue
        session.add(EmergencyProfile(person_id=person_id, **fields))
    session.flush()
