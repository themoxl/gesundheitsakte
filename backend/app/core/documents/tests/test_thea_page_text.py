"""Thea and the opened document: page text goes into the chat facts (and the egress preview) only on the detail
screen, page in view first, bounded, with the pages left out named. Synthetic data only."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import add_cloud_provider, set_local_only
from app.core.documents import thea as documents_thea
from app.core.thea.contract import TheaEntityRef, TheaFact, TheaSource
from app.core.thea.persona import fact_line
from tests.helpers import make_pdf, upload

PAGE_ONE = ["Synthetische Klinik Musterstadt", "Entlassungsbrief Neurologie", "Hämoglobin 14,2 g/dl"]
PAGE_TWO = ["Seite zwei: MRT Schädel ohne Befund", "Leukozyten 6,1 Tsd/µl"]


@pytest.fixture
def letter(admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]) -> dict:
    document = upload(admin_client, person["id"], make_pdf([PAGE_ONE, PAGE_TWO]), kind="letter", title="Brief")
    assert run_jobs(app) == 1
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    return document["document"]


def preview_system(client: TestClient, person: dict, **context: object) -> str:
    body = {
        "context": {"module": "documents", "personId": person["id"], **context},
        "message": "Steht da etwas zum MRT?",
    }
    response = client.post("/api/v1/thea/ask/preview", json=body)
    assert response.status_code == 201, response.text
    return str(response.json()["preview"]["system"])


def test_the_opened_document_sends_its_page_text(admin_client: TestClient, person: dict, letter: dict) -> None:
    system = preview_system(admin_client, person, screen="detail", entities=[{"type": "document", "id": letter["id"]}])
    assert "Hämoglobin 14,2 g/dl" in system
    assert "MRT Schädel ohne Befund" in system
    assert "Seite 2" in system and "Seitentext" in system


def test_the_page_in_view_comes_first(admin_client: TestClient, person: dict, letter: dict) -> None:
    system = preview_system(
        admin_client,
        person,
        screen="detail",
        entities=[{"type": "document", "id": letter["id"]}],
        selection={"type": "document_page", "id": f"{letter['id']}:2"},
    )
    assert system.index("MRT Schädel") < system.index("Hämoglobin")


def test_lists_send_titles_only(admin_client: TestClient, person: dict, letter: dict) -> None:
    system = preview_system(admin_client, person, screen="list", entities=[{"type": "document", "id": letter["id"]}])
    assert "Brief" in system
    assert "Hämoglobin" not in system and "MRT Schädel" not in system


def test_long_documents_name_the_pages_left_out(
    admin_client: TestClient, person: dict, letter: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(documents_thea, "MAX_DOCUMENT_TEXT_CHARS", 40)
    system = preview_system(admin_client, person, screen="detail", entities=[{"type": "document", "id": letter["id"]}])
    assert "Synthetische Klinik" in system and " …" in system
    assert "MRT Schädel" not in system
    assert "Weitere Seiten nicht mitgeschickt (zu lang): 2" in system


def test_other_quotes_stay_short() -> None:
    ref = TheaEntityRef(type="person", id="p1", label="Laborbefund")
    fact = TheaFact(
        id="Q1",
        label="HbA1c",
        value="5,9",
        at=datetime(2026, 3, 12, tzinfo=UTC),
        source=TheaSource(id="Q1", kind="observation", ref=ref, excerpt="x" * 1000),
    )
    line = fact_line(fact, "de")
    assert 'Zitat: "' + "x" * 400 + '"' in line and "x" * 401 not in line
