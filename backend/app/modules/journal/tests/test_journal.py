"""Synthetic, persisted journal CRUD and contract tests without a live HTTP server."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.core.auth.models import PersonAccess, User
from app.core.documents.models import Document
from app.core.notes.models import Note
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.core.thea.contract import DateRange, ResolvedTheaContext, TheaContext
from app.db import Database
from app.errors import ApiError
from app.modules.journal import api
from app.modules.journal.demo import seed_demo
from app.modules.journal.models import JournalEvent
from app.modules.journal.providers import JournalSearch, JournalThea, JournalTimeline, journal_export
from app.modules.journal.schemas import JournalDocumentLink, JournalEventCreate, JournalEventUpdate
from app.plugins import Registry


def dt(hour: int, minute: int = 0, day: int = 3) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_bounds_and_validation() -> None:
    def body(**changes):
        return JournalEventCreate.model_validate(
            {
                "personId": "demo",
                "kind": "sport",
                "title": "  Synthetic event ",
                "startAt": dt(10),
                **changes,
            }
        )

    assert body().title == "Synthetic event"
    assert body(tags=[" out ", "Out", "other"]).tags == ["other", "out"]
    for changes in (
        {"title": " "},
        {"endAt": dt(10)},
        {"endAt": dt(9)},
        {"startAt": "2026-12-03T10:00:00"},
        {"kind": "unknown"},
    ):
        with pytest.raises(ValidationError):
            body(**changes)
    for changes in ({"startAt": None}, {"title": None}, {"tags": None}, {"source": "manual"}, {"details": {"x": 1}}):
        with pytest.raises(ValidationError):
            JournalEventUpdate.model_validate(changes)


def test_journal_crud_overlap_and_document_access(settings: Settings) -> None:
    db = Database.for_settings(settings, registry=Registry.discover())
    try:
        with db.session() as session:
            person = Person(display_name="Demo person", slug="demo-person")
            other = Person(display_name="Other person", slug="other-person")
            admin = User(username="demo", password_hash="not-a-login", role="admin")
            reader = User(username="reader", password_hash="not-a-login", role="member")
            session.add_all([person, other, admin, reader])
            session.commit()

            def create(title, start, end=None, owner=person):
                return api.create_event(
                    JournalEventCreate.model_validate(
                        {
                            "personId": owner.id,
                            "kind": "sport",
                            "title": title,
                            "startAt": start,
                            "endAt": end,
                        }
                    ),
                    admin,
                    session,
                )

            starts_before = create("Overlapping interval", dt(9), dt(11))
            point_start = create("Point at start", dt(10))
            create("Interval ending at start", dt(8), dt(10))
            create("Point at end", dt(12))
            create("Foreign point", dt(11), owner=other)
            result = api.list_events(person, session, start=dt(10), end=dt(12), limit=500, offset=0)
            assert result.total == 2
            assert {event.id for event in result.items} == {starts_before.id, point_start.id}
            assert api.list_events(person, session, start=dt(10), end=dt(12), limit=1, offset=1).total == 2
            with pytest.raises(ApiError, match="invalid_range"):
                api.list_events(person, session, start=dt(10), end=dt(10), limit=500, offset=0)
            with pytest.raises(ApiError) as denied:
                api.get_event(starts_before.id, reader, session)
            assert denied.value.status_code == 403
            session.add(PersonAccess(user_id=reader.id, person_id=person.id, level="read"))
            session.commit()
            assert api.get_event(starts_before.id, reader, session).id == starts_before.id
            with pytest.raises(ApiError) as denied_write:
                api.update_event(starts_before.id, JournalEventUpdate(title="Changed"), reader, session)
            assert denied_write.value.status_code == 403

            updated = api.update_event(
                starts_before.id, JournalEventUpdate(end_at=None, description="Demo"), admin, session
            )
            assert updated.end_at is None and updated.description == "Demo"
            with pytest.raises(ApiError, match="invalid_range"):
                api.update_event(starts_before.id, JournalEventUpdate(end_at=dt(8)), admin, session)

            document = Document(
                person_id=person.id,
                title="Demo document",
                file_path="test.pdf",
                sha256="1" * 64,
                mime="application/pdf",
            )
            foreign = Document(
                person_id=other.id,
                title="Foreign document",
                file_path="other.pdf",
                sha256="2" * 64,
                mime="application/pdf",
            )
            session.add_all([document, foreign])
            session.commit()
            with pytest.raises(ApiError, match="invalid_document"):
                api.attach_document(starts_before.id, JournalDocumentLink(document_id=foreign.id), admin, session)
            link = api.attach_document(starts_before.id, JournalDocumentLink(document_id=document.id), admin, session)
            assert link.documents[0].id == document.id
            assert (
                len(
                    api.attach_document(
                        starts_before.id, JournalDocumentLink(document_id=document.id), admin, session
                    ).documents
                )
                == 1
            )
            assert not api.detach_document(starts_before.id, document.id, admin, session).documents
            api.attach_document(starts_before.id, JournalDocumentLink(document_id=document.id), admin, session)
            api.delete_event(starts_before.id, admin, session)
            assert session.get(Document, document.id) is not None
            assert session.get(JournalEvent, starts_before.id) is None
    finally:
        db.dispose()


def test_imported_events_keep_original_source_and_thea_respects_range(settings: Settings) -> None:
    registry = Registry.discover()
    db = Database.for_settings(settings, registry=registry)
    try:
        with db.session() as session:
            person = Person(display_name="Demo person", slug="demo-person")
            other = Person(display_name="Other person", slug="other-person")
            admin = User(username="demo", password_hash="not-a-login", role="admin")
            session.add_all([person, other, admin])
            session.commit()
            seed_demo(session, {"mara": person.id, "jonas": other.id}, date(2026, 12, 4))
            imported = JournalEvent(
                person_id=person.id,
                kind="sleep",
                title="Imported sleep",
                start_at=dt(22, day=2),
                end_at=dt(6),
                source="import:apple-health",
                source_ref="synthetic",
                details_json={"source": "demo"},
            )
            future = JournalEvent(
                person_id=person.id, kind="sport", title="Outside range", start_at=dt(9, day=5), source="manual"
            )
            foreign = JournalEvent(
                person_id=other.id, kind="sport", title="Foreign event", start_at=dt(9), source="manual"
            )
            later = JournalEvent(
                person_id=person.id, kind="coffee", title="Other event in the range", start_at=dt(10), source="manual"
            )
            session.add_all([imported, future, foreign, later])
            session.commit()

            changed = api.update_event(
                imported.id,
                JournalEventUpdate(title="Sleep (synthetic)", description="Personal description"),
                admin,
                session,
            )
            assert (
                changed.title == "Sleep (synthetic)"
                and changed.source_ref == "synthetic"
                and changed.details == {"source": "demo"}
            )
            for body in (
                JournalEventUpdate(end_at=dt(7)),
                JournalEventUpdate(kind="sport"),
                JournalEventUpdate(start_at=dt(20, day=2)),
            ):
                with pytest.raises(ApiError, match="imported_event_read_only"):
                    api.update_event(imported.id, body, admin, session)
            session.add_all(
                [
                    Note(
                        person_id=person.id,
                        target_type="journal_event",
                        target_id=imported.id,
                        text="My synthetic note",
                    ),
                    Note(
                        person_id=other.id,
                        target_type="journal_event",
                        target_id=foreign.id,
                        text="Not this person's note",
                    ),
                ]
            )
            session.add(ObservationCode(id="heart_rate", category="vital-signs", canonical_unit="/min"))
            session.flush()
            session.add(
                Observation(
                    person_id=person.id,
                    category="vital-signs",
                    code="heart_rate",
                    value_canonical=61,
                    unit_canonical="/min",
                    effective_at=dt(3),
                    verified_at=dt(3),
                    source="manual",
                )
            )
            session.commit()
            ctx = ResolvedTheaContext(
                ctx=TheaContext(
                    module="trends",
                    screen="overview",
                    range=DateRange.model_validate({"from": "2026-12-03", "to": "2026-12-03"}),
                ),
                user=admin,
                person=person,
                person_ids=[person.id],
                lang="en",
            )
            facts = JournalThea().facts(ctx, session)
            assert any("Personal description" in fact.value for fact in facts)
            assert any("My synthetic note" in fact.value for fact in facts)
            assert not any(
                "Foreign" in fact.value or "Outside range" in fact.value or "Not this person's note" in fact.value
                for fact in facts
            )
            assert len(facts) <= 15
            entity = registry.resolve_entity(session, "journal_event", imported.id)
            assert entity is not None
            ctx.entities = [entity]
            prioritised_facts = JournalThea().facts(ctx, session)
            assert prioritised_facts[0].source.ref.id == imported.id
            assert any(fact.source.kind == "derived" and fact.value == "61" for fact in prioritised_facts)
            assert any("Other event in the range" in fact.value for fact in prioritised_facts)
            ctx.ctx.range = None
            assert not JournalThea().facts(ctx, session)
            ctx.ctx.module = "journal"
            ctx.selection = registry.resolve_entity(session, "journal_event", imported.id)
            assert JournalThea().statements(ctx, session)[0].sources[0].ref.id == imported.id
            assert any(
                event.ref and event.ref.id == imported.id
                for event in JournalTimeline().events(session, person.id, None, None)
            )
            assert JournalSearch().search(session, "Sleep (synthetic)", person.id)[0].id == imported.id
            assert any(
                row["source_ref"] == "synthetic" for row in journal_export.export(session, person.id)["journal_event"]
            )
            assert api.get_event(imported.id, admin, session).end_at == dt(6)
    finally:
        db.dispose()
