from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from tests.helpers import make_pdf, make_png, make_scanned_pdf, upload


def test_upload_dedupe_extract_render(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs: Callable[[FastAPI], int]
) -> None:
    pdf = make_pdf([["Synthetisches Labor GmbH", "Hämoglobin 14,2 g/dl"], ["Seite zwei Leukozyten 6,1"]])
    result = upload(admin_client, person["id"], pdf, title="Labor Synth", document_date="2026-03-12")
    assert result["duplicate"] is False
    document = result["document"]
    assert document["status"] == "pending" and document["mime"] == "application/pdf"

    stored = settings.data_dir / "library" / "anna-beispiel" / "2026"
    files = list(stored.iterdir())
    assert len(files) == 1 and files[0].name.startswith("2026-03-12_labor_labor-synth_")
    assert files[0].read_bytes() == pdf

    again = admin_client.post(
        "/api/v1/documents",
        data={"person_id": person["id"], "kind": "lab_report"},
        files={"file": ("copy.pdf", pdf, "application/pdf")},
    )
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert again.json()["document"]["id"] == document["id"]

    assert run_jobs(app) == 1
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["status"] == "ready" and detail["textSource"] == "text_layer" and detail["pageCount"] == 2
    assert all(p["hasText"] for p in detail["pages"])

    text = admin_client.get(f"/api/v1/documents/{document['id']}/text").json()
    assert "Hämoglobin 14,2" in text["pages"][0]["text"]
    word = next(w for w in text["pages"][0]["words"] if w["text"] == "Hämoglobin")
    assert 0 <= word["x0"] < word["x1"] <= 1 and 0 <= word["y0"] < word["y1"] <= 1

    image = admin_client.get(f"/api/v1/documents/{document['id']}/pages/1/image")
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    assert admin_client.get(f"/api/v1/documents/{document['id']}/pages/9/image").status_code == 404

    original = admin_client.get(f"/api/v1/documents/{document['id']}/file")
    assert original.status_code == 200 and original.content == pdf
    assert original.headers["content-type"] == "application/pdf"
    assert original.headers["content-disposition"].startswith("inline;")
    forced = admin_client.get(f"/api/v1/documents/{document['id']}/file", params={"download": "true"})
    assert forced.headers["content-disposition"].startswith("attachment;")

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    assert timeline["items"][0]["ref"]["id"] == document["id"]
    assert admin_client.get("/api/v1/search", params={"q": "Leukozyten"}).json()["total"] == 1


def test_scan_without_text_layer(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["status"] == "ready" and detail["textSource"] == "none" and detail["pageCount"] == 1


def test_custom_text_source_hook(make_app, settings: Settings, run_jobs: Callable[[FastAPI], int]) -> None:
    """OCR/vision plugins add text sources without touching documents code."""
    from app.core.documents.contract import PageText, TextExtraction, TextSourceInput
    from app.plugins import Plugin
    from tests.helpers import ORIGIN, PASSWORD, create_person

    class FakeOcr:
        name = "ocr"
        priority = 50

        def supports(self, doc: TextSourceInput) -> bool:
            return True

        def extract(self, doc: TextSourceInput) -> TextExtraction:
            assert doc.render_page(1, 100).exists()
            return TextExtraction(source="ocr", pages=[PageText(page_no=1, text="Erkannter Text aus OCR " * 3)])

    app = make_app(extra_plugins=[Plugin(name="fakeocr", text_sources=[FakeOcr()])])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        person = create_person(client)
        document = upload(client, person["id"], make_png(), "foto.png", kind="photo")["document"]
        run_jobs(app)
        detail = client.get(f"/api/v1/documents/{document['id']}").json()
        assert detail["textSource"] == "ocr" and detail["status"] == "ready"
        assert client.get(f"/api/v1/documents/{document['id']}/file").headers["content-type"] == "image/png"


def test_unsupported_and_access(
    admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable[[str, str], None]
) -> None:
    bad = admin_client.post(
        "/api/v1/documents",
        data={"person_id": person["id"]},
        files={"file": ("x.exe", b"MZ\x90\x00binary", "application/octet-stream")},
    )
    assert bad.status_code == 415 and bad.json()["detail"]["code"] == "unsupported_file_type"
    document = upload(admin_client, person["id"], make_pdf())["document"]
    assert member_client.get(f"/api/v1/documents/{document['id']}").status_code == 403
    assert member_client.get("/api/v1/documents").json()["total"] == 0
    grant(person["id"], "read")
    assert member_client.get("/api/v1/documents").json()["total"] == 1
    assert member_client.delete(f"/api/v1/documents/{document['id']}").status_code == 403


def test_delete_removes_original(admin_client: TestClient, person: dict, settings: Settings) -> None:
    document = upload(admin_client, person["id"], make_pdf())["document"]
    files = list(Path(settings.data_dir / "library").rglob("*.pdf"))
    assert len(files) == 1
    assert admin_client.delete(f"/api/v1/documents/{document['id']}").status_code == 204
    assert not files[0].exists()
    assert admin_client.get(f"/api/v1/documents/{document['id']}").status_code == 404
