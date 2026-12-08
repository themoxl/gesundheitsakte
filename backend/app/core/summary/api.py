from __future__ import annotations

import logging
from datetime import date, datetime

from fastapi import APIRouter, Query

from app.core.auth import CurrentUser, ReadablePerson
from app.core.persons.schemas import EmergencyContact
from app.core.settings.service import get_setting
from app.core.summary.contract import SummaryPurpose, SummarySection
from app.db import SessionDep, utcnow
from app.deps import RegistryDep
from app.i18n import normalize_lang
from app.plugins import accepts_keyword
from app.schemas import ApiModel

router = APIRouter()
log = logging.getLogger(__name__)


class SummaryPerson(ApiModel):
    id: str
    display_name: str
    birth_date: date | None
    blood_group: str | None
    color: str
    emergency_contacts: list[EmergencyContact]


class SummaryResponse(ApiModel):
    person: SummaryPerson
    purpose: SummaryPurpose
    generated_at: datetime
    sections: list[SummarySection]


@router.get("/{person_id}", response_model=SummaryResponse)
def get_summary(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    purpose: SummaryPurpose = Query("emergency"),
) -> SummaryResponse:
    """Aggregate all SummaryProviders for one person and purpose (emergency view, doctor visit)."""
    lang = normalize_lang(get_setting(session, "language", user.id))
    sections: list[SummarySection] = []
    for provider in registry.summary_providers:
        try:
            if accepts_keyword(provider.sections, "lang"):
                provided = provider.sections(session, person.id, purpose, lang=lang)  # type: ignore[call-arg]
            else:
                provided = provider.sections(session, person.id, purpose)
            for section in provided:
                if not section.module:
                    section.module = provider.module
                sections.append(section)
        except Exception:
            log.exception("Summary provider %s failed", provider.module)
    sections.sort(key=lambda s: (s.order, s.key))
    urls: dict[tuple[str, str], str | None] = {}
    for section in sections:
        for item in section.items:
            ref = item.source_ref
            if ref is None or item.url is not None:
                continue
            key = (ref.type, ref.id)
            if key not in urls:
                entity = registry.resolve_entity(session, ref.type, ref.id)
                urls[key] = entity.url if entity is not None and entity.person_id in (None, person.id) else None
            item.url = urls[key]
    return SummaryResponse(
        person=SummaryPerson.model_validate(person), purpose=purpose, generated_at=utcnow(), sections=sections
    )
