from fastapi.testclient import TestClient

from tests.helpers import create_person, make_pdf, upload

ROOT = "/api/v1/ecg"
SYNTHETIC_CSV = b"time_ms,I_mV,II_mV\r\n0,0.12,0\r\n2,-0.01,0.3\r\n4,0.03,-0.2\r\n"


def _body(person_id: str, **extra) -> dict:
    return {"personId": person_id, "title": "EKG Synthetik", "kind": "resting", "performedOn": "2026-03-12", **extra}


def _create(client, person_id, **extra) -> dict:
    response = client.post(ROOT, json=_body(person_id, **extra))
    assert response.status_code == 201, response.text
    return response.json()


def test_archive_and_contracts(admin_client: TestClient, person: dict) -> None:
    client = admin_client
    pid = person["id"]
    first = _create(
        client, pid, heartRateBpm=72, qtcMs=400, qtcMethod="Synthetische Methode", findings="Zeile eins.\nZeile zwei."
    )
    older = _create(client, pid, kind="wearable", performedOn="2025-01-01")
    listed = client.get(ROOT, params={"person_id": pid}).json()
    assert [row["id"] for row in listed["items"]] == [first["id"], older["id"]]
    assert first["findings"] == "Zeile eins.\nZeile zwei."
    assert first["qrsMs"] is None
    assert client.post(ROOT, json=_body(pid, kind="invalid")).status_code == 422
    assert client.post(ROOT, json=_body(pid, heartRateBpm=-1)).status_code == 422
    assert client.put(f"{ROOT}/{first['id']}", json={"title": "x"}).status_code == 422
    body = _body(pid, title="EKG Verlauf", heartRateBpm=75)
    body.pop("personId")
    updated = client.put(f"{ROOT}/{first['id']}", json=body)
    assert updated.status_code == 200 and updated.json()["heartRateBpm"] == 75

    timeline = client.get("/api/v1/timeline", params={"person_id": pid}).json()["items"]
    assert any(event["url"] == f"/ecg/{first['id']}" for event in timeline)
    thea = client.post(
        "/api/v1/thea/statements",
        json={
            "module": "ecg",
            "screen": "detail",
            "personId": pid,
            "selection": {"type": "ecg_exam", "id": first["id"]},
        },
    ).json()["statements"]
    assert thea and thea[0]["sources"][0]["ref"]["id"] == first["id"]
    assert "12.03.2026" in thea[0]["text"]
    summary = client.get(f"/api/v1/summary/{pid}", params={"purpose": "doctor_visit"}).json()
    assert any(section["key"] == "ecg" for section in summary["sections"])
    searched = client.get("/api/v1/search", params={"q": "EKG Verlauf", "person_id": pid}).json()
    assert any(hit["id"] == first["id"] for hit in searched["items"])
    export = client.get("/api/v1/export", params={"person_id": pid}).json()
    assert len(export["modules"]["ecg"]["ecg_exam"]) == 2


def test_waveform_and_documents(admin_client: TestClient, person: dict) -> None:
    client = admin_client
    pid = person["id"]
    entry = _create(client, pid)
    path = f"{ROOT}/{entry['id']}"
    assert client.get(path + "/waveform").status_code == 404
    for bad in (b"time_ms,I\n0,1\n2,1", b"time_ms,I_mV\n0,1\n0,2", b"time_ms,I_mV\n0,1\n2,nan", b"time_ms,I_mV\n0,1"):
        assert client.put(path + "/waveform", files={"file": ("bad.csv", bad, "text/csv")}).status_code == 400
    valid = client.put(path + "/waveform", files={"file": ("synthetic.csv", SYNTHETIC_CSV, "text/csv")})
    assert valid.status_code == 200, valid.text
    assert valid.json()["waveformSampleCount"] == 3
    assert "waveformCsv" not in valid.json()
    assert client.get(path + "/waveform").json() == {
        "timeMs": [0, 2, 4],
        "leads": {"I": [0.12, -0.01, 0.03], "II": [0, 0.3, -0.2]},
    }
    assert client.get(path + "/waveform/file").content == SYNTHETIC_CSV
    assert client.put(path + "/waveform", files={"file": ("new.csv", SYNTHETIC_CSV, "text/csv")}).status_code == 400
    other = create_person(client, "Andere Beispielperson")
    doc = upload(client, pid, make_pdf([["EKG Synthetik"]]), kind="other")["document"]
    foreign = upload(client, other["id"], make_pdf([["Fremder Befund"]]), kind="other")["document"]
    assert client.post(path + "/reports", json={"documentId": foreign["id"]}).status_code == 400
    linked = client.post(path + "/reports", json={"documentId": doc["id"]})
    assert linked.status_code == 201 and linked.json()["reports"][0]["id"] == doc["id"]
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
    assert client.get(f"/api/v1/documents/{doc['id']}").status_code == 200


def test_person_access(admin_client: TestClient, person: dict, member_client: TestClient, grant) -> None:
    pid = person["id"]
    exam = _create(admin_client, pid)
    path = f"{ROOT}/{exam['id']}"
    assert member_client.get(path).status_code == 403
    assert member_client.get(path + "/waveform/file").status_code == 403
    grant(pid, "read")
    assert member_client.get(path).status_code == 200
    assert member_client.delete(path).status_code == 403
    assert (
        member_client.put(path + "/waveform", files={"file": ("synthetic.csv", SYNTHETIC_CSV, "text/csv")}).status_code
        == 403
    )
