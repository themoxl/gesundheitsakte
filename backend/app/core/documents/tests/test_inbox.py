"""Watch folder: import, verification before moving, unassigned/failed folders, scheduling, status."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.core.documents import inbox
from app.core.jobs.models import Job
from app.db import utcnow
from tests.helpers import create_person, make_pdf, make_png


def _scan(app: FastAPI) -> inbox.InboxResult:
    with app.state.db.session() as session:
        return inbox.scan_inbox(session, settle_seconds=0)


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())


def test_import_moves_after_verified_copy(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs: Callable[[FastAPI], int]
) -> None:
    root = settings.data_dir / "inbox"
    _scan(app)  # creates the layout with one folder per person
    assert (root / person["slug"]).is_dir() and (root / ".done").is_dir()
    pdf = make_pdf([["Synthetischer Eingangsbefund"]])
    (root / person["slug"] / "befund.pdf").write_bytes(pdf)
    (root / person["slug"] / "unter").mkdir()
    (root / person["slug"] / "unter" / "foto.png").write_bytes(make_png())
    (root / person["slug"] / "Thumbs.db").write_bytes(b"x")  # ignored

    result = _scan(app)
    assert (result.imported, result.failed, result.unassigned) == (2, 0, 0)
    done = _files(root / ".done")
    assert {p.name for p in done} == {"befund.pdf", "foto.png"}
    assert (root / person["slug"] / "Thumbs.db").exists()
    library = _files(settings.data_dir / "library")
    assert len(library) == 2 and any(p.read_bytes() == pdf for p in library)
    documents = admin_client.get("/api/v1/documents", params={"person_id": person["id"]}).json()
    assert documents["total"] == 2
    assert run_jobs(app) == 2  # text extraction queued for both

    # the same file again -> duplicate, moved as well
    (root / person["slug"] / "kopie.pdf").write_bytes(pdf)
    again = _scan(app)
    assert (again.imported, again.duplicates) == (0, 1)
    assert admin_client.get("/api/v1/documents", params={"person_id": person["id"]}).json()["total"] == 2


def test_unknown_slug_unsupported_and_root_files(admin_client: TestClient, app: FastAPI, settings: Settings) -> None:
    person = create_person(admin_client, "Lina Beispiel")
    root = settings.data_dir / "inbox"
    _scan(app)
    (root / "niemand").mkdir()
    (root / "niemand" / "brief.pdf").write_bytes(make_pdf())
    (root / "lose.pdf").write_bytes(make_pdf([["lose Datei"]]))
    (root / person["slug"] / "notiz.txt").write_text("kein Dokument", encoding="utf-8")
    result = _scan(app)
    assert result.unassigned == 2 and result.failed == 1 and result.imported == 0
    assert (root / ".unassigned" / "niemand" / "brief.pdf").exists()
    assert (root / ".unassigned" / "lose.pdf").exists()
    assert [p.name for p in _files(root / ".failed")] == ["notiz.txt"]


def test_files_still_being_written_are_left(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings
) -> None:
    root = settings.data_dir / "inbox"
    _scan(app)
    target = root / person["slug"] / "frisch.pdf"
    target.write_bytes(make_pdf())
    with app.state.db.session() as session:
        result = inbox.scan_inbox(session, settle_seconds=3600)
    assert result.waiting == 1 and target.exists()


def test_verification_failure_keeps_source(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings.data_dir / "inbox"
    _scan(app)
    source = root / person["slug"] / "befund.pdf"
    source.write_bytes(make_pdf())
    real = inbox._sha256
    monkeypatch.setattr(inbox, "_sha256", lambda path: "0" * 64 if path == source else real(path))
    result = _scan(app)
    assert result.imported == 0 and result.waiting == 1
    assert source.exists()
    assert _files(settings.data_dir / "library") == []
    assert admin_client.get("/api/v1/documents").json()["total"] == 0


def test_name_collision_in_done_folder(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings
) -> None:
    root = settings.data_dir / "inbox"
    _scan(app)
    (root / person["slug"] / "scan.pdf").write_bytes(make_pdf([["eins"]]))
    _scan(app)
    (root / person["slug"] / "scan.pdf").write_bytes(make_pdf([["zwei"]]))
    _scan(app)
    assert sorted(p.name for p in _files(root / ".done")) == ["scan (1).pdf", "scan.pdf"]


def test_settings_schedule_and_status_api(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs: Callable[[FastAPI], int]
) -> None:
    status = admin_client.get("/api/v1/documents/inbox").json()
    assert status["enabled"] is False and status["nextRun"] is None
    response = admin_client.put("/api/v1/documents/inbox", json={"enabled": True, "interval": 30, "kind": "letter"})
    assert response.status_code == 200
    status = response.json()
    assert status["enabled"] and status["interval"] == 30 and status["kind"] == "letter"
    assert status["nextRun"] is not None
    assert status["folders"][0]["slug"] == person["slug"] and status["folders"][0]["files"] == 0

    (settings.data_dir / "inbox" / person["slug"] / "brief.pdf").write_bytes(make_pdf())
    assert admin_client.get("/api/v1/documents/inbox").json()["folders"][0]["files"] == 1
    # make the scheduled job due and run it (files must be settled: backdate mtime)
    import os

    old = (utcnow() - timedelta(minutes=5)).timestamp()
    os.utime(settings.data_dir / "inbox" / person["slug"] / "brief.pdf", (old, old))
    with app.state.db.session() as session:
        job = session.scalar(select(Job).where(Job.type == inbox.INBOX_JOB, Job.status == "queued"))
        assert job is not None
        job.run_after = utcnow() - timedelta(seconds=1)
        session.commit()
    run_jobs(app)
    documents = admin_client.get("/api/v1/documents", params={"person_id": person["id"]}).json()["items"]
    assert len(documents) == 1 and documents[0]["kind"] == "letter"
    status = admin_client.get("/api/v1/documents/inbox").json()
    assert status["lastRun"]["imported"] == 1 and status["nextRun"] is not None
    with app.state.db.session() as session:
        queued = session.scalars(select(Job).where(Job.type == inbox.INBOX_JOB, Job.status == "queued")).all()
        assert len(queued) == 1  # rescheduled exactly once

    off = admin_client.put("/api/v1/documents/inbox", json={"enabled": False}).json()
    assert off["enabled"] is False and off["nextRun"] is None


def test_scan_now_endpoint(admin_client: TestClient, person: dict, settings: Settings) -> None:
    admin_client.get("/api/v1/documents/inbox")
    folder = settings.data_dir / "inbox" / person["slug"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "brief.pdf"
    path.write_bytes(make_pdf())
    import os

    old = (utcnow() - timedelta(minutes=1)).timestamp()
    os.utime(path, (old, old))
    result = admin_client.post("/api/v1/documents/inbox/scan").json()
    assert result["imported"] == 1 and len(result["documentIds"]) == 1 and result["busy"] is False
