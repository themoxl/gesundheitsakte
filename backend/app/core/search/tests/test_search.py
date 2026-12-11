"""FTS5 index over document text and notes: kept current, access-filtered, reindex (CLI + API)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.jobs.service import enqueue
from app.core.search import index
from app.core.search.plugin import REINDEX_JOB
from app.plugins import CliContext
from tests.helpers import create_person, make_pdf, other_connection_can_write, upload


def _search(client: TestClient, q: str, **params: object) -> dict:
    response = client.get("/api/v1/search", params={"q": q, **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_fts_query_builder() -> None:
    assert index.fts_query("Hämo glo") == '"hämo"* "glo"*'
    assert index.fts_query('"; DROP TABLE x --') == '"drop"* "table"* "x"*'
    assert index.fts_query("  ") is None


def test_document_text_and_meta_are_indexed(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    pdf = make_pdf([["Seite eins ohne Treffer"], ["Synthetisches Thrombozytenzahl Wort"]])
    document = upload(admin_client, person["id"], pdf, "befund.pdf", title="Laborbefund Synth")["document"]
    # metadata is indexed immediately (after_flush), page text after processing
    assert _search(admin_client, "Laborbef")["items"][0]["id"] == document["id"]
    assert _search(admin_client, "Thrombozyten")["total"] == 0
    run_jobs(app)
    hit = _search(admin_client, "thrombozyten")["items"][0]
    assert hit["id"] == document["id"] and hit["module"] == "documents"
    assert hit["url"].endswith("?page=2&q=thrombozyten") and hit["snippet"].startswith("S. 2:")
    assert 0 < hit["score"] <= 1
    # accents are folded (unicode61 remove_diacritics)
    assert _search(admin_client, "synthetisches")["total"] == 1

    admin_client.patch(f"/api/v1/documents/{document['id']}", json={"title": "Umbenannt Beispiel"})
    assert _search(admin_client, "Umbenannt")["total"] == 1
    assert admin_client.delete(f"/api/v1/documents/{document['id']}").status_code == 204
    assert _search(admin_client, "thrombozyten")["total"] == 0


def test_notes_indexed_and_updated(admin_client: TestClient, person: dict) -> None:
    note = admin_client.post(
        "/api/v1/notes",
        json={
            "targetType": "person",
            "targetId": person["id"],
            "text": "Frage zur Kontrolluntersuchung",
            "tags": ["arztfrage"],
        },
    ).json()
    hit = _search(admin_client, "kontrolluntersuchung")["items"][0]
    assert hit["type"] == "note" and hit["module"] == "notes" and hit["url"] == "/persons"
    assert _search(admin_client, "arztfrage")["total"] == 1  # tags are indexed
    admin_client.patch(
        f"/api/v1/notes/{note['id']}", json={"version": note["version"], "text": "Neuer Inhalt Beispielwort"}
    )
    assert _search(admin_client, "kontrolluntersuchung")["total"] == 0
    assert _search(admin_client, "beispielwort")["total"] == 1
    admin_client.delete(f"/api/v1/notes/{note['id']}")
    assert _search(admin_client, "beispielwort")["total"] == 0


def test_access_filter_and_person_scope(
    admin_client: TestClient, member_client: TestClient, person: dict, grant, app: FastAPI, run_jobs
) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    upload(admin_client, person["id"], make_pdf([["Gemeinsames Suchwort Anna"]]), "a.pdf")
    upload(admin_client, other["id"], make_pdf([["Gemeinsames Suchwort Ben"]]), "b.pdf")
    run_jobs(app)
    assert _search(admin_client, "suchwort")["total"] == 2
    assert _search(admin_client, "suchwort", person_id=other["id"])["total"] == 1
    assert _search(member_client, "suchwort")["total"] == 0
    grant(person["id"], "read")
    hits = _search(member_client, "suchwort")["items"]
    assert len(hits) == 1 and hits[0]["personId"] == person["id"]
    assert member_client.get("/api/v1/search", params={"q": "suchwort", "person_id": other["id"]}).status_code == 403
    assert _search(admin_client, "suchwort", modules="notes")["total"] == 0


def test_reindex_cli_and_api(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs, capsys
) -> None:
    upload(admin_client, person["id"], make_pdf([["Indexwort Beispiel"]]), "a.pdf")
    run_jobs(app)
    with app.state.db.session() as session:
        session.execute(text("DELETE FROM search_fts"))
        session.commit()
    assert _search(admin_client, "indexwort")["total"] == 0
    from app.core.search.plugin import _reindex_cli

    ctx = CliContext(settings=settings, registry=app.state.registry)
    try:
        assert _reindex_cli(None, ctx) == 0  # type: ignore[arg-type]
    finally:
        if ctx._db is not None:
            ctx._db.dispose()
    assert "1 Dokumente" in capsys.readouterr().out
    assert _search(admin_client, "indexwort")["total"] == 1

    assert admin_client.post("/api/v1/search/reindex").json() == {"documents": 1, "notes": 0}
    status = admin_client.get("/api/v1/search/status").json()
    assert status["fts"] is True and status["indexed"]["document"] == 1 and "documents" in status["providers"]


def test_reindex_job_commits_in_batches_and_is_complete(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs, monkeypatch
) -> None:
    """The rebuild releases the write lock between batches (uploads keep working) and still indexes everything."""
    for number in range(5):
        upload(admin_client, person["id"], make_pdf([[f"Stapelwort Nummer{number}"]]), f"d{number}.pdf")
    for number in range(3):
        admin_client.post(
            "/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "text": f"Notizwort {number}"}
        )
    run_jobs(app)
    monkeypatch.setattr(index, "REINDEX_BATCH", 2)
    could_write: list[bool] = []
    original = index.index_document

    def probed(session: Session, document: object) -> None:
        could_write.append(other_connection_can_write(settings.db_path))
        original(session, document)

    monkeypatch.setattr(index, "index_document", probed)
    with app.state.db.session() as session:
        enqueue(session, REINDEX_JOB, {}, target=("system", REINDEX_JOB))
        session.commit()
    assert run_jobs(app) == 1
    # batch 1 starts with DELETE (locked), batches 2 and 3 start after a commit
    assert could_write == [False, False, True, False, True]
    assert _search(admin_client, "stapelwort")["total"] == 5
    assert _search(admin_client, "notizwort")["total"] == 3
    status = admin_client.get("/api/v1/search/status").json()
    assert status["indexed"] == {"document": 5, "note": 3}


def test_reindex_admin_only(admin_client: TestClient, member_client: TestClient) -> None:
    assert member_client.post("/api/v1/search/reindex").status_code == 403
    assert member_client.get("/api/v1/search/status").status_code == 403


def test_orphan_rows_of_deleted_person_are_skipped(admin_client: TestClient, app: FastAPI, run_jobs) -> None:
    other = create_person(admin_client, "Weg Beispiel")
    upload(admin_client, other["id"], make_pdf([["Verwaistes Suchwort"]]), "a.pdf")
    run_jobs(app)
    response = admin_client.delete(f"/api/v1/persons/{other['id']}", params={"confirm": other["slug"]})
    assert response.status_code == 204
    assert _search(admin_client, "verwaistes")["total"] == 0


def test_startup_reindex_job_for_existing_content(make_app, settings: Settings, run_jobs) -> None:
    """A database that has documents but no FTS table (e.g. created before this feature) gets reindexed."""
    from tests.helpers import ORIGIN, PASSWORD

    app = make_app()
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        person = create_person(client)
        upload(client, person["id"], make_pdf([["Altbestand Suchwort"]]), "a.pdf")
        run_jobs(app)
        with app.state.db.session() as session:
            session.execute(text("DROP TABLE search_fts"))
            session.commit()
    index._ready.clear()
    app2 = make_app()
    with TestClient(app2, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD})
        assert run_jobs(app2) >= 1
        assert _search(client, "altbestand")["total"] == 1


def test_access_log_filter_strips_query() -> None:
    import logging

    from app.core.search.plugin import StripQueryFilter

    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', None, None)
    record.args = ("127.0.0.1:1", "GET", "/api/v1/search?q=geheim", "1.1", 200)
    assert StripQueryFilter().filter(record)
    assert "geheim" not in record.getMessage() and "/api/v1/search?..." in record.getMessage()
