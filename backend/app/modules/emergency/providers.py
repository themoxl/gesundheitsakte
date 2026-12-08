"""Contract implementations of the emergency module (read-only, deterministic, no AI).

Thea only reports completeness here (thea.md §7 "Notfallübersicht"): nothing about values, and nothing is
ever shown in the print or offline view.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.entities import EntityType
from app.i18n import translator
from app.modules.emergency.dates import format_partial
from app.modules.emergency.models import EmergencyProfile
from app.modules.emergency.service import contacts_of, get_profile, implants_of
from app.schemas import EntityRef

MODULE = "emergency"
t = translator(__package__)

profile_entity = EntityType(
    name="emergency_profile", model=EmergencyProfile, label=lambda _p: t("entity.label", "de"), url="/emergency"
)


def organ_donation_label(value: str, lang: str = "de") -> str:
    return t(f"organ_donation.{value}", lang)


def _profile_ref(profile: EmergencyProfile, lang: str = "de") -> EntityRef:
    return EntityRef(type="emergency_profile", id=profile.id, label=t("entity.label", lang))


def implant_detail(implant_passport: bool, mri_info: str | None, implanted_on: str | None, lang: str = "de") -> str:
    parts: list[str] = []
    if implanted_on:
        parts.append(t("summary.implanted_on", lang, date=format_partial(implanted_on, lang)))
    if implant_passport:
        parts.append(t("summary.passport", lang))
    if mri_info:
        parts.append(mri_info)
    return " · ".join(parts)


class EmergencyThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None or ctx.ctx.screen == "print":
            return []
        person = ctx.person
        profile = get_profile(session, person.id)
        checks = [
            ("blood_group", not person.blood_group),
            ("contacts", not contacts_of(person)),
            ("organ_donation", profile is None or not profile.organ_donation),
        ]
        target = TheaEntityRef(type="person", id=person.id, label=person.display_name)
        return [
            TheaStatement(
                id=statement_id("hinweis", MODULE, [person.id, key], ctx.data_version),
                kind="hinweis",
                text=t(f"thea.missing_{key}", ctx.lang),
                target=target,
            )
            for key, missing in checks
            if missing
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        person = ctx.person
        profile = get_profile(session, person.id)
        person_ref = TheaEntityRef(type="person", id=person.id, label=person.display_name)
        profile_ref = (
            TheaEntityRef(type="emergency_profile", id=profile.id, label=t("entity.label", lang)) if profile else None
        )
        raw: list[tuple[str, str, TheaEntityRef]] = []
        if person.blood_group:
            raw.append((t("summary.blood_group", lang), person.blood_group, person_ref))
        for contact in contacts_of(person):
            raw.append((t("summary.contact", lang), contact.name, person_ref))
        if profile is not None and profile_ref is not None:
            if profile.blood_group_source:
                raw.append((t("summary.blood_group_source", lang), profile.blood_group_source, profile_ref))
            if profile.organ_donation:
                raw.append(
                    (t("summary.organ_donation", lang), organ_donation_label(profile.organ_donation, lang), profile_ref)
                )
            for implant in implants_of(profile):
                raw.append((t("summary.implant", lang), implant.name, profile_ref))
            if profile.directives:
                raw.append((t("summary.directives", lang), profile.directives, profile_ref))
        facts: list[TheaFact] = []
        for index, (label, value, ref) in enumerate(raw, start=1):
            qid = f"Q{index}"
            facts.append(TheaFact(id=qid, label=label, value=value, source=TheaSource(id=qid, kind="entry", ref=ref)))
        return facts


emergency_export = ModelExportProvider(module=MODULE, models=[EmergencyProfile])


class EmergencySummary:
    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        profile = get_profile(session, person_id)
        if profile is None:
            return []
        ref = _profile_ref(profile)
        implants = [
            SummaryItem(
                label=implant.name,
                value=implant.body_site or "",
                detail=implant_detail(implant.passport, implant.mri_info, implant.implanted_on) or None,
                source_ref=ref,
            )
            for implant in implants_of(profile)
        ]
        if purpose == "doctor_visit":
            if not implants:
                return []
            return [
                SummarySection(
                    key="implants",
                    title_key="emergency:summary.implants",
                    title=t("summary.implants", lang),
                    order=45,
                    items=implants,
                )
            ]
        items: list[SummaryItem] = []
        if profile.organ_donation:
            detail = " · ".join(p for p in (profile.organ_donation_detail, profile.organ_donation_location) if p)
            items.append(
                SummaryItem(
                    label=t("summary.organ_donation", lang),
                    label_key="emergency:summary.organ_donation",
                    value=organ_donation_label(profile.organ_donation),
                    detail=detail or None,
                    source_ref=ref,
                )
            )
        items.extend(implants)
        if profile.directives:
            items.append(
                SummaryItem(
                    label=t("summary.directives", lang),
                    label_key="emergency:summary.directives",
                    value=profile.directives,
                    source_ref=ref,
                )
            )
        if profile.notes:
            items.append(
                SummaryItem(
                    label=t("summary.notes", lang),
                    label_key="emergency:summary.notes",
                    value=profile.notes,
                    source_ref=ref,
                )
            )
        if profile.blood_group_source:
            items.append(
                SummaryItem(
                    label=t("summary.blood_group_source", lang),
                    label_key="emergency:summary.blood_group_source",
                    value=profile.blood_group_source,
                    source_ref=ref,
                )
            )
        if not items:
            return []
        return [
            SummarySection(
                key="emergency_profile",
                title_key="emergency:summary.profile",
                title=t("summary.profile", lang),
                order=5,
                items=items,
            )
        ]


class EmergencySearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        needle = query.casefold()
        stmt = select(EmergencyProfile)
        if person_id:
            stmt = stmt.where(EmergencyProfile.person_id == person_id)
        hits: list[SearchHit] = []
        for profile in session.scalars(stmt):
            matched = [i.name for i in implants_of(profile) if needle in i.name.casefold()]
            in_text = any(needle in (v or "").casefold() for v in (profile.notes, profile.directives))
            if not matched and not in_text:
                continue
            hits.append(
                SearchHit(
                    module=MODULE,
                    type="emergency_profile",
                    id=profile.id,
                    person_id=profile.person_id,
                    title=matched[0] if matched else t("entity.label", "de"),
                    snippet=t("entity.label", "de"),
                    url="/emergency",
                    score=0.5,
                )
            )
        return hits
