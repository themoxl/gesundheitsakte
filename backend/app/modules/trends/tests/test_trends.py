from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from app.config import Settings
from app.core.auth.models import User
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.core.thea.contract import DateRange, ResolvedTheaContext, TheaContext
from app.db import Database
from app.errors import ApiError
from app.modules.ecg.api import trend_entries
from app.modules.ecg.models import EcgExam
from app.modules.trends.providers import TrendsThea
from app.plugins import Registry


def test_period_facts_and_ecg_projection(settings: Settings) -> None:
    db = Database.for_settings(settings, registry=Registry.discover())
    start, end = date(2026, 6, 1), date(2026, 6, 7)
    try:
        with db.session() as session:
            person = Person(display_name="Demo Person", slug="demo-trends")
            other = Person(display_name="Other Person", slug="other-trends")
            user = User(username="demo", password_hash="not-a-login", role="admin")
            code = ObservationCode(id="heart_rate", category="vital-signs", canonical_unit="/min")
            session.add_all([person, other, user, code])
            session.flush()

            def observation(day: int, value: float, owner: Person, verified: bool = True) -> Observation:
                at = datetime(2026, 6, day, 12, tzinfo=UTC)
                return Observation(
                    person_id=owner.id,
                    category="vital-signs",
                    code=code.id,
                    effective_at=at,
                    value_canonical=value,
                    unit_canonical="/min",
                    verified_at=at if verified else None,
                )

            selected = EcgExam(
                person_id=person.id,
                kind="resting",
                title="Synthetic ECG",
                performed_on=start,
                heart_rate_bpm=73,
                qtc_ms=400,
                findings="Not included in trends payload",
            )
            session.add_all(
                [
                    observation(1, 60, person),
                    observation(2, 80, person),
                    observation(2, 99, person, False),
                    observation(9, 200, person),
                    observation(1, 150, other),
                    selected,
                    EcgExam(person_id=person.id, kind="resting", title="Outside period", performed_on=date(2026, 5, 1)),
                    EcgExam(person_id=other.id, kind="resting", title="Other person", performed_on=start),
                ]
            )
            session.commit()
            page = trend_entries(person, session, start, end, limit=5000, offset=0)
            assert page.total == 1 and page.items[0].id == selected.id
            data = page.items[0].model_dump()
            assert data["heartRateBpm"] == 73 and "findings" not in data and "note" not in data
            with pytest.raises(ApiError, match="invalid_date_range"):
                trend_entries(person, session, end, start, limit=10, offset=0)
            context = ResolvedTheaContext(
                ctx=TheaContext(
                    module="trends", screen="longitudinal", range=DateRange.model_validate({"from": start, "to": end})
                ),
                user=user,
                person=person,
                person_ids=[person.id],
                lang="en",
            )
            facts = TrendsThea().facts(context, session)
            assert any(fact.value == "70" and fact.unit == "/min" for fact in facts)
            assert any(fact.value == "2" and fact.unit is None for fact in facts)
            assert any(fact.source.ref.id == selected.id for fact in facts)
            assert all(fact.value not in {"99", "150", "200", "73"} for fact in facts)
            statements = TrendsThea().statements(context, session)
            assert any(
                "70.0" in statement.text and statement.sources[0].ref.url == "/vitals/pulse" for statement in statements
            )
            assert any(statement.sources[0].ref.id == selected.id for statement in statements)
            resolved = Registry.discover().resolve_entity(session, "ecg_exam", selected.id)
            assert resolved is not None
            selected_facts = TrendsThea().facts(replace(context, selection=resolved), session)
            assert any(fact.value == "73" and fact.unit == "bpm" for fact in selected_facts)
            assert any(fact.value == "60" and "daily mean on the ECG date" in fact.label for fact in selected_facts)
            assert not any("Not included in trends payload" in fact.value for fact in selected_facts)
    finally:
        db.dispose()
