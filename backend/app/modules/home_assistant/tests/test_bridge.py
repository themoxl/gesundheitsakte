"""Synthetic, socket-free tests of the exact native bridge handlers and permission rules."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.auth.models import ApiToken, PersonAccess, User
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.core.reminders.models import Reminder
from app.db import Base, Database
from app.errors import ApiError
from app.modules.home_assistant.api import (
    create_journal_event,
    get_snapshot,
    ingest_measurement,
    mark_reminder_complete,
)
from app.modules.home_assistant.auth import require_ha_access
from app.modules.home_assistant.schemas import HaJournalCreate
from app.modules.journal.models import JournalEvent
from app.plugins import Registry

AT = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def bridge(tmp_path: Path) -> Iterator[tuple[Session, Registry, ApiToken, Person, Person, User]]:
    settings = Settings(data_dir=tmp_path / "data", catalog_dir=tmp_path / "catalog", worker_enabled=False)
    registry = Registry.discover()
    db = Database("sqlite:///:memory:", info={"settings": settings, "registry": registry})
    Base.metadata.create_all(db.engine)
    with db.session() as session:
        owner = User(username="demo", password_hash="fake-hash", role="member", display_name="Demo User")
        person = Person(display_name="Demo Person", slug="demo-person")
        other = Person(display_name="Other Person", slug="other-person")
        session.add_all([owner, person, other])
        session.flush()
        session.add(PersonAccess(user_id=owner.id, person_id=person.id, level="write"))
        token = ApiToken(
            name="Synthetic HA",
            token_hash="a" * 64,
            token_prefix="ga_synthetic",
            person_id=person.id,
            created_by=owner.id,
            scopes=[
                "ha.read",
                "ha.vitals",
                "ha.labs",
                "ha.reminders",
                "ha.records",
                "ha.journal",
                "ha.reminders.write",
                "ha.journal.write",
                "ha.ingest",
            ],
        )
        session.add(token)
        session.add_all(
            [
                ObservationCode(id="body_weight", category="vital-signs", canonical_unit="kg", names={"de": "Gewicht"}),
                ObservationCode(id="glucose_test", category="laboratory", names={"de": "Testwert"}),
            ]
        )
        session.commit()
        yield session, registry, token, person, other, owner
    db.dispose()


def test_native_auth_is_explicit_bound_and_rechecks_owner(
    bridge: tuple[Session, Registry, ApiToken, Person, Person, User],
) -> None:
    session, _, token, person, _, owner = bridge
    assert require_ha_access(session, token, "ha.ingest", write=True).person.id == person.id
    original_scopes = list(token.scopes)
    token.scopes = ["*"]
    with pytest.raises(ApiError) as denied:
        require_ha_access(session, token)
    assert denied.value.status_code == 403
    token.scopes = original_scopes
    token.person_id = None
    with pytest.raises(ApiError) as denied:
        require_ha_access(session, token)
    assert denied.value.code == "ha_person_required"
    token.person_id = person.id
    owner.is_active = False
    with pytest.raises(ApiError) as denied:
        require_ha_access(session, token)
    assert denied.value.code == "ha_owner_inactive"
    owner.is_active = True
    grant = session.scalar(select(PersonAccess))
    assert grant is not None
    grant.level = "read"
    session.flush()
    assert "ha.ingest" not in require_ha_access(session, token).capabilities
    with pytest.raises(ApiError):
        require_ha_access(session, token, "ha.ingest", write=True)
    session.delete(grant)
    session.flush()
    with pytest.raises(ApiError) as denied:
        require_ha_access(session, token)
    assert denied.value.code == "person_access_denied"
    token.revoked_at = AT
    with pytest.raises(ApiError) as denied:
        require_ha_access(session, token)
    assert denied.value.status_code == 401


def test_snapshot_is_filtered_verified_and_person_bound(
    bridge: tuple[Session, Registry, ApiToken, Person, Person, User],
) -> None:
    session, registry, token, person, other, _ = bridge
    session.add_all(
        [
            Observation(
                person_id=person.id,
                category="vital-signs",
                code="body_weight",
                value_num=80,
                value_canonical=80,
                unit="kg",
                unit_canonical="kg",
                effective_at=AT,
                verified_at=AT,
            ),
            Observation(
                person_id=person.id,
                category="vital-signs",
                code="body_weight",
                value_num=81,
                value_canonical=81,
                unit="kg",
                unit_canonical="kg",
                effective_at=AT + timedelta(days=1),
                verified_at=AT,
            ),
            Observation(
                person_id=person.id,
                category="vital-signs",
                code="body_weight",
                value_num=99,
                unit="kg",
                effective_at=AT + timedelta(days=2),
                verified_at=None,
            ),
            Observation(
                person_id=other.id,
                category="vital-signs",
                code="body_weight",
                value_num=100,
                unit="kg",
                effective_at=AT + timedelta(days=3),
                verified_at=AT,
            ),
            Observation(
                person_id=person.id,
                category="laboratory",
                code="glucose_test",
                value_num=0.5,
                comparator="<",
                unit="mmol/L",
                effective_at=AT,
                verified_at=AT,
            ),
            Reminder(
                person_id=person.id,
                origin="manual",
                key="demo",
                source_module="manual",
                title="Demo reminder",
                due_at=AT,
            ),
            Reminder(
                person_id=other.id,
                origin="manual",
                key="foreign",
                source_module="manual",
                title="Foreign reminder",
                due_at=AT,
            ),
        ]
    )
    session.commit()
    snapshot = get_snapshot(token, session, registry)
    values = {row.id: row for row in snapshot.sensors}
    assert snapshot.person_id == person.id
    assert snapshot.ai_mode == "disabled"
    assert values["vital_body_weight"].value == 81
    assert values["vital_body_weight"].at == AT + timedelta(days=1)
    assert values["lab_glucose_test"].value == "<0.5"
    assert values["reminders_open"].value == 1
    assert values["records_documents"].value == 0
    assert values["journal_events_total"].value == 0
    assert not snapshot.reminders  # titles only on explicit request
    assert "Foreign reminder" not in snapshot.model_dump_json()
    explicit = get_snapshot(token, session, registry, ["reminders"], True)
    assert [row.title for row in explicit.reminders] == ["Demo reminder"]
    assert {row.category for row in explicit.sensors} == {"reminders"}
    token.scopes = ["ha.read", "ha.vitals"]
    restricted = get_snapshot(token, session, registry, ["vitals", "labs"])
    assert [row.id for row in restricted.sensors] == ["vital_body_weight"]
    assert get_snapshot(token, session, registry, []).sensors == []


def test_native_actions_are_scoped_idempotent_and_preserve_provenance(
    bridge: tuple[Session, Registry, ApiToken, Person, Person, User],
) -> None:
    session, registry, token, person, other, _ = bridge
    own = Reminder(
        person_id=person.id,
        origin="manual",
        source_module="manual",
        key="own",
        title="Daily reminder",
        due_at=AT,
        rrule="FREQ=DAILY",
    )
    foreign = Reminder(
        person_id=other.id, origin="manual", source_module="manual", key="foreign", title="Foreign reminder", due_at=AT
    )
    session.add_all([own, foreign])
    session.commit()
    with pytest.raises(ApiError) as denied:
        mark_reminder_complete(foreign.id, token, session)
    assert denied.value.status_code == 404
    assert mark_reminder_complete(own.id, token, session).status == "done"
    assert mark_reminder_complete(own.id, token, session).status == "done"
    assert session.scalar(select(func.count()).select_from(Reminder).where(Reminder.person_id == person.id)) == 2
    body = HaJournalCreate(kind="sport", title="Demo activity", start_at=AT, source_ref="event-1")
    recorded = create_journal_event(body, token, session)
    retry = create_journal_event(body, token, session)
    assert recorded.created and not retry.created and retry.id == recorded.id
    event = session.get(JournalEvent, recorded.id)
    assert event is not None and event.source == "integration:home-assistant" and event.person_id == person.id
    payload = {
        "entity_id": "sensor.demo_weight",
        "code": "body_weight",
        "state": "82",
        "unit": "kg",
        "last_changed": AT.isoformat(),
    }
    assert ingest_measurement(payload, token, session, registry).accepted == 1
    assert ingest_measurement(payload, token, session, registry).duplicates == 1
    with pytest.raises(ApiError) as denied:
        ingest_measurement({**payload, "person_id": other.id}, token, session, registry)
    assert denied.value.status_code == 403
    token.scopes = ["ha.read", "ha.reminders", "ingest"]
    with pytest.raises(ApiError):
        ingest_measurement(payload, token, session, registry)
    with pytest.raises(ApiError):
        mark_reminder_complete(own.id, token, session)
    with pytest.raises(ApiError):
        create_journal_event(body, token, session)
