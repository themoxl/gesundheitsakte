"""Uploads keep working while documents are being processed (no long SQLite write lock), and a refused upload
leaves no original behind."""

from __future__ import annotations

import io
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.core.documents import service
from app.core.documents.contract import TextExtraction, TextSourceInput
from tests.helpers import upload


def make_jpeg(width: int = 320, height: int = 200) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (210, 190, 170)).save(buffer, "JPEG")
    return buffer.getvalue()


def other_connection_can_write(db_path: Path) -> bool:
    """What a concurrent upload sees: can another connection start a write transaction right now?"""
    connection = sqlite3.connect(db_path, timeout=0.2)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        connection.close()


class ProbeSource:
    """Stands in for a slow text source (OCR, vision) and checks meanwhile whether others could write."""

    name = "probe"
    priority = 1

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.could_write: list[bool] = []

    def supports(self, doc: TextSourceInput) -> bool:
        return True

    def extract(self, doc: TextSourceInput) -> TextExtraction | None:
        self.could_write.append(other_connection_can_write(self.db_path))
        return None


def test_text_extraction_holds_no_write_lock(
    admin_client: TestClient,
    person: dict,
    app: FastAPI,
    settings: Settings,
    run_jobs: Callable[[FastAPI], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = app.state.registry
    probe = ProbeSource(settings.db_path)
    monkeypatch.setattr(registry, "text_sources", [probe, *registry.text_sources])
    first = upload(admin_client, person["id"], make_jpeg(), "aufnahme-1.jpg", kind="other")["document"]
    second = upload(admin_client, person["id"], make_jpeg(330, 210), "aufnahme-2.jpg", kind="other")["document"]
    run_jobs(app)
    assert probe.could_write == [True, True]
    for document in (first, second):
        detail = admin_client.get(f"/api/v1/documents/{document['id']}").json()
        assert detail["status"] == "ready" and detail["pageCount"] == 1 and detail["mime"] == "image/jpeg"
        assert admin_client.get(f"/api/v1/documents/{document['id']}/pages/1/thumb").status_code == 200


def test_refused_row_leaves_no_original(
    admin_client: TestClient, person: dict, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OperationalError("INSERT INTO job", {}, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(service, "enqueue", refuse)
    with pytest.raises(OperationalError):
        admin_client.post(
            "/api/v1/documents",
            data={"person_id": person["id"], "kind": "other"},
            files={"file": ("aufnahme.jpg", make_jpeg(), "image/jpeg")},
        )
    library = settings.data_dir / "library"
    assert not [p for p in library.rglob("*") if p.is_file()] if library.exists() else True
    assert not list(settings.tmp_dir.glob("upload-*"))
    assert admin_client.get("/api/v1/documents", params={"person_id": person["id"]}).json()["items"] == []
