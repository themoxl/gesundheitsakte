"""Contract implementations of the persons core (export, search, summary, entity type)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.export.contract import model_rows
from app.core.persons.models import Person
from app.core.search.contract import SearchHit
from app.core.summary.contract import SummaryItem, SummaryPurpose, SummarySection
from app.entities import EntityType
from app.schemas import EntityRef

person_entity = EntityType(
    name="person",
    model=Person,
    person_attr="id",
    label=lambda p: p.display_name,
    url="/persons",  # no detail route; the persons page lists everyone
)


class PersonExport:
    module = "persons"

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict]]:
        return {"person": model_rows(session, Person, person_id, person_attr="id")}


class PersonSearch:
    module = "persons"

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        stmt = select(Person).where(Person.display_name.ilike(f"%{query}%"))
        if person_id:
            stmt = stmt.where(Person.id == person_id)
        return [
            SearchHit(
                module="persons",
                type="person",
                id=p.id,
                person_id=p.id,
                title=p.display_name,
                url="/persons",
                score=1.0,
            )
            for p in session.scalars(stmt.limit(20))
        ]


class PersonSummary:
    """Base data at the top of every summary (order 0)."""

    module = "persons"

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose) -> list[SummarySection]:
        person = session.get(Person, person_id)
        if person is None:
            return []
        ref = EntityRef(type="person", id=person.id, label=person.display_name)
        items = [
            SummaryItem(
                label="Geburtsdatum",
                label_key="persons.fields.birthDate",
                value=person.birth_date.isoformat() if person.birth_date else "",
                source_ref=ref,
            ),
            SummaryItem(
                label="Blutgruppe",
                label_key="persons.fields.bloodGroup",
                value=person.blood_group or "",
                source_ref=ref,
            ),
        ]
        sections = [
            SummarySection(
                key="person", title_key="persons.summary.person", title="Person", module="persons", order=0, items=items
            ),
        ]
        if purpose == "emergency":
            contacts = [
                SummaryItem(
                    label=c.get("name", ""), value=c.get("phone", ""), detail=c.get("relation") or None, source_ref=ref
                )
                for c in person.emergency_contacts or []
            ]
            sections.append(
                SummarySection(
                    key="emergency_contacts",
                    title_key="persons.summary.emergencyContacts",
                    title="Notfallkontakte",
                    module="persons",
                    order=1,
                    items=contacts,
                    empty_text="Kein Notfallkontakt erfasst",
                )
            )
        return sections
