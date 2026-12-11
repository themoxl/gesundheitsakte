"""Thea API: settings, dismiss, chat (SSE) with guard, preview enforcement, threads, cards, AI statements."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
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
from app.core.thea.models import TheaMessage
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person, other_connection_can_write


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


def test_offered_doctor_questions_and_reading_come_with_a_card_for_the_open_record(tclient: TestClient) -> None:
    from tests.helpers import make_pdf, upload

    person = create_person(tclient)
    add_local_provider(tclient)
    pdf = make_pdf([["Synthetischer Befund"]])
    doc = upload(tclient, person["id"], pdf, kind="examination_report", title="Ohrtest")
    document = doc["document"]
    on_document = {
        **ctx(person["id"]),
        "entities": [{"type": "document", "id": document["id"], "label": "Ohrtest"}],
        "selection": {"type": "document_page", "id": f"{document['id']}:1", "label": "Seite 1"},
    }

    def ask(context: dict, reply: str) -> list[tuple[str, object]]:
        with FakeLLM(openai_reply(reply)).installed():
            return events(tclient.post("/api/v1/thea/ask", json={"context": context, "message": "Mach das"}).text)

    # Questions for the doctor become a note proposal attached to the open document (source ids dropped).
    reply = "Gern.\n\n**Fragen für den Arzt:**\n- Was heißt der Hinweis zur Tabelle [Q1]?\n- Folgt ein Termin?"
    evts = ask(on_document, reply)
    card = next(data for name, data in evts if name == "card")
    assert card == {  # type: ignore[comparison-overlap]
        **card,  # type: ignore[dict-item]
        "kind": "arztfrage",
        "title": "Fragen für den Arzt – Ohrtest",
        "details": "- Was heißt der Hinweis zur Tabelle?\n- Folgt ein Termin?",
        "targetType": "document",
        "targetId": document["id"],
        "status": "offen",
    }
    applied = tclient.post(f"/api/v1/thea/cards/{card['id']}/apply", json={"personId": person["id"]}).json()  # type: ignore[index]
    notes = tclient.get("/api/v1/notes", params={"target_type": "document", "target_id": document["id"]}).json()
    assert [n["id"] for n in notes["items"]] == [applied["resultId"]] and notes["items"][0]["tags"] == ["arztfrage"]

    # Asked to enter values, Thea points to reading the document; the marker line never reaches the person.
    evts = ask(on_document, "Das macht das Auslesen: Die KI liest das Dokument, du prüfst jeden Wert.\n[[AUSLESEN]]")
    assert answer_of(evts) == "Das macht das Auslesen: Die KI liest das Dokument, du prüfst jeden Wert."
    card = next(data for name, data in evts if name == "card")
    assert (card["kind"], card["title"], card["targetUrl"]) == ("erfassen", "Ohrtest", f"/documents/{document['id']}")  # type: ignore[index]
    done = tclient.post(f"/api/v1/thea/cards/{card['id']}/apply", json={"personId": person["id"]}).json()  # type: ignore[index]
    assert (done["status"], done["resultType"]) == ("uebernommen", "capture")
    stored = tclient.get(f"/api/v1/thea/threads/{evts[-1][1]['threadId']}").json()["messages"][-1]  # type: ignore[index]
    assert "AUSLESEN" not in stored["text"]

    # Without an open document there is nothing to read: no card; plain answers get none either.
    assert not [name for name, _ in ask(ctx(person["id"]), "Das macht das Auslesen.\n[[AUSLESEN]]") if name == "card"]
    assert not [name for name, _ in ask(on_document, "Dein Befund ist vom 12.03.2026 [Q1].") if name == "card"]


def test_reading_a_hearing_examination_comes_with_a_card_and_thea_knows_what_is_stored(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_local_provider(tclient)
    body = {"personId": person["id"], "kind": "function_test", "title": "Synthetischer Hörtest"}
    procedure = tclient.post("/api/v1/procedures", json={**body, "performedOn": "2026-03-10"}).json()
    values = {"audiogram": [{"ear": "right", "conduction": "air", "frequencyHz": 1000, "dbHl": 10}]}
    assert tclient.put(f"/api/v1/procedures/{procedure['id']}/hearing", json=values).status_code == 200
    on_hearing = {
        "module": "procedures",
        "screen": "hearing",
        "personId": person["id"],
        "entities": [{"type": "procedure", "id": procedure["id"], "label": "Synthetischer Hörtest"}],
        "selection": {"type": "procedure", "id": procedure["id"], "label": "Synthetischer Hörtest"},
        "viewText": "Untersuchungen › Synthetischer Hörtest › Hörtest",
    }
    fake = FakeLLM(openai_reply("Ich lese das Foto jetzt aus, danach prüfst du jeden Wert.\n[[AUSLESEN]]"))
    with fake.installed():
        evts = events(tclient.post("/api/v1/thea/ask", json={"context": on_hearing, "message": "mach doch"}).text)
    assert "Tonaudiogramm 1 Werte, TEOAE 0, Kalorik 0 Spülungen" in fake.bodies()[0]["messages"][0]["content"]
    assert answer_of(evts) == "Ich lese das Foto jetzt aus, danach prüfst du jeden Wert."
    card = next(data for name, data in evts if name == "card")
    assert (card["kind"], card["targetType"], card["targetId"]) == ("erfassen", "procedure", procedure["id"])  # type: ignore[index]
    done = tclient.post(f"/api/v1/thea/cards/{card['id']}/apply", json={"personId": person["id"]}).json()  # type: ignore[index]
    assert (done["status"], done["resultType"]) == ("uebernommen", "capture")


def test_the_open_document_page_goes_along_as_an_image_for_a_model_that_reads_images(tclient: TestClient) -> None:
    from tests.helpers import make_pdf, upload

    person = create_person(tclient)
    document = upload(tclient, person["id"], make_pdf([["Synthetischer Befund"]]), kind="examination_report")[
        "document"
    ]
    tclient.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]  # the page is ready to be shown
    on_page = {
        **ctx(person["id"]),
        "entities": [{"type": "document", "id": document["id"], "label": "Befund"}],
        "selection": {"type": "document_page", "id": f"{document['id']}:1", "label": "Seite 1"},
    }

    def last_content() -> object:
        with FakeLLM(openai_reply("Gern.")).installed() as fake:
            tclient.post("/api/v1/thea/ask", json={"context": on_page, "message": "Was steht da?"})
        return fake.bodies()[0]["messages"][-1]["content"]

    add_local_provider(tclient, supportsVision=False)
    assert last_content() == "Was steht da?"  # without a vision model only the page text goes along
    add_local_provider(tclient, name="Vision", model="vision-model", supportsVision=True, isDefault=True)
    content = last_content()
    assert isinstance(content, list) and any(part.get("type") == "image_url" for part in content)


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


def _send_previewed(tclient: TestClient, body: dict, preview: dict, reply: str) -> tuple[FakeLLM, list]:
    fake = FakeLLM(anthropic_reply(reply))
    with fake.installed():
        response = tclient.post(
            "/api/v1/thea/ask",
            json={**body, "previewId": preview["preview"]["id"], "previewSha256": preview["preview"]["sha256"]},
        )
    return fake, events(response.text)


def test_cloud_follow_up_needs_no_second_preview(tclient: TestClient) -> None:
    person = create_person(tclient)
    add_cloud_provider(tclient)
    set_local_only(tclient, False)
    first = {"context": ctx(person["id"]), "message": "Wie war mein HbA1c?"}
    preview = tclient.post("/api/v1/thea/ask/preview", json=first).json()
    assert preview["preview"]["requiresConfirmation"] is True
    thread_id = preview["threadId"]
    _send_previewed(tclient, {**first, "threadId": thread_id}, preview, "Dein HbA1c lag bei 5,9 % [Q1].")

    # Same facts, same view, the answer came from this provider: only the typed question is new.
    follow = {"context": ctx(person["id"]), "message": "Und was heißt das?", "threadId": thread_id}
    second = tclient.post("/api/v1/thea/ask/preview", json=follow).json()
    assert second["preview"]["requiresConfirmation"] is False
    fake, evts = _send_previewed(tclient, follow, second, "HbA1c ist ein Langzeitwert [Q1].")
    assert answer_of(evts) == "HbA1c ist ein Langzeitwert [Q1]."
    assert json.loads(fake.content_requests[0].content) == json.loads(second["preview"]["payloadText"])
    third = {**follow, "message": "Danke"}
    assert tclient.post("/api/v1/thea/ask/preview", json=third).json()["preview"]["requiresConfirmation"] is False

    # New data in the package brings the preview back: another view, another conversation, a foreign answer.
    other_view = {**follow, "context": {**ctx(person["id"]), "viewText": "Labor › Matrix"}}
    assert tclient.post("/api/v1/thea/ask/preview", json=other_view).json()["preview"]["requiresConfirmation"] is True
    fresh = tclient.post("/api/v1/thea/threads", json={"personId": person["id"]}).json()
    fresh_body = {**follow, "threadId": fresh["id"]}
    assert tclient.post("/api/v1/thea/ask/preview", json=fresh_body).json()["preview"]["requiresConfirmation"] is True
    with tclient.app.state.db.session() as session:  # type: ignore[attr-defined]
        session.add(TheaMessage(thread_id=thread_id, role="user", text="Frage an ein lokales Modell", status="done"))
        session.add(TheaMessage(thread_id=thread_id, role="assistant", text="Lokale Antwort", status="done"))
        session.commit()
    assert tclient.post("/api/v1/thea/ask/preview", json=third).json()["preview"]["requiresConfirmation"] is True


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


def test_ai_statements_model_calls_hold_no_write_lock(tclient: TestClient, settings: Settings) -> None:
    """Both local calls (first answer and correction round) run without an open write transaction."""
    person = create_person(tclient)
    add_local_provider(tclient)
    tclient.put("/api/v1/thea/settings", json={"aiStatements": True})
    body = ctx(person["id"])
    tclient.post("/api/v1/thea/statements", json=body)
    reply = {"statements": [{"kind": "hinweis", "text": "Das ist harmlos.", "sourceIds": []}]}  # needs a correction
    could_write: list[bool] = []

    def answer(_request: httpx.Request) -> httpx.Response:
        could_write.append(other_connection_can_write(settings.db_path))
        return httpx.Response(200, json=openai_reply(json.dumps(reply)))

    fake = FakeLLM(answer)
    with fake.installed():
        assert tclient.post("/api/v1/thea/statements/ai", json={"context": body}).status_code == 202
        tclient.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]
    assert could_write == [True, True]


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
