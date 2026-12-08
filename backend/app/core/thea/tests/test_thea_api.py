"""Thea API: settings, dismiss, chat (SSE) with guard, preview enforcement, threads, cards, AI statements."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person


class FactsThea:
    module = "dummy"

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if ctx.person is None:
            return []
        return [
            TheaStatement(id=statement_id("hinweis", "dummy", ["x"], ctx.data_version), kind="hinweis", text="Regel.")
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        ref = TheaEntityRef(type="person", id=ctx.person_id or "-", label="Laborbefund 12.03.2026")
        return [
            TheaFact(
                id="LAB1",
                label="HbA1c",
                value="5,9",
                unit="%",
                at=datetime(2026, 3, 12, tzinfo=UTC),
                source=TheaSource(id="LAB1", kind="observation", ref=ref, locator="Seite 1"),
            )
        ]


@pytest.fixture
def tclient(make_app) -> Iterator[TestClient]:
    app = make_app(extra_plugins=[Plugin(name="dummy", thea_providers=[FactsThea()])])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def ctx(person_id: str | None) -> dict:
    return {"module": "dummy", "screen": "trend", "personId": person_id, "viewText": "Labor › Verlauf › HbA1c"}


def events(response_text: str) -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    for block in response_text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def answer_of(evts: list[tuple[str, object]]) -> str:
    return "".join(str(data["text"]) for name, data in evts if name == "delta")  # type: ignore[index]


def test_settings_and_dismiss(tclient: TestClient) -> None:
    settings = tclient.get("/api/v1/thea/settings").json()
    assert settings == {"enabled": True, "modules": {}, "proactiveAi": False, "aiStatements": False}
    updated = tclient.put("/api/v1/thea/settings", json={"aiStatements": True, "modules": {"labs": False}}).json()
    assert updated["aiStatements"] is True and updated["modules"] == {"labs": False}
    person = create_person(tclient)
    statements = tclient.post("/api/v1/thea/statements", json=ctx(person["id"])).json()["statements"]
    assert [s["text"] for s in statements] == ["Regel."]
    assert tclient.post(f"/api/v1/thea/statements/{statements[0]['id']}/dismiss").json() == {"ok": True}
    assert tclient.post("/api/v1/thea/statements", json=ctx(person["id"])).json()["statements"] == []


def test_ask_local_with_sources_and_history(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_local_provider(tclient)
    fake = FakeLLM(openai_reply("Dein HbA1c lag am 12.03.2026 bei 5,9 % [Q1]."))
    with fake.installed():
        response = tclient.post(
            "/api/v1/thea/ask", json={"context": ctx(person["id"]), "message": "Wie war mein HbA1c?"}
        )
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    evts = events(response.text)
    assert evts[0][0] == "status" and evts[-1][0] == "done"
    assert answer_of(evts) == "Dein HbA1c lag am 12.03.2026 bei 5,9 % [Q1]."
    sources = next(data for name, data in evts if name == "sources")
    assert sources[0]["id"] == "Q1" and sources[0]["locator"] == "Seite 1"  # type: ignore[index]
    system = fake.bodies()[0]["messages"][0]["content"]
    assert "Du bist Thea" in system and "[Q1] HbA1c: 5,9 %" in system and "ANSICHT: Labor › Verlauf" in system
    thread_id = evts[-1][1]["threadId"]  # type: ignore[index]
    detail = tclient.get(f"/api/v1/thea/threads/{thread_id}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["sources"][0]["id"] == "Q1"
    with FakeLLM(openai_reply("Gern.")).installed() as second:
        tclient.post("/api/v1/thea/ask", json={"context": ctx(person["id"]), "message": "Danke", "threadId": thread_id})
    roles = [m["role"] for m in second.bodies()[0]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]  # history of this person only


def test_boundary_violation_gets_correction_round_then_refusal_and_card(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_local_provider(tclient)
    fake = FakeLLM(openai_reply("Nimm 400 mg Ibuprofen."))
    with fake.installed():
        response = tclient.post(
            "/api/v1/thea/ask", json={"context": ctx(person["id"]), "message": "Wie viel Ibuprofen darf mein Kind?"}
        )
    evts = events(response.text)
    assert len(fake.content_requests) == 2  # one correction round
    assert "überschreitet deine Grenze" in fake.bodies()[1]["messages"][-1]["content"]
    assert answer_of(evts).startswith("Das kann ich nicht beurteilen")
    card = next(data for name, data in evts if name == "card")
    assert card["kind"] == "arztfrage" and card["status"] == "offen"  # type: ignore[index]
    assert evts[-1][1]["status"] == "refused"  # type: ignore[index]
    # applying the card writes a note tagged "arztfrage" - and only on click
    other = create_person(tclient, "Ben Beispiel")
    stale = tclient.post(f"/api/v1/thea/cards/{card['id']}/apply", json={"personId": other["id"]})  # type: ignore[index]
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "card_stale"
    fresh = tclient.post(
        "/api/v1/thea/cards",
        json={"kind": "arztfrage", "personId": person["id"], "title": "Ibuprofen-Menge fürs Kind?"},
    ).json()
    applied = tclient.post(f"/api/v1/thea/cards/{fresh['id']}/apply", json={"personId": person["id"]}).json()
    assert applied["status"] == "uebernommen" and applied["resultType"] == "note"
    with tclient.app.state.db.session() as session:  # type: ignore[attr-defined]
        from app.core.notes.models import Note

        note = session.get(Note, applied["resultId"])
        assert note is not None and note.tags == ["arztfrage"] and note.person_id == person["id"]
    reminder = tclient.post(
        "/api/v1/thea/cards",
        json={"kind": "erinnerung", "personId": person["id"], "title": "Rezept holen", "dueAt": "2026-12-20T09:00:00Z"},
    ).json()
    done = tclient.post(f"/api/v1/thea/cards/{reminder['id']}/apply", json={"personId": person["id"]}).json()
    assert done["resultType"] == "reminder"
    again = tclient.post(f"/api/v1/thea/cards/{reminder['id']}/apply", json={"personId": person["id"]})
    assert again.status_code == 409


def test_unverified_number_gets_warning(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_local_provider(tclient)
    with FakeLLM(openai_reply("Der Wert lag bei 7,3 % [Q1].")).installed():
        response = tclient.post("/api/v1/thea/ask", json={"context": ctx(person["id"]), "message": "Und?"})
    warnings = [data["text"] for name, data in events(response.text) if name == "warning"]  # type: ignore[index]
    assert warnings == ["Zahl „7,3“ nicht in der Akte gefunden – bitte nachprüfen."]


def test_cloud_chat_needs_preview_and_sends_stored_package(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_cloud_provider(tclient)
    body = {"context": ctx(person["id"]), "message": "Wie war mein HbA1c?"}
    blocked = tclient.post("/api/v1/thea/ask", json=body)
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "local_only"
    set_local_only(tclient, False)
    assert tclient.post("/api/v1/thea/ask", json=body).status_code == 428
    preview = tclient.post("/api/v1/thea/ask/preview", json=body).json()
    assert "[Q1] HbA1c: 5,9 %" in preview["preview"]["system"]
    changed = tclient.post(
        "/api/v1/thea/ask",
        json={
            **body,
            "message": "Etwas anderes",
            "previewId": preview["preview"]["id"],
            "previewSha256": preview["preview"]["sha256"],
        },
    )
    assert changed.status_code == 409  # the question differs from the previewed package
    fake = FakeLLM(anthropic_reply("Dein HbA1c lag bei 5,9 % [Q1]."))
    with fake.installed():
        response = tclient.post(
            "/api/v1/thea/ask",
            json={
                **body,
                "previewId": preview["preview"]["id"],
                "previewSha256": preview["preview"]["sha256"],
                "threadId": preview["threadId"],
            },
        )
    assert answer_of(events(response.text)) == "Dein HbA1c lag bei 5,9 % [Q1]."
    assert json.loads(fake.content_requests[0].content) == json.loads(preview["preview"]["payloadText"])


def test_family_context_has_no_facts_and_ai_off_message(tclient: TestClient) -> None:
    no_ai = tclient.post("/api/v1/thea/ask", json={"context": ctx(None), "message": "Hallo"})
    assert no_ai.status_code == 409 and no_ai.json()["detail"]["code"] == "ai_off"
    add_local_provider(tclient)
    fake = FakeLLM(openai_reply("Hallo, ich bin Thea."))
    with fake.installed():
        tclient.post("/api/v1/thea/ask", json={"context": ctx(None), "message": "Hallo"})
    assert "FAKTEN: (keine)" in fake.bodies()[0]["messages"][0]["content"]


def test_threads_new_conversation(tclient: TestClient) -> None:
    person = create_person(tclient)
    first = tclient.post("/api/v1/thea/threads", json={"personId": person["id"]}).json()
    second = tclient.post("/api/v1/thea/threads", json={"personId": person["id"]}).json()
    threads = tclient.get("/api/v1/thea/threads", params={"person_id": person["id"]}).json()
    assert [t["id"] for t in threads][:2] == [second["id"], first["id"]]
    assert next(t for t in threads if t["id"] == first["id"])["archived"] is True


def test_ai_statements_local_job_and_cache(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_local_provider(tclient)
    body = ctx(person["id"])
    off = tclient.post("/api/v1/thea/statements", json=body).json()
    assert off["ai"] == {"state": "off", "jobId": None} and off["aiOptions"]["available"] is False
    tclient.put("/api/v1/thea/settings", json={"aiStatements": True})
    ready = tclient.post("/api/v1/thea/statements", json=body).json()
    assert ready["aiOptions"] == {"available": True, "requiresPreview": False, "error": None}
    reply = {
        "statements": [
            {"kind": "verlauf", "text": "Dein HbA1c lag zuletzt bei 5,9 % [Q1].", "sourceIds": ["Q1"]},
            {"kind": "hinweis", "text": "Das ist harmlos.", "sourceIds": []},
            {"kind": "verlauf", "text": "Ohne Quelle.", "sourceIds": []},
        ]
    }
    fake = FakeLLM(openai_reply(json.dumps(reply)))
    with fake.installed():
        queued = tclient.post("/api/v1/thea/statements/ai", json={"context": body})
        assert queued.status_code == 202 and queued.json()["state"] == "queued"
        tclient.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]
    assert len(fake.content_requests) == 2  # correction round for the boundary violation ("harmlos")
    result = tclient.post("/api/v1/thea/statements", json=body).json()
    ki = [s for s in result["statements"] if s["origin"] == "ki"]
    assert result["ai"]["state"] == "ready"
    assert [s["text"] for s in ki] == ["Dein HbA1c lag zuletzt bei 5,9 % [Q1]."]
    assert ki[0]["sources"][0]["id"] == "Q1"


def test_ai_statements_cloud_only_with_preview(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_cloud_provider(tclient)
    set_local_only(tclient, False)
    tclient.put("/api/v1/thea/settings", json={"aiStatements": True, "proactiveAi": True})
    body = ctx(person["id"])
    first = tclient.post("/api/v1/thea/statements", json=body).json()
    assert first["ai"]["state"] == "off" and first["aiOptions"]["requiresPreview"] is True  # never automatic
    assert tclient.post("/api/v1/thea/statements/ai", json={"context": body}).status_code == 428
    preview = tclient.post("/api/v1/thea/statements/ai/preview", json={"context": body}).json()["preview"]
    reply = {
        "statements": [{"kind": "erklaerung", "text": "HbA1c beschreibt den Langzeitblutzucker.", "sourceIds": []}]
    }
    fake = FakeLLM(anthropic_reply(json.dumps(reply)))
    with fake.installed():
        started = tclient.post(
            "/api/v1/thea/statements/ai",
            json={"context": body, "previewId": preview["id"], "previewSha256": preview["sha256"]},
        )
        assert started.status_code == 202
        tclient.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]
    assert len(fake.content_requests) == 1
    texts = [s["text"] for s in tclient.post("/api/v1/thea/statements", json=body).json()["statements"]]
    assert "HbA1c beschreibt den Langzeitblutzucker." in texts


def test_member_isolation(tclient: TestClient) -> None:
    person = create_person(tclient)
    tclient.post("/api/v1/auth/users", json={"username": "mitglied", "password": PASSWORD, "role": "member"})
    member = TestClient(tclient.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    member.post("/api/v1/auth/login", json={"username": "mitglied", "password": PASSWORD})
    assert (
        member.post("/api/v1/thea/ask/preview", json={"context": ctx(person["id"]), "message": "x"}).status_code == 403
    )
    assert member.post("/api/v1/thea/threads", json={"personId": person["id"]}).status_code == 403
    own = tclient.post("/api/v1/thea/threads", json={"personId": person["id"]}).json()
    assert member.get(f"/api/v1/thea/threads/{own['id']}").status_code == 404
    member.close()
