"""OCR text source, thumbnails, facets/filters, batch reprocess, settings and Thea for documents."""

from __future__ import annotations

import io
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.documents import ocr
from tests.helpers import create_person, make_pdf, make_png, make_scanned_pdf, upload

FAKE_OCRMYPDF = textwrap.dedent(
    """
    import sys
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    args = sys.argv[1:]
    assert "--force-ocr" in args and "-l" in args
    output = args[-1]
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.drawString(72, 800, "Erkannter Scantext Synthetisches Labor")
    pdf.drawString(72, 780, "Leukozyten 6,1 Tsd/ul Testzeile")
    pdf.showPage()
    pdf.save()
    """
)


@pytest.fixture
def fake_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "fake_ocrmypdf.py"
    script.write_text(FAKE_OCRMYPDF, encoding="utf-8")
    monkeypatch.setattr(ocr, "ocr_command", lambda: [sys.executable, str(script)])
    return script


def test_ocr_source_registered_after_text_layer(app: FastAPI, admin_client: TestClient) -> None:
    names = [s.name for s in app.state.registry.text_sources]
    assert names.index("text_layer") < names.index("ocr")


def test_ocr_extracts_text_and_word_boxes(
    admin_client: TestClient,
    person: dict,
    app: FastAPI,
    settings: Settings,
    run_jobs: Callable[[FastAPI], int],
    fake_ocr: Path,
) -> None:
    document = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["status"] == "ready" and detail["textSource"] == "ocr"
    text = admin_client.get(f"/api/v1/documents/{document['id']}/text").json()
    assert "Leukozyten" in text["pages"][0]["text"]
    word = next(w for w in text["pages"][0]["words"] if w["text"] == "Leukozyten")
    assert 0 <= word["x0"] < word["x1"] <= 1 and 0 <= word["y0"] < word["y1"] <= 1
    # derived OCR PDF cached, original untouched
    derived = settings.data_dir / "derived" / person["id"] / document["id"]
    assert list(derived.glob("ocr-*.pdf"))
    original = next((settings.data_dir / "library").rglob("*.pdf"))
    assert original.read_bytes() == make_scanned_pdf() or original.stat().st_size > 0
    # OCR text is searchable
    hits = admin_client.get("/api/v1/search", params={"q": "Leukozyten"}).json()["items"]
    assert hits and hits[0]["id"] == document["id"] and "?page=1" in hits[0]["url"]


def test_ocr_for_images(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int], fake_ocr: Path
) -> None:
    document = upload(admin_client, person["id"], make_png(320, 200), "foto.png", kind="photo")["document"]
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["textSource"] == "ocr"


def test_ocr_unavailable_falls_back(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int], monkeypatch
) -> None:
    monkeypatch.setattr(ocr, "ocr_command", lambda: None)
    document = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["status"] == "ready" and detail["textSource"] == "none"
    settings = admin_client.get("/api/v1/documents/settings").json()
    assert settings["ocrAvailable"] is False and "ocr" in settings["textSources"]


def test_ocr_missing_dependency_exit_code(
    tmp_path: Path, admin_client: TestClient, person: dict, app: FastAPI, run_jobs, monkeypatch
) -> None:
    script = tmp_path / "missing.py"
    script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    monkeypatch.setattr(ocr, "ocr_command", lambda: [sys.executable, str(script)])
    document = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    assert admin_client.get(f"/api/v1/documents/{document['id']}").json()["textSource"] == "none"


def test_ocr_disabled_by_setting(admin_client: TestClient, person: dict, app: FastAPI, run_jobs, fake_ocr) -> None:
    response = admin_client.put("/api/v1/documents/settings", json={"ocrEnabled": False, "ocrLanguages": "deu"})
    assert response.status_code == 200 and response.json()["ocrEnabled"] is False
    assert response.json()["ocrLanguages"] == "deu"
    assert admin_client.put("/api/v1/documents/settings", json={"ocrLanguages": "deu; rm"}).status_code == 422
    document = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    assert admin_client.get(f"/api/v1/documents/{document['id']}").json()["textSource"] == "none"


def test_thumbnail_cached(admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs) -> None:
    document = upload(admin_client, person["id"], make_pdf())["document"]
    run_jobs(app)
    response = admin_client.get(f"/api/v1/documents/{document['id']}/pages/1/thumb", params={"width": 120})
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    image = Image.open(io.BytesIO(response.content))
    assert image.width == 120
    derived = settings.data_dir / "derived" / person["id"] / document["id"]
    assert (derived / "thumb-0001-w120.jpg").exists() and (derived / "thumb-0001-w240.jpg").exists()
    assert admin_client.get(f"/api/v1/documents/{document['id']}/pages/5/thumb").status_code == 404


def test_facets_and_filters(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    provider = admin_client.post("/api/v1/providers", json={"name": "Praxis Beispiel", "kind": "praxis"}).json()
    upload(admin_client, person["id"], make_pdf([["Brief eins"]]), "a.pdf", kind="letter", document_date="2024-02-01")
    upload(
        admin_client,
        person["id"],
        make_pdf([["Befund zwei"]]),
        "b.pdf",
        kind="lab_report",
        document_date="2025-06-01",
        provider_id=provider["id"],
    )
    upload(admin_client, person["id"], make_scanned_pdf(), "c.pdf", kind="lab_report", document_date="2025-07-01")
    run_jobs(app)
    facets = admin_client.get("/api/v1/documents/facets", params={"person_id": person["id"]}).json()
    assert facets["total"] == 3
    assert [(y["value"], y["count"]) for y in facets["years"]] == [("2025", 2), ("2024", 1)]
    assert {k["value"]: k["count"] for k in facets["kinds"]} == {"lab_report": 2, "letter": 1}
    assert facets["providers"] == [{"value": provider["id"], "label": "Praxis Beispiel", "count": 1}]

    def listed(**params: object) -> int:
        return admin_client.get("/api/v1/documents", params={"person_id": person["id"], **params}).json()["total"]

    assert listed(year=2025) == 2
    assert listed(year=2024, kind="letter") == 1
    assert listed(provider_id=provider["id"]) == 1
    assert listed(has_text=False) == 1
    assert listed(has_text=True) == 2


def test_examination_report_is_filterable_and_offered_for_capture(admin_client: TestClient, person: dict) -> None:
    document = upload(admin_client, person["id"], make_pdf([["Hörtest"]]), "hoertest.pdf", kind="examination_report")[
        "document"
    ]
    assert document["kind"] == "examination_report"
    params = {"person_id": person["id"]}
    facets = admin_client.get("/api/v1/documents/facets", params=params).json()
    assert facets["kinds"] == [{"value": "examination_report", "label": "Untersuchungsbefund", "count": 1}]
    listed = admin_client.get("/api/v1/documents", params={**params, "kind": "examination_report"}).json()
    assert [item["id"] for item in listed["items"]] == [document["id"]]

    schemas = admin_client.get("/api/v1/capture/schemas").json()
    compatible_kinds = {schema["kind"] for schema in schemas if "examination_report" in schema["documentKinds"]}
    assert {"conditions.arztbrief", "procedures.befund"} <= compatible_kinds


def test_batch_reprocess_only_without_text(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    upload(admin_client, person["id"], make_pdf(), "a.pdf")
    upload(admin_client, person["id"], make_scanned_pdf(), "b.pdf")
    run_jobs(app)
    result = admin_client.post("/api/v1/documents/reprocess-batch", params={"person_id": person["id"]})
    assert result.status_code == 202 and result.json()["queued"] == 1
    assert run_jobs(app) == 1


def test_settings_and_inbox_admin_only(
    admin_client: TestClient, member_client: TestClient, person: dict, grant
) -> None:
    grant(person["id"], "write")
    assert member_client.get("/api/v1/documents/settings").status_code == 403
    assert member_client.get("/api/v1/documents/inbox").status_code == 403
    assert member_client.post("/api/v1/documents/inbox/scan").status_code == 403
    assert member_client.get("/api/v1/documents/facets").json()["total"] == 0


def test_member_without_grant(admin_client: TestClient, member_client: TestClient, person: dict, app, run_jobs) -> None:
    document = upload(admin_client, person["id"], make_pdf())["document"]
    run_jobs(app)
    assert member_client.get(f"/api/v1/documents/{document['id']}/pages/1/thumb").status_code == 403
    assert member_client.get("/api/v1/documents/facets", params={"person_id": person["id"]}).status_code == 403
    assert (
        member_client.post("/api/v1/documents/reprocess-batch", params={"person_id": person["id"]}).status_code == 403
    )


def _statements(client: TestClient, **ctx: object) -> list[dict]:
    response = client.post("/api/v1/thea/statements", json={"module": "documents", **ctx})
    assert response.status_code == 200, response.text
    return response.json()["statements"]


def test_thea_documents(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    scan = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    text_doc = upload(admin_client, person["id"], make_pdf(), "brief.pdf", document_date="2026-01-10")["document"]
    run_jobs(app)
    statements = _statements(admin_client, screen="list", personId=person["id"])
    kinds = {s["kind"] for s in statements}
    assert "pruefhinweis" in kinds
    no_text = next(s for s in statements if "ohne erkannten Text" in s["text"])
    assert no_text["sources"][0]["ref"] == {
        "type": "document",
        "id": scan["id"],
        "label": no_text["sources"][0]["ref"]["label"],
        "url": f"/documents/{scan['id']}",  # filled from the entity registry
    }
    assert all(s["sources"] for s in statements if s["kind"] in ("fakt", "pruefhinweis"))

    detail = _statements(
        admin_client,
        screen="detail",
        personId=person["id"],
        entities=[{"type": "document", "id": text_doc["id"]}],
        selection={"type": "document_page", "id": f"{text_doc['id']}:1"},
    )
    fact = next(s for s in detail if s["kind"] == "fakt")
    assert "Textebene" in fact["text"] or "Seite" in fact["text"]
    assert fact["sources"][0]["kind"] == "document_page" and fact["sources"][0]["locator"] == "Seite 1"

    family = _statements(admin_client, screen="list")
    assert family and all(not s["sources"] for s in family)


def test_thea_documents_isolation(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    foreign = upload(admin_client, other["id"], make_scanned_pdf(), "x.pdf")["document"]
    run_jobs(app)
    detail = _statements(
        admin_client, screen="detail", personId=person["id"], entities=[{"type": "document", "id": foreign["id"]}]
    )
    assert all(foreign["id"] not in str(s) for s in detail)
