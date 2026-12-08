"""AI summary of a document: quote checks, boundaries, local job with correction round, cloud only with preview,
"Nur lokal", access rights, stale detection. Synthetic documents only."""

from __future__ import annotations

import json
from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import FakeLLM, add_cloud_provider, add_local_provider, openai_reply, set_local_only
from app.core.documents.models import DocumentPage
from app.core.documents.summary import build_index, find_quote, normalize, validate
from tests.helpers import make_pdf, make_scanned_pdf, upload

PAGE_1 = [
    "Radiologie am Stadtpark - Synthetischer Befund",
    "MRT rechtes Knie vom 18.06.2026",
    "Befund: Innenmeniskus mit horizontaler Signalanhebung im Hinterhorn.",
    "Gelenkerguss 4 mm.",
]
PAGE_2 = ["Beurteilung: Verdacht auf Innenmeniskusriss im Hinterhorn.", "Kein Knochenmarkoedem."]

GOOD_REPLY = {
    "summary": "MRT-Befund des rechten Knies von der Radiologie am Stadtpark. Im Befund steht „Verdacht auf "
    "Innenmeniskusriss im Hinterhorn“.",
    "points": [
        {
            "text": "Am Innenmeniskus (innere Knorpelscheibe) wurde eine Signalanhebung gesehen.",
            "page": 1,
            "quote": "Innenmeniskus mit horizontaler Signalanhebung im Hinterhorn",
        },
        {"text": "Der Gelenkerguss misst 4 mm.", "page": 1, "quote": "Gelenkerguss 4 mm."},
        {"text": "Die Beurteilung nennt einen Verdacht.", "page": 2, "quote": "Das steht nirgends im Text"},
    ],
}


# --- unit: quote search and validation -----------------------------------------------------------
def test_normalize_joins_hyphenation_and_keeps_index() -> None:
    norm, index = normalize("Innen-\nmeniskus  mit\n„Riss“")
    assert norm == 'innenmeniskus mit "riss"'
    assert len(norm) == len(index)


def test_find_quote_exact_near_and_missing() -> None:
    pages = {1: "\n".join(PAGE_1), 2: "\n".join(PAGE_2)}
    index = build_index(pages)
    assert find_quote("gelenkerguss 4 MM", index) == (1, "Gelenkerguss 4 mm")
    page, passage = find_quote("Verdacht auf einen Innenmeniskusriss im Hinterhorn", index, 2) or (0, "")
    assert page == 2 and passage in pages[2]  # near match -> verbatim passage of the document
    assert find_quote("Kreuzband gerissen", index) is None


def test_validate_drops_judgements_and_unbacked_points() -> None:
    pages = {1: "\n".join(PAGE_1), 2: "\n".join(PAGE_2)}
    allowed = "\n".join(PAGE_1 + PAGE_2)
    data = {
        "summary": "MRT des rechten Knies. Das ist harmlos. Im Befund steht „Verdacht auf Innenmeniskusriss im "
        "Hinterhorn“.",
        "points": [
            *GOOD_REPLY["points"],
            {"text": "Es besteht Verdacht auf einen Riss.", "page": 2, "quote": "Verdacht auf Innenmeniskusriss"},
            {"text": "Der Erguss misst 17 mm.", "page": 1, "quote": "Gelenkerguss 4 mm."},
        ],
    }
    outcome = validate(data, pages, allowed, "de")
    assert "harmlos" not in outcome.summary
    assert "„Verdacht auf Innenmeniskusriss im Hinterhorn“" in outcome.summary  # attributed quote is allowed
    texts = [p["text"] for p in outcome.points]
    assert "Die Beurteilung nennt einen Verdacht." not in texts  # quote not in the document
    assert "Es besteht Verdacht auf einen Riss." not in texts  # own suspicion
    assert "Der Erguss misst 17 mm." in texts and any("17" in w for w in outcome.warnings)  # kept with a warning
    assert outcome.points[0] == {
        "text": "Am Innenmeniskus (innere Knorpelscheibe) wurde eine Signalanhebung gesehen.",
        "page": 1,
        "quote": "Innenmeniskus mit horizontaler Signalanhebung im Hinterhorn",
    }
    assert outcome.problems  # material for the correction round


# --- API -------------------------------------------------------------------------------------------
def _document(client: TestClient, app: FastAPI, run_jobs: Callable[[FastAPI], int], person_id: str) -> dict:
    document = upload(client, person_id, make_pdf([PAGE_1, PAGE_2]), "mrt-knie.pdf", kind="imaging_report")
    run_jobs(app)
    return document["document"]


def test_local_summary_job_with_correction_round(
    admin_client: TestClient, app: FastAPI, person: dict, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = _document(admin_client, app, run_jobs, person["id"])
    url = f"/api/v1/documents/{document['id']}/summary"
    off = admin_client.get(url).json()
    assert off["summary"] is None and off["ai"]["available"] is False and off["hasText"] is True
    assert admin_client.post(url, json={}).json()["detail"]["code"] == "ai_off"

    add_local_provider(admin_client)
    state = admin_client.get(url).json()
    assert state["ai"] == {
        "available": True,
        "requiresPreview": False,
        "blocked": False,
        "provider": "LM Studio Test",
        "model": "local-model",
        "isLocal": True,
    }
    bad = {"summary": "Ein Knie-MRT. Das ist gefährlich.", "points": []}
    fake = FakeLLM().queue(openai_reply(json.dumps(bad)), openai_reply(json.dumps(GOOD_REPLY)))
    with fake.installed():
        queued = admin_client.post(url, json={})
        assert queued.status_code == 202 and queued.json()["state"] == "queued"
        run_jobs(app)
    assert len(fake.content_requests) == 2  # one correction round
    first = fake.bodies()[0]
    prompt = first["messages"][-1]["content"]
    assert "--- Seite 2 ---" in prompt and "Gelenkerguss 4 mm." in prompt
    assert "Bitte überarbeite deine Antwort" in fake.bodies()[1]["messages"][-1]["content"]

    ready = admin_client.get(url).json()["summary"]
    assert ready["state"] == "ready" and ready["stale"] is False and ready["isLocal"] is True
    assert ready["summary"].startswith("MRT-Befund des rechten Knies")
    assert [p["page"] for p in ready["points"]] == [1, 1]  # the unbacked third point is dropped
    assert ready["model"] == "local-model"

    # the text is recognised again with a different result -> stale
    with app.state.db.session() as session:
        page = session.query(DocumentPage).filter_by(document_id=document["id"], page_no=2).one()
        page.text = "Beurteilung: anderer Text."
        session.commit()
    assert admin_client.get(url).json()["summary"]["stale"] is True

    assert admin_client.delete(url).status_code == 204
    assert admin_client.get(url).json()["summary"] is None


def test_rejected_when_nothing_passes(
    admin_client: TestClient, app: FastAPI, person: dict, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = _document(admin_client, app, run_jobs, person["id"])
    url = f"/api/v1/documents/{document['id']}/summary"
    add_local_provider(admin_client)
    bad = {"summary": "Das ist harmlos.", "points": [{"text": "Alles gut.", "page": 1, "quote": "erfunden"}]}
    fake = FakeLLM(openai_reply(json.dumps(bad)))
    with fake.installed():
        admin_client.post(url, json={})
        run_jobs(app)
    summary = admin_client.get(url).json()["summary"]
    assert summary["state"] == "error" and summary["error"] == "rejected" and summary["summary"] == ""


def test_cloud_needs_preview_and_local_only_blocks(
    admin_client: TestClient, app: FastAPI, person: dict, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = _document(admin_client, app, run_jobs, person["id"])
    url = f"/api/v1/documents/{document['id']}/summary"
    add_cloud_provider(admin_client)
    set_local_only(admin_client, True)
    blocked = admin_client.get(url).json()["ai"]
    assert blocked["available"] is False and blocked["blocked"] is True
    assert admin_client.post(url, json={}).status_code == 403

    set_local_only(admin_client, False)
    assert admin_client.get(url).json()["ai"]["requiresPreview"] is True
    assert admin_client.post(url, json={}).status_code == 428
    preview = admin_client.post(f"{url}/preview").json()["preview"]
    assert preview["requiresConfirmation"] is True and "Gelenkerguss 4 mm." in preview["payloadText"]
    from app.core.ai.tests.fakes import anthropic_reply

    fake = FakeLLM(anthropic_reply(json.dumps(GOOD_REPLY)))
    with fake.installed():
        started = admin_client.post(url, json={"previewId": preview["id"], "previewSha256": preview["sha256"]})
        assert started.status_code == 202
        run_jobs(app)
    assert len(fake.content_requests) == 1  # no correction round for cloud: it would send an unseen payload
    assert json.loads(fake.content_requests[0].content) == json.loads(preview["payloadText"])
    summary = admin_client.get(url).json()["summary"]
    assert summary["state"] == "ready" and summary["isLocal"] is False
    # the third point of GOOD_REPLY has no backing quote and is dropped without a retry
    assert len(summary["points"]) == 2


def test_no_text_and_read_only_member(
    admin_client: TestClient,
    member_client: TestClient,
    grant: Callable[[str, str], None],
    app: FastAPI,
    person: dict,
    run_jobs: Callable[[FastAPI], int],
) -> None:
    add_local_provider(admin_client)
    scan = upload(admin_client, person["id"], make_scanned_pdf(), "scan.pdf")["document"]
    run_jobs(app)
    scan_url = f"/api/v1/documents/{scan['id']}/summary"
    assert admin_client.get(scan_url).json()["hasText"] is False
    assert admin_client.post(scan_url, json={}).json()["detail"]["code"] == "no_text"

    document = _document(admin_client, app, run_jobs, person["id"])
    url = f"/api/v1/documents/{document['id']}/summary"
    assert member_client.get(url).status_code == 403
    grant(person["id"], "read")
    assert member_client.get(url).status_code == 200
    assert member_client.post(url, json={}).status_code == 403
    assert member_client.delete(url).status_code == 403


def test_summary_goes_with_the_document(
    admin_client: TestClient, app: FastAPI, person: dict, run_jobs: Callable[[FastAPI], int]
) -> None:
    document = _document(admin_client, app, run_jobs, person["id"])
    url = f"/api/v1/documents/{document['id']}/summary"
    add_local_provider(admin_client)
    with FakeLLM(openai_reply(json.dumps(GOOD_REPLY))).installed():
        admin_client.post(url, json={})
        run_jobs(app)
    assert admin_client.get(url).json()["summary"]["state"] == "ready"
    assert admin_client.delete(f"/api/v1/documents/{document['id']}").status_code == 204
    from app.core.documents.models import DocumentSummary

    with app.state.db.session() as session:
        assert session.query(DocumentSummary).count() == 0
