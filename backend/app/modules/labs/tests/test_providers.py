"""Contracts: timeline, Thea, export, search, summary, entity types, demo seeding."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.observations.models import Observation
from app.modules.labs.demo import seed_demo
from app.modules.labs.models import LabReport
from app.modules.labs.tests.helpers import add_entry
from tests.helpers import create_person


def statements(client: TestClient, person_id: str, screen: str, **extra) -> list[dict]:
    body = {"module": "labs", "screen": screen, "personId": person_id, **extra}
    response = client.post("/api/v1/thea/statements", json=body)
    assert response.status_code == 200, response.text
    return response.json()["statements"]


def test_timeline_one_entry_per_report_and_date(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    report = add_entry(labs_client, pid, "2026-03-12", [("hb", "13,1", "g/dl", None), ("crp", "2", "mg/l", None)])
    payload = {
        "lab_name": "Synthetisches Labor",
        "items": [
            {"raw_name": "Hb", "raw_value": "12,8", "raw_unit": "g/dl", "raw_date": "01.12.2025", "confirmed": True},
            {"raw_name": "Hb", "raw_value": "12,9", "raw_unit": "g/dl", "raw_date": "01.01.2026", "confirmed": True},
            {"raw_name": "Hb", "raw_value": "13,0", "raw_unit": "g/dl", "raw_date": "01.02.2026", "confirmed": False},
        ],
    }
    capture = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": "labs.lab_report", "payload": payload})
    labs_client.post(f"/api/v1/capture/{capture.json()['id']}/apply")
    events = labs_client.get("/api/v1/timeline", params={"person_id": pid, "modules": "labs"}).json()["items"]
    ids = {e["id"] for e in events}
    assert f"labs:lab_report:{report['id']}:2026-03-12" in ids
    assert len(events) == 3  # 2026-03-12 + two verified dates of the cumulative report; unverified date hidden
    entry = next(e for e in events if e["id"].endswith("2026-03-12"))
    assert entry["title"] == "Laborbefund · Labor Beispielstadt" and entry["summary"] == "2 Werte"
    assert entry["ref"]["type"] == "lab_report" and entry["precision"] == "date"
    ranged = labs_client.get(
        "/api/v1/timeline", params={"person_id": pid, "modules": "labs", "start": "2026-01-15T00:00:00Z"}
    ).json()
    assert len(ranged["items"]) == 1


def test_thea_trend_statements(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    for day, value in (("2023-03-01", "5,4"), ("2024-03-01", "5,7"), ("2025-03-01", "5,9")):
        add_entry(labs_client, pid, day, [("hba1c", value, "%", "4,0 - 5,6")])
    add_entry(labs_client, pid, "2025-04-01", [("hb", "13", "g/dl", "12 - 16")], lab="Labor Nord")
    found = statements(
        labs_client, pid, "trend", entities=[{"type": "observation_code", "id": "hba1c", "label": "HbA1c"}]
    )
    texts = [s["text"] for s in found]
    assert "HbA1c: 5,9 % am 01.03.2025, über dem Referenzbereich des Labors (4,0–5,6 %) [Q1]." in texts
    assert any("Die letzten 3 Werte sind gestiegen: 5,4 → 5,7 → 5,9 %" in t for t in texts)
    assert any(t.startswith("Letzte Messung vor ") for t in texts)  # > 12 months ago
    last = next(s for s in found if s["text"].startswith("HbA1c: 5,9"))
    assert last["kind"] == "fakt" and last["tone"] == "beachten" and last["sources"][0]["kind"] == "observation"
    trend = next(s for s in found if s["kind"] == "verlauf")
    assert [src["id"] for src in trend["sources"]] == ["Q1", "Q2", "Q3"]
    for statement in found:
        for word in ("krankhaft", "normal", "gefährlich", "Diagnose"):
            assert word not in statement["text"]


def test_thea_indeterminate_reference(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2026-03-12", [("hb", "<14", "g/dl", "12 - 16")])
    found = statements(labs_client, pid, "trend", entities=[{"type": "observation_code", "id": "hb"}])
    assert any("nicht eindeutig" in s["text"] for s in found)
    assert not any("im Referenzbereich" in s["text"] for s in statements(labs_client, pid, "matrix"))


def test_thea_matrix_unverified_and_derived(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(
        labs_client,
        pid,
        "2026-02-02",
        [("triglycerides", "180", "mg/dl", "< 150"), ("hdl", "45", "mg/dl", "> 40"), ("hb", "13", "g/dl", "12 - 16")],
    )
    found = statements(labs_client, pid, "matrix")
    day = next(s for s in found if "02.02.2026" in s["text"])
    assert day["text"].startswith("Am 02.02.2026 liegt 1 von 3 Werten außerhalb") and day["tone"] == "beachten"
    derived = statements(labs_client, pid, "trend", entities=[{"type": "lab_marker", "id": "tg_hdl_ratio"}])
    marker = next(s for s in derived if s["sources"] and s["sources"][0]["kind"] == "derived")
    assert "TG/HDL-Quotient am 02.02.2026: 4,00" in marker["text"]
    assert "triglycerides / hdl" in marker["sources"][0]["locator"] and marker["sources"][0]["excerpt"]
    payload = {"items": [{"raw_name": "Hb", "raw_value": "12", "raw_unit": "g/dl", "raw_date": "03.02.2026"}]}
    capture = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": "labs.lab_report", "payload": payload})
    labs_client.post(f"/api/v1/capture/{capture.json()['id']}/apply")
    pending = [s for s in statements(labs_client, pid, "matrix") if s["kind"] == "pruefhinweis"]
    assert pending and pending[0]["text"] == "1 Laborwert wartet auf deine Bestätigung [Q1]."


def test_thea_family_view_and_foreign_person(labs_client: TestClient, labs_person: dict) -> None:
    add_entry(labs_client, labs_person["id"], "2026-02-02", [("hb", "13", "g/dl", "12 - 16")])
    family = labs_client.post("/api/v1/thea/statements", json={"module": "labs", "screen": "matrix"}).json()
    assert family["statements"] == []
    other = create_person(labs_client, "Jonas Beispiel")
    found = statements(
        labs_client, other["id"], "trend", entities=[{"type": "observation_code", "id": "hb", "label": "Hb"}]
    )
    assert found == []  # no values of another person


def test_export_search_summary(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2026-03-12", [("hba1c", "5,9", "%", "4,0 - 5,6"), ("hb", "13,1", "g/dl", None)])
    export = labs_client.get("/api/v1/export", params={"person_id": pid}).json()["modules"]["labs"]
    assert len(export["labs_report"]) == 1 and len(export["labs_value"]) == 2
    row = next(r for r in export["labs_value"] if r["code"] == "hba1c")
    assert row["date"] == "2026-03-12" and row["value_num"] == 5.9 and row["ref_high"] == 5.6 and row["loinc"]

    hits = labs_client.get("/api/v1/search", params={"q": "hba1c"}).json()["items"]
    hit = next(h for h in hits if h["module"] == "labs" and h["type"] == "observation_code")
    assert hit["id"] == "hba1c" and hit["url"] == "/labs/hba1c" and hit["personId"] == pid
    hits = labs_client.get("/api/v1/search", params={"q": "Beispielstadt"}).json()["items"]
    assert any(h["type"] == "lab_report" for h in hits)

    summary = labs_client.get(f"/api/v1/summary/{pid}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "labs")
    item = next(i for i in section["items"] if i["label"] == "HbA1c")
    assert item["value"] == "5,9 %" and "Referenz 4,0–5,6 %" in item["detail"] and item["tone"] == "beachten"
    emergency = labs_client.get(f"/api/v1/summary/{pid}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "labs" for s in emergency["sections"])


def test_entities_resolve_for_notes_and_links(labs_client: TestClient, labs_person: dict) -> None:
    report = add_entry(labs_client, labs_person["id"], "2026-03-12", [("hb", "13,1", "g/dl", None)])
    note = labs_client.post("/api/v1/notes", json={"targetType": "lab_report", "targetId": report["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == labs_person["id"]
    value_note = labs_client.post(
        "/api/v1/notes", json={"targetType": "observation", "targetId": report["values"][0]["id"], "text": "y"}
    )
    assert value_note.status_code == 201


def test_seed_demo(labs_app: FastAPI, labs_client: TestClient) -> None:
    persons = {
        key: create_person(labs_client, name)["id"]
        for key, name in (("mara", "Mara Beispiel"), ("jonas", "Jonas Beispiel"), ("lina", "Lina Beispiel"))
    }
    today = date(2026, 12, 3)
    with labs_app.state.db.session() as session:
        seed_demo(session, persons, today)
        session.commit()
        first = session.scalar(select(func.count()).select_from(Observation))
        seed_demo(session, persons, today)  # idempotent
        session.commit()
        assert session.scalar(select(func.count()).select_from(Observation)) == first
        assert session.scalar(select(func.count()).select_from(LabReport)) >= 15
        assert first and first > 300
        latest = session.scalar(select(func.max(Observation.effective_at)))
        assert latest is not None and latest.date() < today
        assert session.scalar(select(func.min(Observation.effective_at))).date() < today - timedelta(days=5 * 365)
    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": persons["jonas"]}).json()
    assert len(matrix["dates"]) >= 7 and any(r["kind"] == "derived" for r in matrix["rows"])
    mara = labs_client.get("/api/v1/labs/stats", params={"person_id": persons["mara"]}).json()
    assert mara["unverified"] == 3
    lina = labs_client.get("/api/v1/labs/stats", params={"person_id": persons["lina"]}).json()
    assert lina["reports"] == 2
    ldl = labs_client.get("/api/v1/labs/series", params={"person_id": persons["jonas"], "code": "ldl"}).json()
    assert any(p["converted"] for p in ldl["points"])  # the external mmol/l report is shown in mg/dL


def test_seed_demo_tolerates_missing_persons_and_catalog(make_app) -> None:
    app = make_app()  # empty catalog
    with TestClient(app, base_url="http://127.0.0.1:8000"), app.state.db.session() as session:
        seed_demo(session, {}, date(2026, 12, 3))
        seed_demo(session, {"mara": "0" * 32}, date(2026, 12, 3))
        assert session.scalar(select(func.count()).select_from(Observation)) == 0
