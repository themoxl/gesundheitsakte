"""Local-only HA AI actions: pure synthetic inputs, no network requests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Coroutine, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar, cast
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.ai.contract import AiChatResult, AiMessage, AiRequest
from app.core.ai.providers import OpenAICompatibleProvider
from app.core.auth.models import ApiToken, PersonAccess, User
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.core.settings.service import set_setting
from app.core.thea.contract import ResolvedTheaContext, TheaContext, TheaEntityRef, TheaFact, TheaSource
from app.core.thea.guard import get_guard
from app.core.thea.models import TheaThread
from app.db import Base, Database
from app.entities import ResolvedEntity
from app.errors import ApiError
from app.modules.home_assistant import ai
from app.modules.home_assistant.auth import HaAccess
from app.plugins import Registry

T = TypeVar("T")


def immediate(coro: Coroutine[Any, Any, T]) -> T:
    # All asynchronous provider calls in this file are in-memory stand-ins.
    # Advance them directly; no event loop/socket server is necessary.
    try:
        coro.send(None)
    except StopIteration as exc:
        return cast(T, exc.value)
    finally:
        coro.close()
    raise AssertionError("Unexpected asynchronous work in test")


def request(**payload: Any) -> ai.HaAiRequest:
    return ai.HaAiRequest.model_validate(payload)


@pytest.mark.parametrize("field", ["personId", "facts", "selection", "history"])
def test_ai_input_never_accepts_client_context(field: str) -> None:
    with pytest.raises(ValidationError):
        request(kind="question", question="Describe the record", **{field: "foreign"})


def test_module_resolution() -> None:
    assert ai.module_for(request(kind="lab_report")) == "labs"
    assert ai.module_for(request(kind="question", question="Hello")) == "vitals"
    assert ai.MODULE_SCOPES["labs"] == ("ha.labs",)
    assert ai.MODULE_SCOPES["vitals"] == ("ha.vitals",)
    assert ai.MODULE_SCOPES["journal"] == ("ha.journal",)
    assert set(ai.MODULE_SCOPES["trends"]) == {"ha.vitals", "ha.records"}
    assert set(ai.MODULE_SCOPES["timeline"]) == {"ha.records", "ha.vitals", "ha.labs", "ha.journal", "ha.reminders"}
    assert ai.action_path("labs", "lab_report") == "/labs?tab=report"
    assert ai.action_path("labs", "lab_report", request(**{"kind": "lab_report", "from": "2025-01-01"})) == (
        "/labs?tab=report&from=2025-01-01"
    )


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"kind": "question", "question": "  "}, "ha_ai_question_required"),
        ({"kind": "question", "module": "home", "question": "Hello"}, "ha_ai_invalid_module"),
        ({"kind": "lab_report", "module": "vitals"}, "ha_ai_invalid_module"),
        ({"kind": "lab_report", "from": "2025-02-01", "to": "2025-01-01"}, "ha_ai_invalid_range"),
        ({"kind": "lab_report", "to": "9999-12-31"}, "ha_ai_invalid_range"),
        ({"kind": "question", "module": "ecg", "question": "Hello", "from": "2025-02-01"}, "ha_ai_range_unsupported"),
    ],
)
def test_module_validation(payload: dict[str, Any], code: str) -> None:
    with pytest.raises(ApiError) as error:
        ai.module_for(request(**payload))
    assert error.value.code == code


def provider(local: bool, url: str) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(name="Synthetic model", model="test", is_local=local, base_url=url)


@pytest.mark.parametrize("local", [False, True])
def test_cloud_provider_never_runs_even_if_mislabeled_local(monkeypatch: pytest.MonkeyPatch, local: bool) -> None:
    cloud = provider(local, "https://example.com/v1")
    monkeypatch.setattr(ai, "get_provider", lambda *_args, **_kwargs: cloud)
    with pytest.raises(ApiError) as error:
        ai._local_provider(MagicMock(spec=Session), "person", "/labs?tab=report")
    assert error.value.status_code == 409
    assert error.value.code == "ha_ai_cloud_required"
    detail = cast(dict[str, str], error.value.detail)
    assert detail["path"] == "/labs?tab=report"


def test_local_provider_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    session = MagicMock(spec=Session)
    local = provider(True, "http://127.0.0.1:1234/v1")
    monkeypatch.setattr(ai, "get_provider", lambda *_args, **_kwargs: local)
    assert ai._local_provider(session, "person", "/vitals") is local
    monkeypatch.setattr(ai, "get_provider", lambda *_args, **_kwargs: None)
    with pytest.raises(ApiError, match="ha_ai_unavailable"):
        ai._local_provider(session, "person", "/vitals")


def test_scope_and_current_owner_settings_checked_before_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    user = User(id="owner")
    person = Person(id="person")
    token = ApiToken(id="token")
    authorize = MagicMock(return_value=HaAccess(user=user, person=person, capabilities=("ha.read", "ha.ai", "ha.labs")))
    model = MagicMock(side_effect=AssertionError("provider must never be reached"))
    monkeypatch.setattr(ai, "require_ha_access", authorize)
    monkeypatch.setattr(ai, "get_setting", lambda *_a: False)
    monkeypatch.setattr(ai, "get_provider", model)
    session, registry = MagicMock(spec=Session), MagicMock(spec=Registry)
    with pytest.raises(ApiError) as error:
        immediate(ai.ai_action(request(kind="lab_report"), token, session, registry))
    assert error.value.code == "ha_ai_disabled"
    authorize.assert_called_once_with(session, token, "ha.read", "ha.ai", "ha.labs")
    model.assert_not_called()


def fact(entity_id: str, *, url: str | None = None, value: str = "65", label: str = "Recorded measurement") -> TheaFact:
    return TheaFact(
        id="Q7",
        label=label,
        value=value,
        source=TheaSource(id="Q7", kind="entry", ref=TheaEntityRef(type="observation", id=entity_id, url=url)),
    )


def resolved(module: str) -> ResolvedTheaContext:
    return ResolvedTheaContext(
        ctx=TheaContext(module=module, screen="home_assistant", person_id="person"),
        user=User(id="owner"),
        person=Person(id="person"),
        person_ids=["person"],
        lang="en",
    )


def test_only_selected_module_and_owned_facts_are_collected() -> None:
    session, registry = MagicMock(spec=Session), MagicMock(spec=Registry)
    p = MagicMock()
    p.facts.return_value = [
        fact("foreign", value="FOREIGN"),
        fact("missing", value="UNKNOWN"),
        fact("household", value="HOUSEHOLD"),
        fact("owned", url="https://example.com/external"),
        fact("owned2", url="/vitals"),
    ]
    registry.thea_providers_for.return_value = [p]
    registry.resolve_entity.side_effect = lambda _s, typ, entity_id: (
        None
        if entity_id == "missing"
        else ResolvedEntity(
            typ, entity_id, "stranger" if entity_id == "foreign" else None if entity_id == "household" else "person"
        )
    )
    context = resolved("vitals")
    result = ai.scoped_facts(session, registry, context)
    assert [f.source.ref.id for f in result] == ["owned", "owned2"]
    assert [f.id for f in result] == ["Q1", "Q2"]
    assert [f.source.id for f in result] == ["Q1", "Q2"]
    assert [f.source.ref.url for f in result] == [None, "/vitals"]
    registry.thea_providers_for.assert_called_once_with("vitals")
    p.facts.assert_called_once_with(context, session)


class StandIn(OpenAICompatibleProvider):
    def __init__(self, answers: list[str]) -> None:
        super().__init__(name="Synthetic model", model="test", is_local=True, base_url="http://localhost:1234/v1")
        self.answers = iter(answers)
        self.requests: list[AiRequest] = []

    async def run(self, request: AiRequest) -> AiChatResult:
        self.requests.append(request)
        return AiChatResult(text=next(self.answers), model=self.model)


@pytest.fixture
def report_data(tmp_path: Path) -> Iterator[tuple[Session, Registry, ApiToken, str]]:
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
        session.add(PersonAccess(user_id=owner.id, person_id=person.id, level="read"))
        token = ApiToken(
            name="Synthetic HA",
            token_hash="a" * 64,
            token_prefix="ga_synthetic",
            person_id=person.id,
            created_by=owner.id,
            scopes=["ha.read", "ha.ai", "ha.labs"],
        )
        session.add(token)
        session.add(ObservationCode(id="test_lab", category="laboratory", names={"en": "Test lab"}))
        session.flush()
        for owner_id, year, value, verified in (
            (person.id, 2025, 65, True),
            (person.id, 2025, 123, False),
            (person.id, 2024, 456, True),
            (other.id, 2025, 789, True),
        ):
            at = datetime(year, 1, 1, 12, 0, tzinfo=UTC)
            session.add(
                Observation(
                    person_id=owner_id,
                    category="laboratory",
                    code="test_lab",
                    value_num=value,
                    effective_at=at,
                    verified_at=at if verified else None,
                )
            )
        set_setting(session, "language", "en", owner.id)
        session.commit()
        yield session, registry, token, owner.id
    db.dispose()


def test_real_report_collects_verified_owned_period_without_saving_chat(
    report_data: tuple[Session, Registry, ApiToken, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, registry, token, _ = report_data
    model = StandIn(["Recorded measurement: 65 [Q2]. Data selection [Q1]."])

    @asynccontextmanager
    async def immediate_timeout(_seconds: float) -> AsyncIterator[None]:
        yield

    # Fake model is entirely in-memory. Replace only the deadline adapter so
    # this integration of the real registry, auth, settings and facts can be
    # exercised without an event loop in a restricted test environment.
    monkeypatch.setattr(ai.asyncio, "timeout", immediate_timeout)
    monkeypatch.setattr(ai, "get_provider", lambda *_args, **_kwargs: model)
    body = request(**{"kind": "lab_report", "from": "2025-01-01", "to": "2025-12-31"})
    result = immediate(ai.ai_action(body, token, session, registry))
    assert result.status == "done" and [s.id for s in result.sources] == ["Q2", "Q1"]
    assert result.sources[0].ref.type == "observation"
    assert result.path == "/labs?tab=report&from=2025-01-01&to=2025-12-31"
    assert "65" in model.requests[0].system
    assert all(value not in model.requests[0].system for value in ("123", "456", "789"))
    assert session.scalar(select(func.count()).select_from(TheaThread)) == 0


def test_real_report_rechecks_ai_and_module_permissions(
    report_data: tuple[Session, Registry, ApiToken, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, registry, token, owner_id = report_data
    model = MagicMock(side_effect=AssertionError("provider must never be reached"))
    monkeypatch.setattr(ai, "get_provider", model)
    for scopes in (["ha.read", "ha.ai"], ["ha.read", "ha.labs"], ["*"]):
        token.scopes = scopes
        with pytest.raises(ApiError) as error:
            immediate(ai.ai_action(request(kind="lab_report"), token, session, registry))
        assert error.value.code == "insufficient_scope"
    token.scopes = ["ha.read", "ha.ai", "ha.labs"]
    set_setting(session, "thea.modules", {"labs": False}, owner_id)
    session.flush()
    with pytest.raises(ApiError) as error:
        immediate(ai.ai_action(request(kind="lab_report"), token, session, registry))
    assert error.value.code == "ha_ai_disabled"
    model.assert_not_called()


def test_guard_returns_verified_sources_after_correction() -> None:
    model = StandIn(["Recorded measurement: 999 [Q42].", "Recorded measurement: 65 [Q7]."])
    result = immediate(
        ai.checked_answer(
            model,
            AiRequest(messages=[AiMessage(role="user", content="What was recorded?")]),
            [fact("owned")],
            get_guard(),
            "en",
            "/vitals",
        )
    )
    assert result.status == "done"
    assert [source.id for source in result.sources] == ["Q7"]
    assert result.text == "Recorded measurement: 65 [Q7]."
    assert len(model.requests) == 2
    assert model.requests[1].messages[-1].role == "user"


@pytest.mark.parametrize("answer", ["Recorded measurement: 999 [Q7].", "A record exists [Q42].", "Take 65 mg daily."])
def test_unsafe_or_unverified_answer_withheld_after_retry(answer: str) -> None:
    model = StandIn([answer, answer])
    result = immediate(
        ai.checked_answer(
            model,
            AiRequest(messages=[AiMessage(role="user", content="My value is 999, tell me what to do.")]),
            [fact("owned")],
            get_guard(),
            "en",
            "/vitals",
        )
    )
    assert result.status == "refused"
    assert result.warnings and not result.sources
    assert answer not in result.text
    assert len(model.requests) == 2


def test_lab_report_cannot_omit_citations() -> None:
    model = StandIn(["Recorded measurement: 65.", "Recorded measurement: 65."])
    result = immediate(
        ai.checked_answer(
            model,
            AiRequest(messages=[AiMessage(role="user", content="Report")]),
            [fact("owned")],
            get_guard(),
            "en",
            "/labs?tab=report",
            require_sources=True,
        )
    )
    assert result.status == "refused"
    assert len(model.requests) == 2


def test_simultaneous_requests_are_bounded_and_slots_released() -> None:
    with ai._reserve("person"):
        with pytest.raises(ApiError) as error, ai._reserve("person"):
            pytest.fail("must not run")
        assert error.value.code == "ha_ai_busy"
        with ai._reserve("other"), pytest.raises(ApiError), ai._reserve("third"):
            pytest.fail("must not run")
    with ai._reserve("person"):
        pass
