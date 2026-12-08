"""Person access: member without grant -> 403 everywhere; read grant reads but cannot import/delete."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.modules.imaging.tests.util import series_by_name


def _routes(person_id: str, study_id: str, series_id: str) -> list[tuple[str, str, dict]]:
    frame = {"seriesId": series_id, "index": 0}
    return [
        ("GET", f"/api/v1/imaging/studies?person_id={person_id}", {}),
        ("GET", f"/api/v1/imaging/studies/{study_id}", {}),
        ("GET", f"/api/v1/imaging/studies/{study_id}/links", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}/info", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}/thumbnail", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}/frames/0", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}/frames/0/image", {}),
        ("GET", f"/api/v1/imaging/series/{series_id}/frames/0/preview", {}),
        (
            "POST",
            "/api/v1/imaging/ai/preview",
            {"json": {"personId": person_id, "studyId": study_id, "frames": [frame], "question": "Was ist zu sehen?"}},
        ),
        ("POST", "/api/v1/imaging/uploads", {"json": {"personId": person_id}}),
        ("PATCH", f"/api/v1/imaging/studies/{study_id}", {"json": {"title": "x"}}),
        ("DELETE", f"/api/v1/imaging/studies/{study_id}", {}),
    ]


def test_member_without_grant_gets_403(member_client: TestClient, person: dict, imported: dict) -> None:
    series = series_by_name(imported, "T2 tra")
    for method, url, kwargs in _routes(person["id"], imported["id"], series["id"]):
        response = member_client.request(method, url, **kwargs)
        assert response.status_code == 403, (method, url, response.status_code)
        assert response.json()["detail"]["code"] == "person_access_denied"
    blocked = member_client.post(
        "/api/v1/imaging/imports",
        data={"person_id": person["id"]},
        files={"files": ("cd.zip", b"PK\x03\x04", "application/zip")},
    )
    assert blocked.status_code == 403


def test_read_grant_can_view_but_not_write(member_client: TestClient, person: dict, imported: dict, grant) -> None:
    grant(person["id"], "read")
    series = series_by_name(imported, "T2 tra")
    assert member_client.get(f"/api/v1/imaging/studies/{imported['id']}").status_code == 200
    assert member_client.get(f"/api/v1/imaging/series/{series['id']}/frames/0").status_code == 200
    assert member_client.post("/api/v1/imaging/uploads", json={"personId": person["id"]}).status_code == 403
    assert member_client.delete(f"/api/v1/imaging/studies/{imported['id']}").status_code == 403
    assert member_client.patch(f"/api/v1/imaging/studies/{imported['id']}", json={"title": "x"}).status_code == 403


def test_upload_session_belongs_to_its_creator(
    admin_client: TestClient, member_client: TestClient, person: dict, grant
) -> None:
    grant(person["id"], "write")
    upload = admin_client.post("/api/v1/imaging/uploads", json={"personId": person["id"]}).json()
    foreign = member_client.post(f"/api/v1/imaging/uploads/{upload['id']}/commit")
    assert foreign.status_code == 404
    own = member_client.post("/api/v1/imaging/uploads", json={"personId": person["id"]})
    assert own.status_code == 201
