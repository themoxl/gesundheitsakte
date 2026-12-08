"""Server-side privacy checks with synthetic records in an in-memory database."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.ai.api import get_preview
from app.core.ai.egress import purge_expired
from app.core.ai.models import AiEgress
from app.core.auth.models import PersonAccess, User
from app.core.auth.service import create_api_token, revoke_user_tokens, verify_api_token
from app.core.export.service import run_export
from app.core.ingest.contract import resolve_ingest_person
from app.core.persons.models import Person
from app.core.reminders.ical import token_person_ids
from app.core.search.index import ensure_fts
from app.core.thea.models import TheaMessage, TheaThread
from app.db import Base, Database, utcnow
from app.errors import ApiError
from app.plugins import Registry


@pytest.fixture
def records() -> Iterator[tuple[Session, Registry, Person, User]]:
    registry = Registry.discover()
    db = Database("sqlite:///:memory:")
    try:
        Base.metadata.create_all(db.engine)
        with db.session() as session:
            user = User(username="demo", display_name="Demo", password_hash="fake-hash", role="member")
            person = Person(display_name="Demo Person", slug="demo-person")
            session.add_all((user, person))
            session.flush()
            session.add(PersonAccess(user_id=user.id, person_id=person.id, level="write"))
            session.commit()
            yield session, registry, person, user
    finally:
        db.dispose()


def test_integration_tokens_follow_current_access_and_can_be_revoked(records) -> None:
    session, _, person, user = records
    token, raw = create_api_token(session, "Demo", ["ingest", "calendar"], person.id, user.id)
    assert resolve_ingest_person(session, token, None) is person
    assert token_person_ids(session, token) == [person.id]

    grant = session.scalars(select(PersonAccess)).one()
    grant.level = "read"
    session.flush()
    with pytest.raises(ApiError, match="No access"):
        resolve_ingest_person(session, token, None)
    assert token_person_ids(session, token) == [person.id]

    revoke_user_tokens(session, user.id)
    assert verify_api_token(session, raw) is None
    token.created_by = None
    with pytest.raises(ApiError, match="Token creator"):
        token_person_ids(session, token)


def test_preview_is_readable_only_with_current_access_and_expires(records) -> None:
    session, _, person, user = records
    row = AiEgress(
        expires_at=utcnow() + timedelta(minutes=5),
        purpose="demo.test",
        subject_person_id=person.id,
        user_id=user.id,
        provider_kind="openai",
        model="synthetic",
        url="https://example.test/",
        task="chat",
        sha256="0" * 64,
        body_text='{"value":"synthetic"}',
        display_json={"payload": "synthetic"},
    )
    session.add(row)
    session.flush()
    assert get_preview(row.id, user, session).payload_text == "synthetic"

    session.delete(session.scalars(select(PersonAccess)).one())
    session.flush()
    with pytest.raises(ApiError) as denied:
        get_preview(row.id, user, session)
    assert denied.value.status_code == 403

    row.status = "confirmed"
    row.expires_at = utcnow() - timedelta(seconds=1)
    session.flush()
    purge_expired(session)
    assert row.status == "expired"
    assert row.body_text is None and row.display_json is None


def test_person_deletion_clears_indexed_text(records) -> None:
    session, _, person, _ = records
    connection = session.connection()
    if not ensure_fts(connection):
        pytest.skip("SQLite build does not provide FTS5")
    connection.execute(
        text("INSERT INTO search_fts(person_id, title, body) VALUES(:person_id, 'demo', 'synthetic')"),
        {"person_id": person.id},
    )
    session.delete(person)
    session.flush()
    assert connection.scalar(text("SELECT count(*) FROM search_fts")) == 0


def test_person_export_scopes_thea_to_exporting_account(records) -> None:
    session, registry, person, user = records
    other = User(username="other", display_name="Other", password_hash="fake-hash", role="member")
    session.add(other)
    session.flush()
    own_thread = TheaThread(user_id=user.id, subject_person_id=person.id)
    other_thread = TheaThread(user_id=other.id, subject_person_id=person.id)
    session.add_all((own_thread, other_thread))
    session.flush()
    session.add_all(
        (
            TheaMessage(thread_id=own_thread.id, role="user", text="my synthetic message"),
            TheaMessage(thread_id=other_thread.id, role="user", text="other synthetic message"),
        )
    )
    session.flush()

    data = run_export(session, registry, person.id, user_id=user.id).modules["thea"]
    assert [row["id"] for row in data["thea_thread"]] == [own_thread.id]
    assert [row["text"] for row in data["thea_message"]] == ["my synthetic message"]
