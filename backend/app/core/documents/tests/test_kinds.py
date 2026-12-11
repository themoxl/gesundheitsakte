"""Kind "examination_report" and the text-based kind guess (upload "auto", suggestion, inbox); synthetic texts."""

from __future__ import annotations

import io
import itertools
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.documents import inbox
from app.core.documents.classify import guess_kind
from tests.helpers import make_pdf

_SHADES = itertools.count(100)


def make_jpeg() -> bytes:
    """A distinct small JPEG per call (same bytes would be a duplicate upload)."""
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200), (next(_SHADES) % 256, 200, 180)).save(buffer, "JPEG")
    return buffer.getvalue()


def upload(client: TestClient, person_id: str, data: bytes, filename: str, **form: str) -> dict:
    mime = "application/pdf" if filename.endswith(".pdf") else "image/jpeg"
    response = client.post(
        "/api/v1/documents", data={"person_id": person_id, **form}, files={"file": (filename, data, mime)}
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (
            "Tonaudiogramm rechts links\nFrequenz Hz 250 500 1000 2000 4000\nLuftleitung Knochenleitung dB HL",
            "examination_report",
        ),
        ("Lungenfunktionsprüfung\nSpirometrie FEV1 3,9 l  VC 4,8 l  Tiffeneau-Index 81 %", "examination_report"),
        ("Belastungs-\nEKG auf dem Fahrradergometer, maximale Belastung 175 W", "examination_report"),
        (
            "MVZ Labor\nUntersuchung Ergebnis Einheit Referenzbereich\nLeukozyten 6,1 Tsd/µl\nKreatinin 0,9 mg/dl",
            "lab_report",
        ),
        (
            "Sehr geehrte Frau Kollegin,\nwir berichten über Herrn Beispiel.\nDiagnosen: Hypertonie\n"
            "EKG: Sinusrhythmus. Labor: Kreatinin 0,9 mg/dl, TSH 1,2.\nMit freundlichen kollegialen Grüßen",
            "letter",
        ),
        ("Radiologie am Park\nMRT des rechten Kniegelenks, nativ, 1,5 Tesla", "imaging_report"),
        ("Arbeitsunfähigkeitsbescheinigung\nErstbescheinigung\narbeitsunfähig seit 01.02.2026", "sick_note"),
        ("Privatliquidation\nRechnungsnummer 2026-17\nGOÄ Ziffer 1, 5\nRechnungsbetrag 54,20 EUR", "invoice"),
        ("Bundeseinheitlicher Medikationsplan\nWirkstoff Handelsname Stärke\nDauermedikation", "medication_plan"),
        (
            "Internationale Bescheinigungen über Impfungen\nImpfpass\nImpfstoff Ch.-B. Tetanus Diphtherie",
            "vaccination_record",
        ),
    ],
)
def test_guess_kind(text: str, kind: str) -> None:
    guess = guess_kind(text)
    assert guess is not None and guess.kind == kind, guess
    assert guess.cues


@pytest.mark.parametrize(
    "text",
    ["", "Untersuchung vom 12.03.2026", "Befund", "Seite 1 von 2", "EKG: unauffällig. Rechnung folgt."],
)
def test_guess_kind_unclear_stays_open(text: str) -> None:
    assert guess_kind(text) is None


def test_title_and_file_name_count() -> None:
    hearing = guess_kind("", title="Hörtest beim HNO")
    assert hearing is not None and hearing.kind == "examination_report" and hearing.cues == ("Hörtest",)
    sight = guess_kind("", filename="2026-03-01_Sehtest_Optiker.jpg")
    assert sight is not None and sight.kind == "examination_report"
    assert guess_kind("", filename="PXL_20260301_101500123.jpg") is None


def test_upload_auto_sets_kind_after_processing(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    by_title = upload(admin_client, person["id"], make_jpeg(), "aufnahme.jpg", kind="auto", title="Hörtest")
    lab = upload(
        admin_client,
        person["id"],
        make_pdf([["Laborbefund", "Leukozyten 6,1 Tsd/µl", "Referenzbereich"]]),
        "a.pdf",
        kind="auto",
    )
    unclear = upload(admin_client, person["id"], make_pdf([["Synthetische Notiz ohne Hinweise"]]), "b.pdf", kind="auto")
    assert by_title["kind"] == "other" and by_title["kindAuto"] is False  # decided after text extraction
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{by_title['id']}").json()
    assert detail["kind"] == "examination_report" and detail["kindAuto"] is True and detail["kindSuggestion"] is None
    assert admin_client.get(f"/api/v1/documents/{lab['id']}").json()["kind"] == "lab_report"
    left = admin_client.get(f"/api/v1/documents/{unclear['id']}").json()
    assert left["kind"] == "other" and left["kindAuto"] is False and left["kindSuggestion"] is None
    # a person confirms or changes the kind: no longer "automatically recognised"
    patched = admin_client.patch(f"/api/v1/documents/{by_title['id']}", json={"kind": "examination_report"}).json()
    assert patched["kind"] == "examination_report" and patched["kindAuto"] is False


def test_auto_never_overrides_a_kind_set_meanwhile(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = upload(admin_client, person["id"], make_jpeg(), "a.jpg", kind="auto", title="Audiogramm")
    assert admin_client.patch(f"/api/v1/documents/{document['id']}", json={"kind": "letter"}).status_code == 200
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
    assert detail["kind"] == "letter" and detail["kindAuto"] is False


def test_explicit_kind_is_kept_and_other_gets_a_suggestion(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    kept = upload(admin_client, person["id"], make_jpeg(), "a.jpg", kind="photo", title="Hörtest")
    other = upload(admin_client, person["id"], make_jpeg(), "b.jpg", kind="other", title="Ohrentest links")
    run_jobs(app)
    detail = admin_client.get(f"/api/v1/documents/{kept['id']}").json()
    assert detail["kind"] == "photo" and detail["kindSuggestion"] is None
    detail = admin_client.get(f"/api/v1/documents/{other['id']}").json()
    assert detail["kind"] == "other" and detail["kindSuggestion"] == {"kind": "examination_report", "cues": ["Hörtest"]}
    admin_client.patch(f"/api/v1/documents/{other['id']}", json={"kind": "examination_report"})
    detail = admin_client.get(f"/api/v1/documents/{other['id']}").json()
    assert detail["kind"] == "examination_report" and detail["kindSuggestion"] is None
    facets = admin_client.get("/api/v1/documents/facets").json()["kinds"]
    assert {"value": "examination_report", "label": "Untersuchungsbefund", "count": 1} in facets


def test_unknown_upload_kind_rejected(admin_client: TestClient, person: dict) -> None:
    response = admin_client.post(
        "/api/v1/documents",
        data={"person_id": person["id"], "kind": "guess"},
        files={"file": ("a.jpg", make_jpeg(), "image/jpeg")},
    )
    assert response.status_code == 422


def test_inbox_auto(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs: Callable[[FastAPI], int]
) -> None:
    status = admin_client.put("/api/v1/documents/inbox", json={"kind": "auto"})
    assert status.status_code == 200 and status.json()["kind"] == "auto"
    with app.state.db.session() as session:
        inbox.scan_inbox(session, settle_seconds=0)  # creates the folders
    (settings.data_dir / "inbox" / person["slug"] / "scan_sehtest.pdf").write_bytes(make_pdf([["Visus rechts 1,0"]]))
    with app.state.db.session() as session:
        assert inbox.scan_inbox(session, settle_seconds=0).imported == 1
    run_jobs(app)
    items = admin_client.get("/api/v1/documents", params={"person_id": person["id"]}).json()["items"]
    assert [(d["kind"], d["kindAuto"]) for d in items] == [("examination_report", True)]
