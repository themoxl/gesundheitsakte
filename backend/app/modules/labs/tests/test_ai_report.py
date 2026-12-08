"""Lab AI report coverage, isolation, provenance and preview guard (synthetic data)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)
from app.core.observations.models import Observation
from app.modules.labs.report_data import sample_observations
from app.modules.labs.tests.helpers import add_entry
from tests.helpers import create_person


def _context(person_id: str, **extra) -> dict:
    return {"module": "labs", "screen": "report", "personId": person_id, **extra}


def _events(text: str) -> dict[str, list]:
    out: dict[str, list] = {}
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines and "data" in lines:
            out.setdefault(lines["event"], []).append(json.loads(lines["data"]))
    return out


def test_report_scope_and_local_ask_include_longitudinal_values_only(
    labs_client: TestClient, labs_person: dict, labs_member: TestClient
) -> None:
    pid = labs_person["id"]
    first = add_entry(labs_client, pid, "2024-06-01", [("hb", "13,2", "g/dl", "12-16"), ("crp", "2,3", "mg/l", "< 5")])
    add_entry(labs_client, pid, "2026-03-01", [("hb", "14,2", "g/dl", "12-16"), ("creatinine", "1,1", "mg/dl", "< 1")])
    pending = add_entry(labs_client, pid, "2025-01-01", [("hb", "15,8", "g/dl", "12-16")])
    pending_id = pending["values"][0]["id"]
    assert labs_client.patch(f"/api/v1/labs/values/{pending_id}", json={"verified": False}).status_code == 200
    add_entry(labs_client, pid, "2023-01-01", [("hb", "10,1", "g/dl", "12-16")])
    other = create_person(labs_client, "Andere Beispielperson")
    add_entry(labs_client, other["id"], "2024-06-01", [("hb", "17,1", "g/dl", "12-16")])
    params = {"person_id": pid, "date_from": "2024-01-01", "date_to": "2026-12-01"}
    response = labs_client.get("/api/v1/labs/report/scope", params=params)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "total": 4,
        "included": 4,
        "omitted": 0,
        "parameters": 3,
        "includedParameters": 3,
        "dates": 2,
        "includedDates": 2,
        "from": "2024-06-01",
        "to": "2026-03-01",
    }
    assert labs_member.get("/api/v1/labs/report/scope", params=params).status_code == 403
    assert labs_client.get("/api/v1/labs/report/scope", params={**params, "code": "crp"}).json()["total"] == 1
    assert labs_client.get("/api/v1/labs/report/scope", params={**params, "code": "unknown"}).json()["total"] == 0
    assert labs_client.get("/api/v1/labs/report/scope", params={**params, "date_to": "2020-01-01"}).status_code == 400

    # Creating a report must not archive the user's existing active chat.
    regular = labs_client.post("/api/v1/thea/threads", json={"personId": pid}).json()
    add_local_provider(labs_client)
    ctx = _context(pid, range={"from": "2024-01-01", "to": "2026-12-01"})
    body = {"context": ctx, "message": "Schreibe einen Bericht."}
    with FakeLLM(openai_reply("CRP ist mit 2,3 mg/l dokumentiert [Q3][Q1].")).installed() as fake:
        answer = labs_client.post("/api/v1/thea/ask", json=body)
    assert answer.status_code == 200, answer.text
    evts = _events(answer.text)
    assert evts["done"][0]["status"] == "done"
    thread_id = evts["done"][0]["threadId"]
    threads = {t["id"]: t for t in labs_client.get("/api/v1/thea/threads", params={"person_id": pid}).json()}
    assert not threads[regular["id"]]["archived"] and threads[thread_id]["archived"]
    assert threads[thread_id]["title"] == "Laborbericht"
    system = fake.bodies()[0]["messages"][0]["content"]
    assert "MODUS LABORBERICHT" in system and "120 Wörter" not in system
    assert "Keine individuellen Behandlungs-" in system and "[Qn]" in system
    assert "Bestätigte Messwerte in der gewählten Auswahl: 4; einbezogen: 4;" in system
    for value in ("13,2", "14,2", "2,3", "1,1", "01.06.2024", "01.03.2026", "Labor Beispielstadt"):
        assert value in system
    for value in ("15,8", "10,1", "17,1"):
        assert value not in system
    assert fake.bodies()[0]["max_tokens"] >= 2000
    sources = evts["sources"][0]
    crp_id = next(v["id"] for v in first["values"] if v["code"] == "crp")
    assert any(s["ref"]["url"] == f"/labs/crp?observation={crp_id}" for s in sources)
    assert any(s["ref"]["url"] == "/labs/compare" for s in sources)

    # Same isolated thread keeps follow-up history, never falls back to the
    # active ordinary thread or another person's conversation.
    with FakeLLM(openai_reply("Gern.")).installed() as followup:
        answer = labs_client.post(
            "/api/v1/thea/ask", json={**body, "message": "Noch eine Frage", "threadId": thread_id}
        )
    assert answer.status_code == 200
    assert [m["role"] for m in followup.bodies()[0]["messages"]] == ["system", "user", "assistant", "user"]
    assert labs_client.post("/api/v1/thea/ask", json={**body, "threadId": regular["id"]}).status_code == 404
    assert (
        labs_client.post(
            "/api/v1/thea/ask", json={**body, "context": _context(other["id"]), "threadId": thread_id}
        ).status_code
        == 404
    )


def test_report_cloud_preview_binds_scope_to_exact_payload(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2024-01-01", [("hb", "13,2", "g/dl", "12-16")])
    add_entry(labs_client, pid, "2025-01-01", [("crp", "1,3", "mg/l", "< 5")])
    add_cloud_provider(labs_client)
    body = {"context": _context(pid), "message": "Schreibe einen Bericht."}
    assert labs_client.post("/api/v1/thea/ask", json=body).status_code == 403
    set_local_only(labs_client, False)
    assert labs_client.post("/api/v1/thea/ask", json=body).status_code == 428
    response = labs_client.post("/api/v1/thea/ask/preview", json=body)
    assert response.status_code == 201, response.text
    view = response.json()
    preview = view["preview"]
    saved = {**body, "threadId": view["threadId"], "previewId": preview["id"], "previewSha256": preview["sha256"]}
    changed = labs_client.post(
        "/api/v1/thea/ask", json={**saved, "context": _context(pid, range={"from": "2025-01-01", "to": None})}
    )
    assert changed.status_code == 409, changed.text
    changed = labs_client.post(
        "/api/v1/thea/ask",
        json={**saved, "context": _context(pid, entities=[{"type": "observation_code", "id": "hb"}])},
    )
    assert changed.status_code == 409, changed.text
    changed_view = labs_client.post("/api/v1/thea/ask", json={**saved, "context": _context(pid, viewText="Other view")})
    assert changed_view.status_code == 409, changed_view.text
    with FakeLLM(anthropic_reply("Messungen sind dokumentiert [Q1].")).installed() as fake:
        answer = labs_client.post("/api/v1/thea/ask", json=saved)
    assert answer.status_code == 200, answer.text
    assert json.loads(fake.content_requests[0].content) == json.loads(preview["payloadText"])


def test_sampling_is_deterministic_and_represents_each_parameter_first_and_last() -> None:
    base = datetime(2020, 1, 1, tzinfo=UTC)
    values = [
        Observation(id=f"{code}:{i}", code=code, effective_at=base + timedelta(days=i), value_num=float(i))
        for i in range(120)
        for code in ("hb", "crp", "creatinine")
    ]
    selected = sample_observations(values)
    assert len(selected) == 240
    ids = {v.id for v in selected}
    assert ids == {v.id for v in sample_observations(values)}
    for code in ("hb", "crp", "creatinine"):
        assert {f"{code}:0", f"{code}:119"} <= ids
        assert sum(v.code == code for v in selected) == 80
