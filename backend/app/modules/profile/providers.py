"""Contract implementations of the profile module (read-only, deterministic, no AI).

Privacy rule of this module: member numbers, card numbers and IK numbers are never part of a Thea statement,
a Thea fact (the basis of every AI prompt), an entity label or a search hit. They only appear in the module's
own API, the export and the person summary (Notfallübersicht/print, which never goes to an AI provider).
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.providers.models import Provider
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
from app.i18n import format_date, translator
from app.modules.profile import service
from app.modules.profile.dates import format_partial
from app.modules.profile.models import PASS_KINDS, ProfileCareMember, ProfileInsurance, ProfilePass
from app.schemas import EntityRef

MODULE = "profile"
t = translator(__package__)


def kind_label(kind: str, lang: str = "de") -> str:
    return t(f"insurance_kind.{kind}", lang)


def role_label(role: str, lang: str = "de") -> str:
    return t(f"role.{role}", lang)


def pass_label(kind: str, lang: str = "de") -> str:
    return t(f"pass_kind.{kind}", lang)


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _care_label(row: ProfileCareMember) -> str:
    return row.provider.name if row.provider is not None else role_label(row.role)


def _pass_title(row: ProfilePass, lang: str = "de") -> str:
    return row.label or pass_label(row.kind, lang)


insurance_entity = EntityType(
    name=service.INSURANCE_ENTITY, model=ProfileInsurance, label=lambda r: r.company, url="/profile?insurance={id}"
)
care_entity = EntityType(name=service.CARE_ENTITY, model=ProfileCareMember, label=_care_label, url="/profile?care={id}")
pass_entity = EntityType(name=service.PASSPORT_ENTITY, model=ProfilePass, label=_pass_title, url="/profile?pass={id}")

profile_export = ModelExportProvider(module=MODULE, models=[ProfileInsurance, ProfileCareMember, ProfilePass])


def _insurance_ref(row: ProfileInsurance) -> TheaEntityRef:
    return TheaEntityRef(type=service.INSURANCE_ENTITY, id=row.id, label=_short(row.company))


def _care_ref(row: ProfileCareMember) -> TheaEntityRef:
    return TheaEntityRef(type=service.CARE_ENTITY, id=row.id, label=_short(_care_label(row)))


def _pass_ref(row: ProfilePass, lang: str) -> TheaEntityRef:
    return TheaEntityRef(type=service.PASSPORT_ENTITY, id=row.id, label=_short(_pass_title(row, lang)))


class ProfileThea:
    """Completeness and card-validity hints; facts without any insurance/card/IK numbers."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        person = ctx.person
        today = ctx.now.date() if ctx.now else date.today()
        insurances = service.insurances_of(session, person.id)
        out: list[TheaStatement] = []
        person_ref = TheaEntityRef(type="person", id=person.id, label=person.display_name)
        if not insurances:
            out.append(self._hint(ctx, "no_insurance", person_ref))
        elif not any(r.is_primary for r in insurances):
            out.append(self._hint(ctx, "no_primary", person_ref))
        for row in insurances:
            status, _days = service.expiry(row.valid_until, today)
            if status not in ("expired", "expiring") or row.valid_until is None:
                continue
            ref = _insurance_ref(row)
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", MODULE, [row.id, status, row.valid_until.isoformat()], ctx.data_version),
                    kind="hinweis",
                    tone="beachten" if status == "expired" else "neutral",
                    text=t(
                        f"thea.card_{status}",
                        lang,
                        company=_short(row.company),
                        date=format_date(row.valid_until, lang),
                    ),
                    sources=[TheaSource(id="Q1", kind="entry", ref=ref)],
                    target=ref,
                )
            )
        if service.family_doctor(session, person.id) is None:
            out.append(self._hint(ctx, "no_family_doctor", person_ref))
        return out

    @staticmethod
    def _hint(ctx: ResolvedTheaContext, key: str, target: TheaEntityRef) -> TheaStatement:
        return TheaStatement(
            id=statement_id("hinweis", MODULE, [target.id, key], ctx.data_version),
            kind="hinweis",
            text=t(f"thea.{key}", ctx.lang),
            target=target,
        )

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        lang = ctx.lang
        person_id = ctx.person.id
        raw: list[tuple[str, str, TheaEntityRef]] = []
        for row in service.insurances_of(session, person_id):
            parts = [row.company]
            if row.tariff:
                parts.append(row.tariff)
            if row.insured_status:
                parts.append(row.insured_status)
            if row.is_primary:
                parts.append(t("thea.primary", lang))
            if row.valid_until:
                parts.append(t("thea.valid_until", lang, date=format_date(row.valid_until, lang)))
            raw.append((kind_label(row.kind, lang), ", ".join(parts), _insurance_ref(row)))
        for row in service.care_of(session, person_id):
            parts = [_care_label(row)]
            if row.provider is not None and row.provider.specialty:
                parts.append(row.provider.specialty)
            if row.since:
                parts.append(t("thea.since", lang, date=format_partial(row.since, lang)))
            raw.append((role_label(row.role, lang), ", ".join(parts), _care_ref(row)))
        for row in service.passes_of(session, person_id):
            value = row.location or t("thea.location_unknown", lang)
            raw.append((_pass_title(row, lang), value, _pass_ref(row, lang)))
        facts: list[TheaFact] = []
        for index, (label, value, ref) in enumerate(raw, start=1):
            qid = f"Q{index}"
            facts.append(TheaFact(id=qid, label=label, value=value, source=TheaSource(id=qid, kind="entry", ref=ref)))
        return facts


class ProfileSummary:
    """Primary insurance (company + member number) and the family doctor (name + phone) for both purposes."""

    module = MODULE

    def sections(
        self, session: Session, person_id: str, purpose: SummaryPurpose, lang: str = "de"
    ) -> list[SummarySection]:
        items: list[SummaryItem] = []
        insurance = service.primary_insurance(session, person_id)
        if insurance is not None:
            status, _days = service.expiry(insurance.valid_until, date.today())
            details = [kind_label(insurance.kind, lang)]
            if insurance.member_number:
                details.insert(0, t("summary.member_number", lang, number=insurance.member_number))
            if status == "expired" and insurance.valid_until:
                details.append(t("summary.expired", lang, date=format_date(insurance.valid_until, lang)))
            items.append(
                SummaryItem(
                    label=t("summary.insurance", lang),
                    label_key="profile:summary.insurance",
                    value=insurance.company,
                    detail=" · ".join(details),
                    tone="beachten" if status == "expired" else "neutral",
                    source_ref=EntityRef(type=service.INSURANCE_ENTITY, id=insurance.id, label=insurance.company),
                )
            )
        doctor = service.family_doctor(session, person_id)
        if doctor is not None:
            items.append(
                SummaryItem(
                    label=role_label(doctor.role, lang),
                    label_key=f"profile:role.{doctor.role}",
                    value=doctor.provider.name,
                    detail=doctor.provider.phone or None,
                    source_ref=EntityRef(type=service.CARE_ENTITY, id=doctor.id, label=doctor.provider.name),
                )
            )
        if not items:
            return []
        return [
            SummarySection(
                key="profile",
                title_key="profile:summary.title",
                title=t("summary.title", lang),
                order=3,
                items=items,
            )
        ]


def _escape(text: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", text)


class ProfileSearch:
    """Insurance companies, care-team provider names, pass kinds/labels/locations (never any numbers)."""

    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        pattern = f"%{_escape(query)}%"
        needle = query.casefold()
        hits: list[SearchHit] = []

        insurances = select(ProfileInsurance).where(ProfileInsurance.company.ilike(pattern, escape="\\"))
        care = (
            select(ProfileCareMember)
            .join(Provider, Provider.id == ProfileCareMember.provider_id)
            .where(Provider.name.ilike(pattern, escape="\\"))
        )
        kinds = [k for k in PASS_KINDS if any(needle in pass_label(k, lang).casefold() for lang in ("de", "en"))]
        passes = select(ProfilePass).where(
            or_(
                ProfilePass.location.ilike(pattern, escape="\\"),
                ProfilePass.label.ilike(pattern, escape="\\"),
                ProfilePass.kind.in_(kinds),
            )
        )
        if person_id:
            insurances = insurances.where(ProfileInsurance.person_id == person_id)
            care = care.where(ProfileCareMember.person_id == person_id)
            passes = passes.where(ProfilePass.person_id == person_id)

        for row in session.scalars(insurances.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type=service.INSURANCE_ENTITY,
                    id=row.id,
                    person_id=row.person_id,
                    title=row.company,
                    snippet=kind_label(row.kind),
                    url=f"/profile?insurance={row.id}",
                    score=0.6,
                )
            )
        for row in session.scalars(care.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type=service.CARE_ENTITY,
                    id=row.id,
                    person_id=row.person_id,
                    title=_care_label(row),
                    snippet=role_label(row.role),
                    url=f"/profile?care={row.id}",
                    score=0.5,
                )
            )
        for row in session.scalars(passes.limit(20)):
            hits.append(
                SearchHit(
                    module=MODULE,
                    type=service.PASSPORT_ENTITY,
                    id=row.id,
                    person_id=row.person_id,
                    title=_pass_title(row),
                    snippet=row.location,
                    url=f"/profile?pass={row.id}",
                    score=0.5,
                )
            )
        return hits
