"""Journal measurement windows and cross-module Thea context (synthetic data only)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.config import Settings
from app.core.auth.models import User
from app.core.notes.models import Note
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.core.thea.contract import DateRange, TheaContext, TheaEntityRef
from app.core.thea.facts import collect_facts
from app.core.thea.service import collect_statements, resolve_context
from app.db import Database
from app.errors import ApiError
from app.modules.journal.context_api import get_event_context
from app.modules.journal.contextual import event_context
from app.modules.journal.models import JournalEvent
from app.modules.vitals.service import period_stats
from app.modules.vitals.types import VITAL_TYPES
from app.plugins import Registry


def test_context_uses_only_recorded_time_and_authorized_person(settings: Settings) -> None:
    registry = Registry.discover()
    db = Database.for_settings(settings, registry=registry)
    start = datetime(2026, 6, 1, 10, tzinfo=UTC)
    try:
        with db.session() as session:
            person = Person(display_name="Demo Person", slug="demo-window")
            other = Person(display_name="Other Person", slug="other-window")
            admin = User(username="demo", password_hash="not-a-login", role="admin")
            member = User(username="demo-member", password_hash="not-a-login", role="member")
            code = ObservationCode(id="heart_rate", category="vital-signs", canonical_unit="/min")
            session.add_all([person, other, admin, member, code])
            session.flush()

            def obs(
                minutes: int,
                value: float,
                owner: Person = person,
                verified: bool = True,
                precision: str = "datetime",
                note: str | None = None,
            ) -> Observation:
                at = start + timedelta(minutes=minutes)
                return Observation(
                    person_id=owner.id,
                    category="vital-signs",
                    code=code.id,
                    effective_at=at,
                    effective_precision=precision,
                    value_canonical=value,
                    unit_canonical="/min",
                    verified_at=at if verified else None,
                    note=note,
                )

            selected = obs(0, 100, note="Cycle test note")
            event = JournalEvent(
                person_id=person.id,
                kind="sport",
                title="Synthetic ride",
                description="Recorded ride",
                start_at=start,
                end_at=start + timedelta(hours=1),
            )
            instant = JournalEvent(person_id=person.id, kind="coffee", title="Synthetic point", start_at=start)
            session.add_all(
                [
                    obs(-30, 60),
                    selected,
                    obs(30, 110),
                    obs(60, 80),
                    obs(90, 90),
                    obs(120, 200),
                    obs(1440, 999),
                    obs(10, 333, verified=False),
                    obs(20, 444, precision="date"),
                    obs(0, 888, owner=other),
                    event,
                    instant,
                    JournalEvent(person_id=other.id, kind="sleep", title="Foreign event", start_at=start),
                    JournalEvent(
                        person_id=person.id, kind="other", title="Outside period", start_at=start + timedelta(days=1)
                    ),
                ]
            )
            session.flush()
            session.add_all(
                [
                    Note(
                        person_id=person.id,
                        target_type="vital_measurement",
                        target_id=selected.id,
                        text="Own measurement annotation",
                        tags=["Sport"],
                    ),
                    Note(
                        person_id=person.id,
                        target_type="journal_event",
                        target_id=event.id,
                        text="Own event annotation",
                    ),
                ]
            )
            session.commit()
            context = event_context(session, event, now=start + timedelta(minutes=75))
            by_key = {window.key: window for window in context.windows}
            assert by_key["before"].metrics[0].mean == 60
            during = by_key["during"].metrics[0]
            assert (during.count, during.mean, during.min, during.max) == (2, 105, 100, 110)
            assert by_key["after"].metrics[0].mean == 80
            assert by_key["after"].end_at == start + timedelta(minutes=75)
            assert event_context(session, instant).windows == []
            with pytest.raises(ApiError) as denied:
                get_event_context(event.id, member, session)
            assert denied.value.status_code == 403
            assert get_event_context(event.id, admin, session).event_id == event.id

            day = date(2026, 6, 1)
            period = DateRange.model_validate({"from": day, "to": day})
            stats = period_stats(session, person.id, VITAL_TYPES["pulse"], day, day)
            # The daily vital chart includes confirmed date-only values; the exact event windows do not.
            assert stats.count == 7
            ctx = resolve_context(
                session,
                admin,
                TheaContext(
                    module="vitals",
                    screen="trend",
                    person_id=person.id,
                    range=period,
                    entities=[TheaEntityRef(type="journal_event", id=event.id)],
                    selection=TheaEntityRef(type="vital_measurement", id=selected.id),
                ),
                registry,
            )
            facts = collect_facts(session, registry, ctx)
            assert any(f.value == "Cycle test note" for f in facts)
            assert any(f.value == "Own measurement annotation" for f in facts)
            assert any("Own event annotation" in f.value for f in facts)
            assert any(f.value == "105" and f.source.ref.id == event.id for f in facts)
            assert any("Synthetic ride" in f.value for f in facts)
            assert all(
                "Foreign event" not in f.value and "Outside period" not in f.value and "999" not in f.value
                for f in facts
            )
            assert len({f.id for f in facts}) == len(facts)
            assert any(
                s.module == "journal" and s.sources[0].ref.id == event.id
                for s in collect_statements(session, registry, ctx)
            )
            without_range = resolve_context(
                session, admin, TheaContext(module="vitals", screen="overview", person_id=person.id), registry
            )
            assert not any(
                f.source.ref.type == "journal_event" for f in collect_facts(session, registry, without_range)
            )
    finally:
        db.dispose()
